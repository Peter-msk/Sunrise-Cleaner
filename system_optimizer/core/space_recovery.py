from __future__ import annotations

import os
import shutil
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Callable, Mapping

from system_optimizer.config import (
    SPACE_RECOVERY_CANDIDATE_ESTIMATE_SECONDS,
    SPACE_RECOVERY_MAX_CANDIDATE_ESTIMATES,
    SPACE_RECOVERY_MAX_SECONDS,
    SPACE_RECOVERY_TOP_CONSUMER_DEPTH,
    SPACE_RECOVERY_TOP_CONSUMER_MAX_ITEMS,
    SPACE_RECOVERY_TOP_CONSUMERS,
    STORAGE_SPACE_CRITICAL_PERCENT,
    STORAGE_SPACE_OBSERVE_PERCENT,
    STORAGE_SPACE_WARNING_PERCENT,
)
from system_optimizer.core.auto_cleanup import build_auto_cleanup_candidates
from system_optimizer.core.disk_health import normalize_drive, order_selected_drives
from system_optimizer.core.extra_cleanup import scan_extra_candidates
from system_optimizer.core.scanner import directory_size_bounded
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import (
    format_size,
    is_reparse_or_symlink_stat,
    safe_realpath,
    stat_no_follow,
)


SpaceProgressCB = Callable[[float, str, str, int, int], None]


@dataclass(frozen=True)
class SpaceCategorySummary:
    key: str
    title: str
    candidate_count: int
    estimated_bytes: int
    status: str
    policy: str
    detail: str = ""


@dataclass(frozen=True)
class SpaceDriveReport:
    drive: str
    total_bytes: int
    free_bytes: int
    used_bytes: int
    free_percent: float
    reclaimable_bytes: int
    space_status: str
    categories: tuple[SpaceCategorySummary, ...] = ()
    top_consumers: tuple[tuple[str, int], ...] = ()
    scan_status: str = "completed"


@dataclass(frozen=True)
class SpaceRecoveryResult:
    drives: tuple[str, ...]
    reports: tuple[SpaceDriveReport, ...]
    candidates: tuple[CleanupCandidate, ...]
    elapsed_seconds: float
    final_state: str
    summary_lines: tuple[str, ...]


_PROTECTED_SPACE_TARGETS = (
    "hiberfil.sys",
    "pagefile.sys",
    "swapfile.sys",
    "WinSxS",
    "Windows.old",
    "Program Files",
    "ProgramData",
)


def _is_cancelled(cancel_token: threading.Event) -> bool:
    return cancel_token.is_set()


def _candidate_key(candidate: CleanupCandidate) -> str:
    try:
        return safe_realpath(candidate.path).lower()
    except Exception:
        return str(candidate.path).strip().lower()


def build_space_recovery_candidates(cancel_token: threading.Event) -> list[CleanupCandidate]:
    """Collect the same bounded, regenerable targets used by cleanup.

    The center deliberately reuses the approved candidate producers instead of
    inventing a second broad delete scanner. It only adds the presentation and
    measurement layer; all candidates still pass the normal security policy and
    the final delete-time identity revalidation.
    """
    if _is_cancelled(cancel_token):
        return []
    result: dict[str, CleanupCandidate] = {}
    for candidate in (*build_auto_cleanup_candidates(cancel_token), *scan_extra_candidates(cancel_token)):
        if _is_cancelled(cancel_token):
            break
        key = _candidate_key(candidate)
        if key not in result:
            result[key] = candidate
            continue
        current = result[key]
        current.selected_by_default = current.selected_by_default or candidate.selected_by_default
        current.allow_under_protected = current.allow_under_protected or candidate.allow_under_protected
        current.requires_admin = current.requires_admin or candidate.requires_admin
        current.requires_services = tuple(dict.fromkeys(current.requires_services + candidate.requires_services))
        current.warning = current.warning or candidate.warning
        if current.category != candidate.category:
            current.category = f"{current.category} / {candidate.category}"
    return list(result.values())


def _drive_root(drive: str, root_overrides: Mapping[str, str] | None = None) -> str:
    normalized = normalize_drive(drive)
    if root_overrides:
        for key, value in root_overrides.items():
            if normalize_drive(str(key)) == normalized or str(key).strip() == drive:
                return os.path.abspath(os.fspath(value))
    if os.name == "nt":
        return normalized + "\\"
    # The product is Windows-only. This fallback keeps the pure scanner
    # testable on a source-validation host without pretending POSIX mounts are
    # Windows drive letters.
    return os.getcwd()


def _candidate_drive(path: str, system_drive: str) -> str:
    drive, _tail = os.path.splitdrive(str(path))
    if drive:
        return normalize_drive(drive)
    return normalize_drive(system_drive)


def _measure_candidate(candidate: CleanupCandidate, cancel_token: threading.Event) -> tuple[int, bool]:
    if candidate.size > 0 and not candidate.size_is_estimate:
        return max(0, int(candidate.size)), False
    try:
        candidate_stat = stat_no_follow(candidate.path)
        if is_reparse_or_symlink_stat(candidate_stat):
            return max(0, int(candidate.size or 0)), True
        if stat.S_ISREG(candidate_stat.st_mode):
            return max(0, int(candidate_stat.st_size)), False
        if stat.S_ISDIR(candidate_stat.st_mode):
            result = directory_size_bounded(
                candidate.path,
                cancel_token,
                max_depth=2,
                max_items=2_000,
                max_seconds=SPACE_RECOVERY_CANDIDATE_ESTIMATE_SECONDS,
                _start_stat=candidate_stat,
            )
            return max(0, int(result.size)), bool(result.limited)
    except OSError:
        pass
    return max(0, int(candidate.size or 0)), True


def _space_status(free_percent: float) -> str:
    if free_percent <= STORAGE_SPACE_CRITICAL_PERCENT:
        return "critical"
    if free_percent <= STORAGE_SPACE_WARNING_PERCENT:
        return "warning"
    if free_percent <= STORAGE_SPACE_OBSERVE_PERCENT:
        return "observe"
    return "healthy"


def _top_consumers(root: str, cancel_token: threading.Event) -> tuple[tuple[str, int], ...]:
    entries: list[tuple[str, int]] = []
    try:
        root_stat = stat_no_follow(root)
    except OSError:
        return ()
    if is_reparse_or_symlink_stat(root_stat) or not stat.S_ISDIR(root_stat.st_mode):
        return ()
    try:
        with os.scandir(root) as iterator:
            for entry in iterator:
                if cancel_token.is_set() or len(entries) >= SPACE_RECOVERY_TOP_CONSUMERS * 3:
                    break
                try:
                    entry_stat = entry.stat(follow_symlinks=False)
                    if is_reparse_or_symlink_stat(entry_stat):
                        continue
                    if entry.name.lower() in {"$recycle.bin", "system volume information", "windowsapps"}:
                        continue
                    if stat.S_ISDIR(entry_stat.st_mode):
                        measured = directory_size_bounded(
                            entry.path,
                            cancel_token,
                            max_depth=SPACE_RECOVERY_TOP_CONSUMER_DEPTH,
                            max_items=SPACE_RECOVERY_TOP_CONSUMER_MAX_ITEMS,
                            max_seconds=0.35,
                            _start_stat=entry_stat,
                        )
                        size = int(measured.size)
                    elif stat.S_ISREG(entry_stat.st_mode):
                        size = int(entry_stat.st_size)
                    else:
                        continue
                    if size > 0:
                        entries.append((entry.path, max(0, size)))
                except OSError:
                    continue
    except OSError:
        return ()
    entries.sort(key=lambda item: item[1], reverse=True)
    return tuple(entries[:SPACE_RECOVERY_TOP_CONSUMERS])


def _category_policy(candidates: list[CleanupCandidate]) -> tuple[str, str]:
    if any(item.requires_services for item in candidates):
        return "service_review", "Windows 서비스를 현재 권한으로 제어해 봅니다. Windows가 거부하면 후보를 삭제하지 않고 이유를 표시합니다."
    if any(item.requires_admin for item in candidates):
        return "admin_review", "현재 계정 권한으로 삭제를 시도합니다. Windows가 거부하면 삭제되지 않으며 실패 이유를 기록합니다."
    return "user_review", "재생성 가능한 후보지만 실제 삭제는 사용자가 최종 선택한 경우에만 수행합니다."


def collect_space_recovery(
    selected_drives: tuple[str, ...],
    cancel_token: threading.Event,
    progress_cb: SpaceProgressCB | None = None,
    *,
    root_overrides: Mapping[str, str] | None = None,
) -> SpaceRecoveryResult:
    """Build a bounded drive-space dashboard and approval-ready candidates."""
    started = time.monotonic()
    system_drive = normalize_drive(os.environ.get("SystemDrive", "C:"))
    drives = order_selected_drives(selected_drives, system_drive)
    candidates = build_space_recovery_candidates(cancel_token)

    deadline = started + max(1.0, float(SPACE_RECOVERY_MAX_SECONDS))
    for index, candidate in enumerate(candidates[:SPACE_RECOVERY_MAX_CANDIDATE_ESTIMATES], start=1):
        if cancel_token.is_set() or time.monotonic() >= deadline:
            break
        size, limited = _measure_candidate(candidate, cancel_token)
        candidate.size = size
        candidate.size_is_estimate = limited
        candidate.size_scan_status = "space-estimate-limited" if limited else "space-estimate"
        if progress_cb:
            progress_cb(
                min(0.55, index / max(1, len(candidates[:SPACE_RECOVERY_MAX_CANDIDATE_ESTIMATES])) * 0.55),
                "재생성 가능 후보 용량 추정 중...",
                candidate.path,
                index,
                size,
            )

    grouped: dict[tuple[str, str], list[CleanupCandidate]] = {}
    for candidate in candidates:
        drive = _candidate_drive(candidate.path, system_drive)
        grouped.setdefault((drive, candidate.category), []).append(candidate)

    reports: list[SpaceDriveReport] = []
    for drive_index, drive in enumerate(drives, start=1):
        if cancel_token.is_set():
            break
        root = _drive_root(drive, root_overrides)
        try:
            usage = shutil.disk_usage(root)
            total = max(0, int(usage.total))
            free = max(0, int(usage.free))
            used = max(0, total - free)
        except OSError:
            total = free = used = 0
        free_percent = (free / total * 100.0) if total else 0.0
        category_rows: list[SpaceCategorySummary] = []
        drive_candidates: list[CleanupCandidate] = []
        for (candidate_drive, category), items in sorted(grouped.items(), key=lambda item: item[0][1].lower()):
            if candidate_drive != drive:
                continue
            drive_candidates.extend(items)
            policy, detail = _category_policy(items)
            bytes_total = sum(max(0, int(item.size or 0)) for item in items)
            category_rows.append(
                SpaceCategorySummary(
                    key=category,
                    title=category,
                    candidate_count=len(items),
                    estimated_bytes=bytes_total,
                    status="candidate" if bytes_total or items else "not_found",
                    policy=policy,
                    detail=detail,
                )
            )
        reports.append(
            SpaceDriveReport(
                drive=drive,
                total_bytes=total,
                free_bytes=free,
                used_bytes=used,
                free_percent=free_percent,
                reclaimable_bytes=sum(max(0, int(item.size or 0)) for item in drive_candidates),
                space_status=_space_status(free_percent) if total else "unknown",
                categories=tuple(category_rows),
                top_consumers=_top_consumers(root, cancel_token),
                scan_status="cancelled" if cancel_token.is_set() else "completed",
            )
        )
        if progress_cb:
            progress_cb(
                0.55 + (drive_index / max(1, len(drives))) * 0.40,
                f"{drive} 용량·상위 사용처 요약 중...",
                root,
                len(drive_candidates),
                sum(max(0, int(item.size or 0)) for item in drive_candidates),
            )

    lines: list[str] = [
        "🧹 [용량 확보 센터] bounded 분석·사용자 승인 삭제",
        "  - 임시 파일·브라우저/GPU 캐시·오류 덤프·로그 등을 수집하고, 휴지통은 드라이브별 실제 항목·용량을 조회해 비어 있지 않은 드라이브만 후보로 포함합니다.",
        "  - 검색 단계에서는 삭제하지 않으며, 후보 용량은 제한된 사전 추정 후 선택 창에서 다시 계산합니다.",
    ]
    for report in reports:
        total_text = format_size(report.total_bytes) if report.total_bytes else "확인 불가"
        free_text = format_size(report.free_bytes) if report.total_bytes else "확인 불가"
        reclaim_text = format_size(report.reclaimable_bytes)
        lines.append(
            f"  - {report.drive}: 총 {total_text} / 여유 {free_text} ({report.free_percent:.1f}%) / "
            f"상태 {report.space_status} / 후보 추정 {reclaim_text}"
        )
        for category in report.categories[:10]:
            lines.append(
                f"      · {category.title}: {category.candidate_count}개 / {format_size(category.estimated_bytes)} / "
                f"{category.policy}"
            )
        if report.top_consumers:
            lines.append("      · 상위 사용처(읽기 전용, 깊이 제한):")
            for path, size in report.top_consumers[:6]:
                lines.append(f"          - {path}: {format_size(size)}")
    lines.extend(
        [
            "  - 보호 대상: " + ", ".join(_PROTECTED_SPACE_TARGETS) + "는 광역 삭제 후보로 만들지 않습니다.",
            "  - 대용량·중복 파일 분석 결과는 별도 검토 화면에만 남기며 자동 삭제 후보로 연결하지 않습니다.",
            "",
        ]
    )
    if progress_cb:
        progress_cb(1.0, "용량 확보 센터 분석 완료", "-", len(candidates), sum(max(0, int(item.size or 0)) for item in candidates))
    final_state = "warn" if any(report.space_status in {"critical", "warning", "observe"} for report in reports) else "done"
    if any(report.space_status == "unknown" for report in reports):
        final_state = "warn"
    return SpaceRecoveryResult(
        drives=drives,
        reports=tuple(reports),
        candidates=tuple(candidates),
        elapsed_seconds=time.monotonic() - started,
        final_state=final_state,
        summary_lines=tuple(lines),
    )
