from __future__ import annotations

from typing import Any, Mapping

from system_optimizer.core.workflow_feature_steps import (
    PerformanceStepResult,
    SecurityScanStepResult,
    SpaceRecoveryStepResult,
    run_performance_step,
    run_security_scan_step,
    run_space_recovery_step,
)


def run_space_recovery_feature(
    *,
    manager: Any,
    selected_drives: tuple[str, ...],
    offsets: Mapping[str, tuple[float, float]],
) -> SpaceRecoveryStepResult:
    start, width = offsets["space_recovery"]
    manager.logger.log("용량 확보 센터 분석을 시작합니다. 삭제는 수행하지 않습니다.", "INFO")
    return run_space_recovery_step(
        selected_drives=selected_drives,
        cancel_token=manager.cancel_token,
        search_progress_cb=manager.search_progress_cb,
        start=start,
        width=width,
    )


def run_security_performance_features(
    *,
    manager: Any,
    selected_drives: tuple[str, ...],
    security_enabled: bool,
    performance_enabled: bool,
    offsets: Mapping[str, tuple[float, float]],
) -> tuple[SecurityScanStepResult | None, PerformanceStepResult | None]:
    security_step: SecurityScanStepResult | None = None
    performance_step: PerformanceStepResult | None = None
    if security_enabled and not manager.cancel_token.is_set():
        start, width = offsets["security_scan"]
        manager.logger.log("보안 노출·백신 상태 점검을 시작합니다. 읽기 전용입니다.", "INFO")
        security_step = run_security_scan_step(
            cancel_token=manager.cancel_token,
            search_progress_cb=manager.search_progress_cb,
            start=start,
            width=width,
        )
    if performance_enabled and not manager.cancel_token.is_set():
        start, width = offsets["performance_test"]
        manager.logger.log("사용자 승인된 드라이브 성능 샘플 검사를 시작합니다.", "INFO")
        performance_step = run_performance_step(
            selected_drives=selected_drives,
            cancel_token=manager.cancel_token,
            search_progress_cb=manager.search_progress_cb,
            start=start,
            width=width,
        )
    return security_step, performance_step
