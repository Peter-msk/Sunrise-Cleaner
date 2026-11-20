from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Optional

from system_optimizer.config import STORAGE_EVENT_LOOKBACK_DAYS, STORAGE_EVENT_MAX_COUNT
from system_optimizer.core.disk_events import query_recent_storage_events
from system_optimizer.core.storage_assessment import assess_storage_health
from system_optimizer.core.storage_extended_checks import (
    analyze_fragmentation,
    query_smart_predictive_status,
    query_trim_status,
)
from system_optimizer.core.storage_history import compare_with_previous, save_snapshot
from system_optimizer.core.storage_inventory import collect_volume_info, query_physical_storage
from system_optimizer.core.storage_models import (
    DiagnosticCoverage,
    DiskEventSummary,
    FragmentationInfo,
    PhysicalStorageInfo,
    SmartPredictiveInfo,
    StorageDiagnosticsResult,
    TrimStatusInfo,
    VolumeStorageInfo,
)
from system_optimizer.utils.filesystem import format_size

DiagnosticsProgressCB = Callable[[float, str], None]


@dataclass(frozen=True)
class StoragePreflightResult:
    volumes: tuple[VolumeStorageInfo, ...]
    physical_disks: tuple[PhysicalStorageInfo, ...]
    events: DiskEventSummary
    smart_predictive: tuple[SmartPredictiveInfo, ...] = ()
    trim_status: tuple[TrimStatusInfo, ...] = ()
    fragmentation: tuple[FragmentationInfo, ...] = ()
    provider_notices: tuple[str, ...] = ()


def collect_storage_preflight(
    drives: tuple[str, ...],
    system_drive: str,
    cancel_token: threading.Event,
    progress_cb: Optional[DiagnosticsProgressCB] = None,
    *,
    event_lookback_days: int = STORAGE_EVENT_LOOKBACK_DAYS,
    event_max_count: int = STORAGE_EVENT_MAX_COUNT,
    include_fragmentation: bool = False,
) -> StoragePreflightResult:
    notices: list[str] = []
    if progress_cb:
        progress_cb(0.0, "드라이브 용량·물리 디스크 연결 관계 확인")
    volumes = collect_volume_info(drives, system_drive)
    if cancel_token.is_set():
        empty_events = query_recent_storage_events(cancel_token, lookback_days=event_lookback_days, max_count=1)
        return StoragePreflightResult(volumes, (), empty_events, provider_notices=("사용자 취소",))

    def physical_progress(elapsed: float, label: str) -> None:
        if progress_cb:
            progress_cb(min(12.0 + elapsed, 35.0), label)

    physical, provider_notice = query_physical_storage(volumes, cancel_token, physical_progress)
    if provider_notice:
        notices.append(f"물리 디스크 공급자: {provider_notice}")

    if progress_cb:
        progress_cb(38.0, "SMART 예측 실패 상태 확인")
    smart_predictive, smart_notice = query_smart_predictive_status(cancel_token)
    if smart_notice:
        notices.append(f"SMART 예측 상태: {smart_notice}")

    if progress_cb:
        progress_cb(45.0, "TRIM/UNMAP 설정 상태 확인")
    trim_status, trim_notice = query_trim_status()
    if trim_notice:
        notices.append(f"TRIM 상태: {trim_notice}")

    def event_progress(elapsed: float, label: str) -> None:
        if progress_cb:
            progress_cb(min(52.0 + elapsed, 75.0), label)

    events = query_recent_storage_events(
        cancel_token,
        lookback_days=event_lookback_days,
        max_count=event_max_count,
        progress_cb=event_progress,
    )
    if events.unavailable_reason:
        notices.append(f"이벤트 로그: {events.unavailable_reason}")

    fragmentation: list[FragmentationInfo] = []
    if include_fragmentation and not cancel_token.is_set():
        total = max(1, len(drives))
        for index, drive in enumerate(drives):
            if progress_cb:
                progress_cb(76.0 + (index / total) * 20.0, f"{drive} 조각화 읽기 전용 분석")
            result = analyze_fragmentation(drive, cancel_token)
            fragmentation.append(result)
            if result.status in {"failed", "timeout", "permission_denied", "unsupported"}:
                notices.append(f"{drive} 조각화 분석: {result.summary}")

    if progress_cb:
        progress_cb(98.0, "저장장치 사전 진단 완료")
    return StoragePreflightResult(
        volumes,
        physical,
        events,
        smart_predictive=smart_predictive,
        trim_status=trim_status,
        fragmentation=tuple(fragmentation),
        provider_notices=tuple(notices),
    )


def _format_reliability(disk: PhysicalStorageInfo) -> list[str]:
    counter = disk.reliability
    if counter is None:
        return ["      · SSD/NVMe 상세 건강정보: 제공되지 않음"]
    values: list[str] = []
    if counter.temperature is not None:
        max_text = f" / 허용최대 {counter.temperature_max}℃" if counter.temperature_max is not None else ""
        values.append(f"온도 {counter.temperature}℃{max_text}")
    if counter.wear is not None:
        values.append(f"마모 {counter.wear}%")
    if counter.power_on_hours is not None:
        values.append(f"사용시간 {counter.power_on_hours:,}h")
    uncorrected = int(counter.read_errors_uncorrected or 0) + int(counter.write_errors_uncorrected or 0)
    if counter.read_errors_uncorrected is not None or counter.write_errors_uncorrected is not None:
        values.append(f"수정불가 오류 {uncorrected:,}")
    max_latency = max(int(counter.read_latency_max or 0), int(counter.write_latency_max or 0))
    if max_latency:
        values.append(f"최대 I/O 대기 {max_latency:,}ms")
    return ["      · " + (" / ".join(values) if values else "상세 카운터 값 없음")]


def _coverage_for(
    drives: tuple[str, ...],
    preflight: StoragePreflightResult,
    chkdsk_results: tuple[object, ...],
) -> DiagnosticCoverage:
    checks: list[tuple[str, bool]] = []
    checks.append(("볼륨 용량·파일시스템", bool(preflight.volumes)))
    checks.append(("물리 디스크 인벤토리", bool(preflight.physical_disks)))
    checks.append(("SMART/스토리지 상세 카운터", any(item.reliability is not None for item in preflight.physical_disks)))
    checks.append(("SMART 예측 실패 상태", bool(preflight.smart_predictive)))
    checks.append(("저장장치 이벤트 로그", preflight.events.status != "unavailable"))
    checks.append(("TRIM/UNMAP 상태", bool(preflight.trim_status)))
    complete_chkdsk = bool(chkdsk_results) and len(chkdsk_results) >= len(drives) and all(
        str(getattr(item, "status", "unknown")) not in {"requires_admin", "permission_denied", "timeout", "unsupported", "cancelled", "failed"}
        for item in chkdsk_results
    )
    checks.append(("파일시스템 CHKDSK 읽기 전용 검사", complete_chkdsk))
    dirty_known = bool(chkdsk_results) and all(getattr(item, "dirty_bit", None) is not None for item in chkdsk_results)
    checks.append(("볼륨 Dirty Bit", dirty_known))
    if preflight.fragmentation:
        checks.append(("조각화 분석", all(item.status not in {"failed", "timeout", "unsupported"} for item in preflight.fragmentation)))

    completed = sum(1 for _name, ok in checks if ok)
    planned = len(checks)
    percent = int(round((completed / max(1, planned)) * 100.0))
    missing = tuple(name for name, ok in checks if not ok)
    if percent >= 85:
        level = "높음"
    elif percent >= 65:
        level = "보통"
    else:
        level = "제한"
    summary = f"진단 범위 {completed}/{planned}개 ({percent}%) · 신뢰도 {level}"
    return DiagnosticCoverage(completed, planned, percent, level, summary, missing)


def build_storage_summary(
    drives: tuple[str, ...],
    preflight: StoragePreflightResult,
    chkdsk_results: tuple[object, ...],
) -> StorageDiagnosticsResult:
    trend = compare_with_previous(preflight.volumes, preflight.physical_disks, preflight.events)
    coverage = _coverage_for(drives, preflight, chkdsk_results)
    assessment = assess_storage_health(
        preflight.volumes,
        preflight.physical_disks,
        preflight.events,
        chkdsk_results,
        trend,
        smart_predictive=preflight.smart_predictive,
        trim_status=preflight.trim_status,
        fragmentation=preflight.fragmentation,
        coverage=coverage,
    )
    save_snapshot(preflight.volumes, preflight.physical_disks, preflight.events, assessment.grade)

    lines: list[str] = [
        f"🛡️ [저장장치 종합등급] {assessment.title}",
        "  - 이 기능은 읽기 전용 진단이며 자동 복구·강제 분리·펌웨어 변경을 수행하지 않습니다.",
        f"  - {coverage.summary}",
    ]
    if coverage.missing:
        lines.append("  - 확인 제한: " + " · ".join(coverage.missing[:8]))
    for reason in assessment.reasons[:12]:
        lines.append(f"  - 근거: {reason}")
    lines.append("")

    lines.append("🧭 [물리 디스크–드라이브 연결 관계]")
    if preflight.physical_disks:
        for disk in preflight.physical_disks:
            disk_no = f"디스크 {disk.disk_number}" if disk.disk_number is not None else "디스크 번호 미확인"
            volumes = ", ".join(disk.volumes) if disk.volumes else "연결 드라이브 미확인"
            lines.append(
                f"  - {disk_no}: {disk.friendly_name} / {disk.media_type} / {disk.bus_type} / "
                f"상태 {disk.health_status} / 볼륨 {volumes}"
            )
            if disk.size_bytes:
                lines.append(f"      · 용량 {format_size(disk.size_bytes)} / 펌웨어 {disk.firmware_version or '미확인'} / 일련번호 {disk.serial_masked or '미표시'}")
            if disk.config_manager_error_code not in (None, 0):
                lines.append(f"      · Windows 장치 오류 코드 {disk.config_manager_error_code}")
            lines.extend(_format_reliability(disk))
    else:
        lines.append("  - 물리 디스크 공급자 정보를 가져오지 못했습니다. 드라이브별 파일시스템 점검은 계속 수행했습니다.")
    lines.append("")

    lines.append("🔎 [SMART 예측 실패 상태]")
    if preflight.smart_predictive:
        failed = [item for item in preflight.smart_predictive if item.predict_failure is True]
        unknown = [item for item in preflight.smart_predictive if item.predict_failure is None]
        lines.append(f"  - 공급자 응답 {len(preflight.smart_predictive)}개 / 실패 예측 {len(failed)}개 / 해석 불가 {len(unknown)}개")
        for item in failed[:8]:
            reason = f" / 이유코드 {item.reason_code}" if item.reason_code is not None else ""
            lines.append(f"      · {item.instance_name[:160]}: PredictFailure=True{reason}")
    else:
        lines.append("  - 공급자가 SMART 예측 상태를 제공하지 않았습니다. 이는 정상 판정이 아니라 진단 범위 제한입니다.")
    lines.append("")

    lines.append("💾 [드라이브 공간 위험도]")
    for volume in preflight.volumes:
        free_percent = (volume.free_bytes / volume.total_bytes * 100.0) if volume.total_bytes else 0.0
        disk_text = ", ".join(f"디스크 {number}" for number in volume.disk_numbers) or "물리 디스크 미확인"
        system_text = " / 시스템" if volume.system_volume else ""
        lines.append(
            f"  - {volume.drive}{system_text}: 총 {format_size(volume.total_bytes)} / 여유 {format_size(volume.free_bytes)} "
            f"({free_percent:.1f}%) / {volume.space_status} / {disk_text}"
        )
        lines.append(f"      · {volume.space_reason}")
    lines.append("")

    lines.append("⚙️ [TRIM/UNMAP 설정 상태]")
    if preflight.trim_status:
        for item in preflight.trim_status:
            value = "미확인" if item.disable_delete_notify is None else str(item.disable_delete_notify)
            lines.append(f"  - {item.file_system}: {item.summary} / DisableDeleteNotify={value}")
    else:
        lines.append("  - TRIM/UNMAP 설정 상태를 확인하지 못했습니다.")
    lines.append("")

    events = preflight.events
    lines.append(f"🧾 [최근 {events.lookback_days}일 저장장치 오류 이벤트] 상태 {events.status}")
    if events.unavailable_reason:
        lines.append(f"  - 조회 불가: {events.unavailable_reason[:240]}")
    else:
        lines.append(
            f"  - 전체 {events.total_count}건 / 치명 {events.critical_count} / 오류 {events.error_count} / "
            f"경고 {events.warning_count} / 반복 유형 {events.repeated_count} / 고위험 이벤트 {events.high_risk_count}"
        )
        for signature in events.risk_signatures[:8]:
            lines.append(f"      · 위험 신호: {signature}")
        if events.latest_time:
            lines.append(f"  - 최근 발생: {events.latest_time}")
        for event in events.records[:8]:
            risk = f" / {event.risk}" if event.risk != "unknown" else ""
            meaning = f" / {event.meaning}" if event.meaning else ""
            lines.append(
                f"      · {event.time_created or '-'} | {event.provider} ID {event.event_id} | "
                f"{event.related_target} | Level {event.level}{risk}{meaning}"
            )
    lines.append("")

    lines.append("🩺 [드라이브별 파일시스템 읽기 전용 검사]")
    for health in chkdsk_results:
        drive = str(getattr(health, "drive", "?"))
        status = str(getattr(health, "status", "unknown"))
        summary = str(getattr(health, "summary", ""))
        file_system = str(getattr(health, "file_system", "")) or "확인 불가"
        elapsed = float(getattr(health, "elapsed_seconds", 0.0) or 0.0)
        lines.append(f"  - {drive}: {summary}")
        lines.append(f"      · 파일시스템 {file_system} / 상태 {status} / 소요 {elapsed:.1f}초")
        exit_code = getattr(health, "exit_code", None)
        if exit_code is not None:
            lines.append(f"      · CHKDSK 종료 코드 {exit_code}")
        detail = str(getattr(health, "detail", "") or "")
        for detail_line in [item for item in detail.splitlines() if item.strip()][-8:]:
            lines.append(f"      · {detail_line}")
    lines.append("")

    if preflight.fragmentation:
        lines.append("📐 [조각화 읽기 전용 분석]")
        for item in preflight.fragmentation:
            lines.append(f"  - {item.drive}: {item.summary} / 상태 {item.status} / {item.elapsed_seconds:.1f}초")
        lines.append("  - 이 단계는 defrag /A /V 분석 전용이며 최적화 명령을 실행하지 않습니다.")
        lines.append("")

    lines.append(f"📈 [이전 검사 대비 추세] {trend.summary}")
    for trend_line in trend.lines[:8]:
        lines.append(f"  - {trend_line}")
    if trend.status == "baseline":
        lines.append("  - 다음 검사부터 동일 저장장치의 마모·오류·여유 공간 변화를 비교합니다.")
    lines.append("  - 검사 이력에는 일련번호 원문을 저장하지 않고 비식별 해시만 사용합니다.")
    lines.append("")

    if preflight.provider_notices:
        lines.append("ℹ️ [진단 공급자 참고]")
        for notice in preflight.provider_notices[:10]:
            lines.append(f"  - {notice[:300]}")
        lines.append("")

    final_state = "warn" if assessment.grade in {"observe", "warning", "backup"} or coverage.level == "제한" else "done"
    return StorageDiagnosticsResult(
        drives=drives,
        volumes=preflight.volumes,
        physical_disks=preflight.physical_disks,
        events=preflight.events,
        chkdsk_results=chkdsk_results,
        trend=trend,
        assessment=assessment,
        summary_lines=tuple(lines),
        final_state=final_state,
        smart_predictive=preflight.smart_predictive,
        trim_status=preflight.trim_status,
        fragmentation=preflight.fragmentation,
        coverage=coverage,
        provider_notices=preflight.provider_notices,
    )
