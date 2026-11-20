from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from typing import Callable, List, Optional, Tuple

from system_optimizer.config import (
    DELETE_TIMING_REPORT_ENABLED,
    DELETE_TIMING_SLOW_STAGE_SECONDS,
)
from system_optimizer.core.delete_log_policy import DeleteLogPolicy
from system_optimizer.core.activex_cleanup import unregister_activex_control
from system_optimizer.core.delete_timing import DeleteTimingProfiler
from system_optimizer.core.delete_filesystem import (
    _delete_tree_cooperative,
    _delete_tree_fast,
    robust_delete,
)
from system_optimizer.core.delete_special_ops import (
    empty_recycle_bin,
    flush_dns_cache,
    run_special_operation_with_heartbeat,
)
from system_optimizer.core.security import can_delete_candidate
from system_optimizer.core.path_safety import inspect_deletion_target
from system_optimizer.core.selectable_cleanup import is_running_related
from system_optimizer.models import CleanupCandidate, DeleteRecord
from system_optimizer.utils.processes import get_running_process_tokens
from system_optimizer.utils.services import start_service, stop_service_if_running
from system_optimizer.core.system_maintenance import remove_current_user_print_job

DeleteCB = Callable[[int, int, str], None]

# Backward-compatible façade. Implementation lives in delete_special_ops.py.
_run_special_operation_with_heartbeat = run_special_operation_with_heartbeat

_LAST_TIMING_REPORT: tuple[str, str] = ("", "")


def get_last_delete_timing_report() -> tuple[str, str]:
    return _LAST_TIMING_REPORT


def _expand_group_candidates(candidates: List[CleanupCandidate]) -> List[CleanupCandidate]:
    """Expand UI groups into leaf candidates for final policy revalidation."""
    expanded: List[CleanupCandidate] = []
    for candidate in candidates:
        members = tuple(getattr(candidate, "member_paths", ()) or ())
        if not members:
            expanded.append(candidate)
            continue
        stored_sizes = tuple(max(0, int(value or 0)) for value in (getattr(candidate, "member_sizes", ()) or ()))
        fallback_size = max(0, int(candidate.size or 0)) // max(1, len(members))
        for member_index, member_path in enumerate(members):
            member_size = stored_sizes[member_index] if member_index < len(stored_sizes) else fallback_size
            expanded.append(
                replace(
                    candidate,
                    path=member_path,
                    size=member_size,
                    member_paths=(),
                    member_sizes=(),
                    member_count=0,
                    display_path="",
                    deletable_now_cache=None,
                    unavailable_reason_cache="",
                )
            )
    return expanded


def _order_candidates_for_low_service_downtime(candidates: List[CleanupCandidate]) -> List[CleanupCandidate]:
    """Keep service-backed work contiguous and late in the deletion run.

    The old order could stop BITS/Windows Update midway, then spend time deleting
    unrelated user caches before services were restored. Stable partitioning
    keeps normal work first and minimizes the service outage window.
    """
    normal = [candidate for candidate in candidates if not candidate.requires_services]
    service = [candidate for candidate in candidates if candidate.requires_services]
    service.sort(key=lambda candidate: (tuple(candidate.requires_services), candidate.category, candidate.path.lower()))
    return normal + service


def _build_record(
    candidate: CleanupCandidate,
    mode: str,
    status: str,
    detail_reason: str,
    size: int | None = None,
) -> DeleteRecord:
    return DeleteRecord(
        category=candidate.category,
        path=candidate.path,
        size=candidate.size if size is None else size,
        source=candidate.source,
        mode=mode,
        status=status,
        detail_reason=detail_reason,
    )


def _ensure_required_services_stopped(
    services: tuple[str, ...],
    prepared_services: set[str],
    restart_services: list[str],
    *,
    item_index: int,
    item_total: int,
    candidate_path: str,
    progress_cb: Optional[DeleteCB] = None,
    profiler: Optional[DeleteTimingProfiler] = None,
    category: str = "",
    logger=None,
) -> tuple[bool, str]:
    for service_name in services:
        if service_name in prepared_services:
            continue

        def service_progress(name: str, elapsed: float, state: str) -> None:
            if progress_cb:
                progress_cb(
                    item_index,
                    item_total,
                    f"{candidate_path} | 서비스 중지 대기: {name} / 상태 {state} / {elapsed:.1f}초",
                )

        started = time.monotonic()
        ok, should_restart, message = stop_service_if_running(service_name, progress_cb=service_progress)
        elapsed = time.monotonic() - started
        if profiler:
            profiler.record(
                "service_stop",
                elapsed,
                item_index=item_index,
                item_total=item_total,
                category=category,
                path=candidate_path,
                status="ok" if ok else "failed",
                detail=message,
            )
        if logger:
            logger.log(message, "INFO" if ok else "ERROR")
        if not ok:
            return False, f"필수 서비스 제어 실패: {service_name}" + (f" / {message}" if message else "")
        prepared_services.add(service_name)
        if should_restart and service_name not in restart_services:
            restart_services.append(service_name)
    return True, ""


def _restart_services(
    restart_services: list[str],
    *,
    total_candidates: int,
    progress_cb: Optional[DeleteCB] = None,
    profiler: Optional[DeleteTimingProfiler] = None,
    logger=None,
) -> list[tuple[str, str]]:
    failures: list[tuple[str, str]] = []
    for service_name in reversed(restart_services):

        def service_progress(name: str, elapsed: float, state: str) -> None:
            if progress_cb:
                progress_cb(
                    total_candidates,
                    total_candidates,
                    f"서비스 복구 중: {name} / 상태 {state} / {elapsed:.1f}초",
                )

        started = time.monotonic()
        ok, message = start_service(service_name, progress_cb=service_progress)
        elapsed = time.monotonic() - started
        if profiler:
            profiler.record(
                "service_restart",
                elapsed,
                item_index=total_candidates,
                item_total=total_candidates,
                category="Windows 서비스 복구",
                path=service_name,
                status="ok" if ok else "failed",
                detail=message,
            )
        if logger:
            logger.log(message, "INFO" if ok else "ERROR")
        if not ok:
            failures.append((service_name, message or "서비스 재시작에 실패했습니다."))
    return failures


def _should_delete_root(candidate: CleanupCandidate) -> bool:
    if candidate.deletion_scope in {"contents_safe", "contents_selectable", "contents_service_safe"}:
        return False
    try:
        local_temp = os.path.normcase(os.path.abspath(os.environ.get("TEMP", "")))
        real = os.path.normcase(os.path.abspath(candidate.path))
        if local_temp and real == local_temp:
            return False
    except Exception:
        pass
    return True


def delete_candidates(
    candidates: List[CleanupCandidate],
    cancel_token: threading.Event,
    logger=None,
    progress_cb: Optional[DeleteCB] = None,
    mode: str = "자동 삭제",
) -> List[DeleteRecord]:
    global _LAST_TIMING_REPORT
    _LAST_TIMING_REPORT = ("", "")
    # Start the wall-clock profiler before group expansion/order preparation so
    # the report can account for the complete delete pipeline without a hidden
    # pre-loop gap. The final leaf count is assigned after expansion.
    profiler = DeleteTimingProfiler(0, mode)
    expand_started = time.monotonic()
    candidates = _order_candidates_for_low_service_downtime(_expand_group_candidates(candidates))
    total = len(candidates)
    profiler.total_candidates = total
    profiler.record("expand_groups", time.monotonic() - expand_started)

    records: List[DeleteRecord] = []
    prepared_services: set[str] = set()
    restart_services: list[str] = []
    log_policy = DeleteLogPolicy(logger=logger, total=total, mode=mode)
    log_policy.start()

    if progress_cb:
        progress_cb(0, total, "삭제 준비: 실행 중 프로그램 목록 확인 중...")
    snapshot_started = time.monotonic()
    running_tokens = get_running_process_tokens(force_refresh=True) if mode != "자동 삭제" else set()
    snapshot_elapsed = time.monotonic() - snapshot_started
    profiler.record(
        "process_snapshot",
        snapshot_elapsed,
        status="ok" if running_tokens or os.name != "nt" else "empty",
        detail=f"token_count={len(running_tokens)}",
    )
    if logger:
        logger.log(f"실행 중 프로그램 확인 완료: 토큰 {len(running_tokens)}개 / {snapshot_elapsed:.2f}초", "INFO")

    def record_timing(
        stage: str,
        elapsed: float,
        candidate: CleanupCandidate,
        idx: int,
        *,
        status: str = "",
        detail: str = "",
    ) -> None:
        profiler.record(
            stage,
            elapsed,
            item_index=idx,
            item_total=total,
            category=candidate.category,
            path=candidate.path,
            status=status,
            detail=detail,
        )
        if logger and elapsed >= max(0.1, float(DELETE_TIMING_SLOW_STAGE_SECONDS)):
            logger.log(
                f"삭제 시간 분석: {stage} {elapsed:.2f}초 | {candidate.category} | {candidate.path}",
                "WARN",
            )

    def add_record(record: DeleteRecord, candidate: CleanupCandidate, idx: int) -> None:
        started = time.monotonic()
        records.append(record)
        log_policy.record(record)
        record_timing(
            "record_log",
            time.monotonic() - started,
            candidate,
            idx,
            status=record.status,
            detail=record.detail_reason,
        )
        profiler.record(
            "candidate_result",
            0.0,
            item_index=idx,
            item_total=total,
            category=candidate.category,
            path=candidate.path,
            status=record.status,
            detail=record.detail_reason,
        )

    try:
        for idx, candidate in enumerate(candidates, start=1):
            if cancel_token.is_set():
                break
            if progress_cb:
                progress_cb(idx, total, candidate.path)

            # Running-app checks are skip-only. Doing this before full realpath /
            # protected-root policy evaluation avoids repeated filesystem work for
            # the many Explorer/browser candidates that will not be deleted.
            if running_tokens and candidate.deletion_scope not in {"dns_cache_flush", "recycle_bin_safe", "print_job_user"}:
                started = time.monotonic()
                running_related = is_running_related(candidate.path, running_tokens)
                record_timing("running_app_check", time.monotonic() - started, candidate, idx)
                if running_related:
                    add_record(
                        _build_record(candidate, mode, "skipped", "실행 중인 앱과 연관되어 삭제 제외"),
                        candidate,
                        idx,
                    )
                    continue

            started = time.monotonic()
            policy_ok = can_delete_candidate(candidate)
            policy_reason = "" if policy_ok else "보호 정책 또는 허용 경로 정책에 의해 삭제 제외"
            record_timing("policy_check", time.monotonic() - started, candidate, idx, status="ok" if policy_ok else "skip")
            if not policy_ok:
                add_record(_build_record(candidate, mode, "skipped", policy_reason), candidate, idx)
                continue

            if candidate.deletion_scope == "print_job_user":
                started = time.monotonic()
                status, summary, detail = remove_current_user_print_job(candidate)
                record_status = "deleted" if status == "deleted" else "skipped" if status == "blocked" else "failed"
                record_timing("current_user_print_job", time.monotonic() - started, candidate, idx, status=record_status, detail=detail or summary)
                add_record(_build_record(candidate, mode, record_status, summary + (f" / {detail}" if detail else "")), candidate, idx)
                continue

            target_identity = None
            if candidate.deletion_scope not in {"dns_cache_flush", "recycle_bin_safe"}:
                safety = inspect_deletion_target(candidate.path)
                if not safety.allowed or safety.identity is None:
                    add_record(
                        _build_record(candidate, mode, "skipped", f"최종 대상 안전검증 실패: {safety.reason}"),
                        candidate,
                        idx,
                    )
                    continue
                target_identity = safety.identity

            if candidate.deletion_scope == "dns_cache_flush":
                started = time.monotonic()
                ok, message = _run_special_operation_with_heartbeat(
                    "DNS 캐시 비우기",
                    flush_dns_cache,
                    item_index=idx,
                    item_total=total,
                    progress_cb=progress_cb,
                    cancel_token=cancel_token,
                )
                record_timing("special_operation", time.monotonic() - started, candidate, idx, status="ok" if ok else "failed", detail=message)
                add_record(_build_record(candidate, mode, "deleted" if ok else "failed", message, size=0), candidate, idx)
                continue

            if candidate.deletion_scope == "recycle_bin_safe":
                recycle_drive = str(candidate.source or os.path.splitdrive(candidate.path)[0] or os.environ.get("SystemDrive") or "C:")
                if progress_cb:
                    progress_cb(idx, total, f"{recycle_drive} 휴지통 · Windows Shell API 처리 중")
                started = time.monotonic()
                ok, message = _run_special_operation_with_heartbeat(
                    f"{recycle_drive} 휴지통 비우기",
                    lambda drive=recycle_drive: empty_recycle_bin(drive),
                    item_index=idx,
                    item_total=total,
                    progress_cb=progress_cb,
                    cancel_token=cancel_token,
                )
                record_timing("special_operation", time.monotonic() - started, candidate, idx, status="ok" if ok else "failed", detail=message)
                add_record(
                    _build_record(candidate, mode, "deleted" if ok else "failed", message, size=candidate.size if ok else 0),
                    candidate,
                    idx,
                )
                continue

            if candidate.deletion_scope == "activex_unregister":
                started = time.monotonic()
                ok, message = _run_special_operation_with_heartbeat(
                    "ActiveX 등록 해제",
                    lambda path=candidate.path: unregister_activex_control(path),
                    item_index=idx,
                    item_total=total,
                    progress_cb=progress_cb,
                    cancel_token=cancel_token,
                )
                record_timing("activex_unregister", time.monotonic() - started, candidate, idx, status="ok" if ok else "failed", detail=message)
                if not ok:
                    add_record(_build_record(candidate, mode, "failed", message), candidate, idx)
                    continue

                def activex_heartbeat(detail: str) -> None:
                    if progress_cb:
                        progress_cb(idx, total, detail)

                removed, freed, delete_detail = robust_delete(
                    candidate.path,
                    cancel_token,
                    candidate.size,
                    delete_root=True,
                    heartbeat_cb=activex_heartbeat,
                    expected_identity=target_identity,
                )
                if removed:
                    add_record(
                        _build_record(
                            candidate,
                            mode,
                            "deleted",
                            f"{message} / {delete_detail} / 직접 레지스트리 삭제 없음",
                            size=freed,
                        ),
                        candidate,
                        idx,
                    )
                else:
                    add_record(
                        _build_record(candidate, mode, "failed", f"{message}, 파일 제거 실패: {delete_detail}"),
                        candidate,
                        idx,
                    )
                continue

            if candidate.requires_services:
                if candidate.warning:
                    log_policy.warning(candidate.warning)
                ok, service_reason = _ensure_required_services_stopped(
                    candidate.requires_services,
                    prepared_services,
                    restart_services,
                    item_index=idx,
                    item_total=total,
                    candidate_path=candidate.path,
                    progress_cb=progress_cb,
                    profiler=profiler,
                    category=candidate.category,
                    logger=logger,
                )
                if not ok:
                    add_record(_build_record(candidate, mode, "failed", service_reason), candidate, idx)
                    continue

            def heartbeat(message: str) -> None:
                if progress_cb:
                    progress_cb(idx, total, message)

            def stage_callback(stage: str, elapsed: float, detail: str) -> None:
                record_timing(stage, elapsed, candidate, idx, detail=detail)

            removed, freed, detail = robust_delete(
                candidate.path,
                cancel_token,
                candidate.size,
                delete_root=_should_delete_root(candidate),
                heartbeat_cb=heartbeat,
                stage_cb=stage_callback,
                expected_identity=target_identity,
            )
            if removed:
                add_record(_build_record(candidate, mode, "deleted", detail, size=freed), candidate, idx)
            else:
                reason = detail or "파일/폴더가 사용 중이거나 권한 문제 등으로 삭제되지 않음"
                add_record(_build_record(candidate, mode, "failed", reason), candidate, idx)
    finally:
        restart_failures = _restart_services(
            restart_services,
            total_candidates=total,
            progress_cb=progress_cb,
            profiler=profiler,
            logger=logger,
        )
        for service_name, message in restart_failures:
            records.append(DeleteRecord(
                category="Windows 서비스 복구",
                path=service_name,
                size=0,
                source="현재 사용자 권한으로 실행",
                mode=mode,
                status="failed",
                detail_reason=f"서비스를 다시 시작하지 못했습니다: {message}",
            ))
        log_policy.finish()
        if DELETE_TIMING_REPORT_ENABLED:
            report_started = time.monotonic()
            try:
                json_path, text_path = profiler.write_reports()
                _LAST_TIMING_REPORT = (json_path, text_path)
                if logger:
                    logger.log(
                        f"삭제 시간 분석 보고서 저장: {text_path} (JSON: {json_path})",
                        "INFO",
                    )
            except Exception as exc:
                if logger:
                    logger.log(f"삭제 시간 분석 보고서 저장 실패: {exc}", "ERROR")
            finally:
                report_elapsed = time.monotonic() - report_started
                if logger and report_elapsed >= max(0.1, float(DELETE_TIMING_SLOW_STAGE_SECONDS)):
                    logger.log(f"삭제 시간 분석 보고서 기록 소요: {report_elapsed:.2f}초", "WARN")
    return records
