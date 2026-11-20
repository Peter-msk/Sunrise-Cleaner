from __future__ import annotations

from system_optimizer.config import (
    STORAGE_TEMPERATURE_CRITICAL_C,
    STORAGE_TEMPERATURE_OBSERVE_C,
    STORAGE_TEMPERATURE_WARNING_C,
    STORAGE_WEAR_OBSERVE_PERCENT,
    STORAGE_WEAR_WARNING_PERCENT,
)
from system_optimizer.core.storage_models import (
    DiagnosticCoverage,
    DiskEventSummary,
    FragmentationInfo,
    HealthTrend,
    PhysicalStorageInfo,
    SmartPredictiveInfo,
    StorageHealthAssessment,
    TrimStatusInfo,
    VolumeStorageInfo,
)

_GRADE_ORDER = {"normal": 0, "observe": 1, "warning": 2, "backup": 3}


def _set_grade(current: str, proposed: str) -> str:
    return proposed if _GRADE_ORDER[proposed] > _GRADE_ORDER[current] else current


def assess_storage_health(
    volumes: tuple[VolumeStorageInfo, ...],
    physical_disks: tuple[PhysicalStorageInfo, ...],
    events: DiskEventSummary,
    chkdsk_results: tuple[object, ...],
    trend: HealthTrend,
    *,
    smart_predictive: tuple[SmartPredictiveInfo, ...] = (),
    trim_status: tuple[TrimStatusInfo, ...] = (),
    fragmentation: tuple[FragmentationInfo, ...] = (),
    coverage: DiagnosticCoverage | None = None,
) -> StorageHealthAssessment:
    grade = "normal"
    reasons: list[str] = []
    physical_high_risk = False
    filesystem_high_risk = False

    for disk in physical_disks:
        health = disk.health_status.strip().lower()
        if health in {"unhealthy", "2", "pred fail", "failed"}:
            grade = _set_grade(grade, "backup")
            physical_high_risk = True
            reasons.append(f"{disk.friendly_name}: 물리 디스크 상태가 비정상으로 보고됨")
        elif health in {"warning", "1", "degraded", "stressed"}:
            grade = _set_grade(grade, "warning")
            reasons.append(f"{disk.friendly_name}: 물리 디스크 경고 상태")
        elif health in {"unknown", "5", ""}:
            grade = _set_grade(grade, "observe")
            reasons.append(f"{disk.friendly_name}: 물리 상태 정보가 불완전함")
        if disk.config_manager_error_code not in (None, 0):
            grade = _set_grade(grade, "warning")
            reasons.append(f"{disk.friendly_name}: Windows 장치 오류 코드 {disk.config_manager_error_code}")

        counter = disk.reliability
        if counter is None:
            continue
        uncorrected = int(counter.read_errors_uncorrected or 0) + int(counter.write_errors_uncorrected or 0)
        if uncorrected > 0:
            grade = _set_grade(grade, "backup")
            physical_high_risk = True
            reasons.append(f"{disk.friendly_name}: 수정되지 않은 읽기·쓰기 오류 {uncorrected}건")
        temperature = counter.temperature
        maximum = counter.temperature_max
        if temperature is not None and ((maximum is not None and maximum > 0 and temperature >= maximum) or temperature >= STORAGE_TEMPERATURE_CRITICAL_C):
            grade = _set_grade(grade, "backup")
            physical_high_risk = True
            reasons.append(f"{disk.friendly_name}: 저장장치 온도 {temperature}℃ 위험")
        elif temperature is not None and temperature >= STORAGE_TEMPERATURE_WARNING_C:
            grade = _set_grade(grade, "warning")
            reasons.append(f"{disk.friendly_name}: 저장장치 온도 {temperature}℃ 주의")
        elif temperature is not None and temperature >= STORAGE_TEMPERATURE_OBSERVE_C:
            grade = _set_grade(grade, "observe")
            reasons.append(f"{disk.friendly_name}: 저장장치 온도 {temperature}℃ 관찰")
        if counter.wear is not None and counter.wear >= STORAGE_WEAR_WARNING_PERCENT:
            grade = _set_grade(grade, "warning")
            reasons.append(f"{disk.friendly_name}: 마모 지표 {counter.wear}%")
        elif counter.wear is not None and counter.wear >= STORAGE_WEAR_OBSERVE_PERCENT:
            grade = _set_grade(grade, "observe")
            reasons.append(f"{disk.friendly_name}: 마모 지표 {counter.wear}% 관찰")
        max_latency = max(int(counter.read_latency_max or 0), int(counter.write_latency_max or 0))
        if max_latency > 10_000:
            grade = _set_grade(grade, "warning")
            reasons.append(f"{disk.friendly_name}: 최대 I/O 대기시간 {max_latency}ms")

    predict_failures = [item for item in smart_predictive if item.predict_failure is True]
    if predict_failures:
        grade = "backup"
        physical_high_risk = True
        reasons.append(f"SMART 예측 실패 상태 {len(predict_failures)}건 확인")

    for volume in volumes:
        if volume.space_status == "critical":
            grade = _set_grade(grade, "warning")
            reasons.append(f"{volume.drive}: {volume.space_reason}")
        elif volume.space_status == "warning":
            grade = _set_grade(grade, "warning")
            reasons.append(f"{volume.drive}: {volume.space_reason}")
        elif volume.space_status == "observe":
            grade = _set_grade(grade, "observe")
            reasons.append(f"{volume.drive}: {volume.space_reason}")

    for item in chkdsk_results:
        status = str(getattr(item, "status", "unknown"))
        drive = str(getattr(item, "drive", "?"))
        dirty = getattr(item, "dirty_bit", None)
        if status in {"attention", "failed"}:
            grade = _set_grade(grade, "warning")
            filesystem_high_risk = True
            reasons.append(f"{drive}: 파일시스템 점검 결과 확인 필요")
        elif status in {"timeout", "requires_admin", "permission_denied", "unsupported"}:
            grade = _set_grade(grade, "observe")
            reasons.append(f"{drive}: 파일시스템 점검을 완전히 수행하지 못함")
        if dirty is True:
            grade = _set_grade(grade, "warning")
            filesystem_high_risk = True
            reasons.append(f"{drive}: 볼륨 더티 비트 설정")

    if events.high_risk_count:
        grade = _set_grade(grade, "warning")
        reasons.append(f"최근 {events.lookback_days}일 고위험 저장장치 이벤트 {events.high_risk_count}건")
    elif events.status == "warning":
        grade = _set_grade(grade, "warning")
        reasons.append(
            f"최근 {events.lookback_days}일 저장장치 오류·반복 이벤트 확인 "
            f"(오류 {events.error_count}, 반복 {events.repeated_count})"
        )
    elif events.status == "observe":
        grade = _set_grade(grade, "observe")
        reasons.append(f"최근 {events.lookback_days}일 저장장치 경고 이벤트 {events.total_count}건")
    elif events.status == "unavailable":
        grade = _set_grade(grade, "observe")
        reasons.append("Windows 저장장치 이벤트 로그를 확인하지 못함")

    # TRIM is a configuration/performance signal, not direct evidence of media failure.
    if any(item.enabled is False for item in trim_status):
        grade = _set_grade(grade, "observe")
        reasons.append("Windows TRIM/UNMAP 삭제 알림이 비활성화된 파일시스템이 있습니다.")

    # Fragmentation scoring is intentionally modest and only used as an observe signal.
    if any(item.status == "warning" for item in fragmentation):
        grade = _set_grade(grade, "observe")
        reasons.append("조각화 분석에서 확인이 필요한 드라이브가 있습니다.")

    if trend.status == "warning":
        grade = _set_grade(grade, "warning")
        reasons.append(trend.summary)
    elif trend.status == "observe":
        grade = _set_grade(grade, "observe")
        reasons.append(trend.summary)

    if filesystem_high_risk and events.status == "warning":
        grade = _set_grade(grade, "backup")
        reasons.append("파일시스템 이상과 반복 저장장치 오류 이벤트가 함께 확인됨")
    if physical_high_risk:
        grade = "backup"

    titles = {
        "normal": "정상",
        "observe": "관찰 필요",
        "warning": "주의",
        "backup": "즉시 백업 권고",
    }
    unique_reasons = tuple(dict.fromkeys(reasons))
    if not unique_reasons:
        unique_reasons = ("읽기 전용 진단에서 뚜렷한 이상 징후가 발견되지 않았습니다.",)

    coverage_percent = coverage.percent if coverage is not None else 0
    confidence = coverage.level if coverage is not None else "보통"
    coverage_summary = coverage.summary if coverage is not None else ""
    return StorageHealthAssessment(
        grade=grade,
        title=titles[grade],
        reasons=unique_reasons,
        confidence=confidence,
        coverage_percent=coverage_percent,
        coverage_summary=coverage_summary,
    )
