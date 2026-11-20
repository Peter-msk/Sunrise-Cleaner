from __future__ import annotations

import locale
import os
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable, Sequence

from system_optimizer.core.disk_health import run_disk_health_check, run_disk_repair
from system_optimizer.core.drive_cleanup import run_drive_optimization
from system_optimizer.core.system_integrity import run_system_file_repair
from system_optimizer.core.storage_models import StorageDiagnosticsResult
from system_optimizer.core.windows_query import run_cancellable, system32_tool


@dataclass(frozen=True)
class DriveRecommendation:
    key: str
    title: str
    description: str
    reason: str
    drives: tuple[str, ...] = ()
    priority: str = "선택"
    estimated_time: str = "수 분"
    safety_note: str = "실행 전 열린 문서를 저장하세요."
    requires_admin: bool = False
    restart_possible: bool = False
    executable: bool = True
    selected_by_default: bool = False


@dataclass(frozen=True)
class DriveMaintenanceResult:
    key: str
    title: str
    status: str
    summary: str
    detail: str = ""


def launch_windows_disk_cleanup(
    drive: str,
    *,
    popen=None,
    platform_name: str | None = None,
) -> DriveMaintenanceResult:
    """Open Microsoft's Disk Cleanup UI for a drive under the current token.

    The app does not select cleanup categories or delete files in this action.
    The user reviews and confirms any removal in Windows' own UI.
    """
    normalized = str(drive).strip().upper().rstrip("\\")
    if len(normalized) != 2 or normalized[0] not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" or normalized[1] != ":":
        return DriveMaintenanceResult(
            "open_windows_disk_cleanup", "Windows 기본 정리 화면 열기", "failed",
            "드라이브 문자가 올바르지 않아 Windows 정리 화면을 열지 않았습니다.", normalized,
        )
    if (platform_name or os.name) != "nt":
        return DriveMaintenanceResult(
            "open_windows_disk_cleanup", "Windows 기본 정리 화면 열기", "unsupported",
            "Windows에서만 열 수 있는 기능입니다.", normalized,
        )

    command = [system32_tool("cleanmgr.exe"), "/d", normalized]
    launch = popen or subprocess.Popen
    creationflags = int(
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    try:
        launch(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            close_fds=True,
            creationflags=creationflags,
        )
    except Exception as exc:
        return DriveMaintenanceResult(
            "open_windows_disk_cleanup", "Windows 기본 정리 화면 열기", "failed",
            f"Windows 디스크 정리 화면을 열지 못했습니다: {exc}", normalized,
        )
    return DriveMaintenanceResult(
        "open_windows_disk_cleanup", "Windows 기본 정리 화면 열기", "launched",
        f"Windows 디스크 정리({normalized}) 화면을 열었습니다. Sunrise Cleaner는 파일을 삭제하지 않았습니다.",
        "Windows 화면에서 항목별 범위와 용량을 확인한 뒤 직접 선택하세요. 이전 Windows 설치 파일을 삭제하면 이전 버전으로 되돌릴 수 없습니다.",
    )


LogCB = Callable[[str, str], None]
ProgressCB = Callable[[int, int, str], None]


def _physical_high_risk(diagnostics: StorageDiagnosticsResult) -> bool:
    if diagnostics.assessment.grade == "backup":
        return True
    if any(item.predict_failure is True for item in getattr(diagnostics, "smart_predictive", ())):
        return True
    for disk in diagnostics.physical_disks:
        if disk.health_status.strip().lower() in {"unhealthy", "2", "pred fail", "failed"}:
            return True
        counter = disk.reliability
        if counter is not None:
            uncorrected = int(counter.read_errors_uncorrected or 0) + int(counter.write_errors_uncorrected or 0)
            if uncorrected > 0:
                return True
    return False


def _filesystem_warning_drives(diagnostics: StorageDiagnosticsResult) -> tuple[str, ...]:
    drives: list[str] = []
    for health in diagnostics.chkdsk_results:
        drive = str(getattr(health, "drive", "")).strip()
        status = str(getattr(health, "status", "unknown"))
        dirty = getattr(health, "dirty_bit", None)
        if drive and (status in {"attention", "failed"} or dirty is True):
            drives.append(drive)
    return tuple(dict.fromkeys(drives))


def _system_drive_warning(diagnostics: StorageDiagnosticsResult, warning_drives: tuple[str, ...]) -> bool:
    system_drives = {item.drive for item in diagnostics.volumes if item.system_volume}
    return bool(system_drives.intersection(warning_drives))


def _admin_recheck_drives(diagnostics: StorageDiagnosticsResult) -> tuple[str, ...]:
    drives: list[str] = []
    for health in diagnostics.chkdsk_results:
        drive = str(getattr(health, "drive", "")).strip()
        status = str(getattr(health, "status", "unknown"))
        if drive and status in {"requires_admin", "permission_denied"}:
            drives.append(drive)
    return tuple(dict.fromkeys(drives))


def _incomplete_nonadmin_status(diagnostics: StorageDiagnosticsResult) -> bool:
    return any(str(getattr(item, "status", "unknown")) in {"timeout", "unsupported", "cancelled"} for item in diagnostics.chkdsk_results)


def build_drive_recommendations(diagnostics: StorageDiagnosticsResult | None) -> list[DriveRecommendation]:
    """Translate read-only diagnostics into bounded, user-approved follow-up actions.

    A high-risk physical disk intentionally suppresses repair/optimization automation.
    In that condition the safest recommendation is backup-first and the program does
    not perform write-heavy remediation automatically.
    """
    if diagnostics is None:
        return []

    recommendations: list[DriveRecommendation] = []
    drives = tuple(dict.fromkeys(diagnostics.drives))
    warning_drives = _filesystem_warning_drives(diagnostics)
    admin_recheck_drives = _admin_recheck_drives(diagnostics)
    incomplete_other = _incomplete_nonadmin_status(diagnostics)
    high_risk = _physical_high_risk(diagnostics)
    low_space_volumes = tuple(
        item.drive for item in diagnostics.volumes if item.space_status in {"critical", "warning", "observe"}
    )
    low_space_system_volumes = tuple(
        item.drive for item in diagnostics.volumes
        if item.system_volume and item.space_status in {"critical", "warning", "observe"}
    )

    if high_risk:
        recommendations.append(
            DriveRecommendation(
                key="backup_first",
                title="중요 데이터 백업을 먼저 진행",
                description=(
                    "물리 저장장치 위험 신호가 있어 복구·최적화 명령보다 백업이 우선입니다. "
                    "이 상태에서는 프로그램이 쓰기 작업을 자동 실행하지 않습니다."
                ),
                reason=" / ".join(diagnostics.assessment.reasons[:3]),
                drives=drives,
                priority="최우선",
                estimated_time="사용자 데이터량에 따라 다름",
                safety_note="복구·최적화보다 별도 저장장치로 중요 파일을 먼저 보존하세요.",
                requires_admin=False,
                executable=False,
                selected_by_default=False,
            )
        )
        return recommendations

    coverage = getattr(diagnostics, "coverage", None)
    if coverage is not None and coverage.level == "제한":
        recommendations.append(
            DriveRecommendation(
                key="diagnostic_limited",
                title="드라이브 진단 범위가 제한됨",
                description=(
                    "일부 SMART·물리 디스크·이벤트·파일시스템 신호를 확인하지 못했습니다. "
                    "이 상태를 '정상'으로 단정하지 않고 확인 가능한 범위만 표시합니다."
                ),
                reason=coverage.summary + (f" / 미확인: {', '.join(coverage.missing[:4])}" if coverage.missing else ""),
                drives=drives,
                priority="확인 필요",
                estimated_time="-",
                safety_note="진단 공급자가 제공되지 않는 장치는 제조사 도구 등 별도 확인이 필요할 수 있습니다.",
                requires_admin=False,
                restart_possible=False,
                executable=False,
                selected_by_default=False,
            )
        )

    trim_disabled = tuple(item.file_system for item in getattr(diagnostics, "trim_status", ()) if item.enabled is False)
    if trim_disabled:
        recommendations.append(
            DriveRecommendation(
                key="trim_disabled",
                title="TRIM/UNMAP 설정 확인 필요",
                description="SSD/NVMe의 삭제 알림(TRIM/UNMAP) 설정이 비활성 상태로 확인되었습니다. 현재 버전은 시스템 전역 설정을 자동 변경하지 않습니다.",
                reason=f"비활성 파일시스템: {', '.join(trim_disabled)}",
                drives=drives,
                priority="관찰",
                estimated_time="-",
                safety_note="이 항목은 상태 안내 전용이며 자동으로 Windows 전역 설정을 변경하지 않습니다.",
                requires_admin=False,
                restart_possible=False,
                executable=False,
                selected_by_default=False,
            )
        )

    if admin_recheck_drives:
        recommendations.append(
            DriveRecommendation(
                key="rerun_health_limited",
                title="파일 시스템 점검 결과가 일부 제한됨",
                description=(
                    "선택한 드라이브에서 CHKDSK 읽기 전용 검사를 현재 Windows 계정으로 다시 시도합니다. "
                    "Windows가 권한을 거부하면 실패 사유를 결과에 표시합니다."
                ),
                reason=f"다시 확인할 드라이브: {', '.join(admin_recheck_drives)}",
                drives=admin_recheck_drives,
                priority="확인 범위 제한",
                estimated_time="-",
                safety_note="UAC를 띄우지 않고 현재 프로그램 권한으로만 시도합니다.",
                requires_admin=True,
                restart_possible=False,
                executable=True,
                selected_by_default=False,
            )
        )

    if warning_drives:
        recommendations.append(
            DriveRecommendation(
                key="repair_file_system",
                title="파일 시스템 오류 확인 필요",
                description=(
                    "선택하면 CHKDSK /F로 파일 시스템 복구를 시도합니다. UAC를 띄우거나 볼륨을 강제로 분리하지 않습니다. "
                    "시스템 드라이브의 다음 재시작 검사는 별도 확인 후에만 예약하며, 권한 거부는 결과에 표시합니다."
                ),
                reason=f"파일시스템 확인 필요: {', '.join(warning_drives)}",
                drives=warning_drives,
                priority="권장",
                estimated_time="수 분~수십 분",
                safety_note="파일 시스템을 변경할 수 있으므로 중요 파일을 백업하세요. 강제 분리는 거부하며 재시작 검사는 별도 확인을 받습니다.",
                requires_admin=True,
                restart_possible=True,
                executable=True,
                selected_by_default=False,
            )
        )

    if _system_drive_warning(diagnostics, warning_drives):
        recommendations.append(
            DriveRecommendation(
                key="system_file_repair",
                title="Windows 시스템 파일 검사·복구",
                description="선택하면 Windows 보호 시스템 파일을 SFC /scannow로 검사하고 가능한 손상을 복구합니다. 현재 권한으로 시도하며 권한 거부 시 사유를 표시합니다.",
                reason="시스템 드라이브의 파일시스템 점검에서 확인이 필요한 상태가 감지되었습니다.",
                drives=(),
                priority="선택",
                estimated_time="약 10~30분",
                safety_note="검사·복구에 수 분 이상 걸릴 수 있습니다. 작업 중 전원을 끄지 마세요. UAC는 요청하지 않습니다.",
                requires_admin=True,
                restart_possible=False,
                executable=True,
                selected_by_default=False,
            )
        )

    if low_space_volumes:
        if low_space_system_volumes:
            recommendations.append(
                DriveRecommendation(
                    key="open_windows_disk_cleanup",
                    title="Windows 기본 정리 항목 확인",
                    description=(
                        "Microsoft 디스크 정리 화면을 현재 계정으로 엽니다. Sunrise Cleaner는 이 작업에서 삭제하지 않으며, "
                        "Windows가 제공하는 업데이트·설치 정리 항목은 Windows 화면에서 직접 검토합니다."
                    ),
                    reason=f"시스템 드라이브 여유 공간이 낮음: {', '.join(low_space_system_volumes)}",
                    drives=low_space_system_volumes,
                    priority="선택",
                    estimated_time="항목에 따라 다름",
                    safety_note="이전 Windows 설치 파일을 삭제하면 이전 버전으로 되돌릴 수 없습니다.",
                    requires_admin=False,
                    restart_possible=False,
                    executable=True,
                    selected_by_default=False,
                )
            )
        recommendations.append(
            DriveRecommendation(
                key="rerun_cleanup_scan",
                title="공간 확보용 정리 후보 검색",
                description=(
                    "공간이 부족하거나 관찰이 필요한 드라이브가 있어 Sunrise Cleaner의 정리 전용 흐름을 바로 시작합니다. "
                    "검색 후 실제 삭제는 기존처럼 사용자가 최종 승인한 항목만 수행합니다."
                ),
                reason=f"공간 관찰/부족: {', '.join(low_space_volumes)}",
                drives=low_space_volumes,
                priority="권장" if any(item.space_status in {"critical", "warning"} for item in diagnostics.volumes) else "선택",
                estimated_time="환경에 따라 수 분",
                safety_note="검색만으로 삭제되지 않으며 삭제 후보 선택창에서 다시 승인합니다.",
                requires_admin=False,
                restart_possible=False,
                selected_by_default=False,
            )
        )

    # Optimization is deliberately low priority because Windows normally performs
    # scheduled optimization itself. It is offered only when no filesystem warning
    # or high-risk hardware signal was found.
    coverage_ok = coverage is None or coverage.level in {"높음", "보통"}
    health_ok_for_optimize = diagnostics.assessment.grade in {"normal", "observe"} and diagnostics.events.status in {"healthy", "normal", "observe"}
    if drives and coverage_ok and health_ok_for_optimize and not trim_disabled and not warning_drives and not admin_recheck_drives and not incomplete_other:
        recommendations.append(
            DriveRecommendation(
                key="optimize_drives",
                title="Windows 드라이브 최적화 실행",
                description="선택한 드라이브에 Windows 최적화(/O)를 현재 계정 권한으로 실행합니다. Windows가 허용하지 않으면 거부 사유를 표시합니다.",
                reason="파일시스템 위험 신호는 없으며 선택적으로 저장장치 최적화를 수행할 수 있습니다.",
                drives=drives,
                priority="선택",
                estimated_time="수 초~수십 분",
                safety_note="노트북은 전원 연결을 권장합니다. 실행 중 강제 종료하지 마세요.",
                requires_admin=True,
                restart_possible=False,
                executable=True,
                selected_by_default=False,
            )
        )

    if not recommendations:
        recommendations.append(
            DriveRecommendation(
                key="no_action",
                title="추가 보완 작업 없음",
                description="현재 읽기 전용 점검에서는 사용자가 즉시 실행할 보완 작업이 필요하지 않습니다.",
                reason=diagnostics.assessment.reasons[0] if diagnostics.assessment.reasons else "뚜렷한 이상 징후가 없습니다.",
                drives=drives,
                priority="정상",
                estimated_time="-",
                safety_note="정기적으로 다시 점검하면 이전 검사 대비 추세를 확인할 수 있습니다.",
                requires_admin=False,
                restart_possible=False,
                executable=False,
                selected_by_default=False,
            )
        )
    return recommendations


def _log(log_cb: LogCB | None, level: str, text: str) -> None:
    if log_cb is not None:
        log_cb(level, text)


def execute_drive_recommendations(
    recommendations: Sequence[DriveRecommendation],
    cancel_token: threading.Event,
    log_cb: LogCB | None = None,
    progress_cb: ProgressCB | None = None,
    *,
    allow_restart_schedule: bool = False,
) -> list[DriveMaintenanceResult]:
    results: list[DriveMaintenanceResult] = []
    total = max(1, len(recommendations))
    done = 0

    def advance(label: str) -> None:
        nonlocal done
        done += 1
        if progress_cb is not None:
            progress_cb(min(done, total), total, label)

    for item in recommendations:
        if cancel_token.is_set():
            results.append(DriveMaintenanceResult(item.key, item.title, "cancelled", "사용자 요청으로 실행하지 않았습니다."))
            advance(item.title)
            continue
        if not item.executable:
            results.append(DriveMaintenanceResult(item.key, item.title, "info", item.description, item.reason))
            advance(item.title)
            continue

        supported_keys = {
            "rerun_cleanup_scan", "open_windows_disk_cleanup", "rerun_health_limited", "repair_file_system",
            "system_file_repair", "optimize_drives",
        }
        if item.key not in supported_keys:
            results.append(DriveMaintenanceResult(item.key, item.title, "blocked", "지원하지 않는 작업 식별자라 실행하지 않았습니다."))
            advance(item.title)
            continue

        _log(log_cb, "INFO", f"[드라이브 보완] {item.title} 시작")
        if item.key == "rerun_cleanup_scan":
            # This action starts the regular candidate search. The existing
            # cleanup approval remains a separate user decision; no files are
            # deleted by this recommendation itself.
            summary = "정리 전용 검색을 이어서 시작할 준비가 완료되었습니다."
            results.append(DriveMaintenanceResult(item.key, item.title, "deferred", summary))
            _log(log_cb, "INFO", f"[드라이브 보완] {summary}")
            advance(item.title)
            continue

        if item.key == "open_windows_disk_cleanup":
            if not item.drives:
                results.append(DriveMaintenanceResult(item.key, item.title, "failed", "열 드라이브가 지정되지 않았습니다."))
            else:
                opened = [launch_windows_disk_cleanup(drive) for drive in dict.fromkeys(item.drives)]
                results.extend(opened)
                status = _aggregate_operation_status(result.status for result in opened)
                summary = " / ".join(
                    result.summary + (f" · {result.detail}" if result.detail else "")
                    for result in opened
                )
                results[-len(opened):] = [DriveMaintenanceResult(item.key, item.title, status, summary)]
            latest = results[-1]
            _log(log_cb, "INFO" if latest.status in {"launched", "completed"} else "WARN", f"[드라이브 보완] {latest.summary}")
            advance(item.title)
            continue

        drives = tuple(dict.fromkeys(str(drive).strip().upper().rstrip("\\") for drive in item.drives if str(drive).strip()))

        def report_progress(_elapsed: float, label: str) -> None:
            if progress_cb is not None:
                progress_cb(min(done, total), total, label)

        if item.key == "rerun_health_limited":
            if not drives:
                results.append(DriveMaintenanceResult(item.key, item.title, "failed", "다시 검사할 드라이브가 없습니다."))
            else:
                checks = [run_disk_health_check(drive, cancel_token, report_progress) for drive in drives]
                summaries = [f"{check.drive}: {check.summary}" for check in checks]
                status = _aggregate_operation_status(check.status for check in checks)
                results.append(DriveMaintenanceResult(item.key, item.title, status, " / ".join(summaries), "\n".join(check.detail for check in checks if check.detail)))
        elif item.key == "repair_file_system":
            if not drives:
                results.append(DriveMaintenanceResult(item.key, item.title, "failed", "복구할 드라이브가 없습니다."))
            else:
                checks = [
                    run_disk_repair(drive, cancel_token, allow_restart_schedule=allow_restart_schedule, progress_cb=report_progress)
                    for drive in drives
                ]
                summaries = [f"{check.drive}: {check.summary}" for check in checks]
                status = _aggregate_operation_status(check.status for check in checks)
                results.append(DriveMaintenanceResult(item.key, item.title, status, " / ".join(summaries), "\n".join(check.detail for check in checks if check.detail)))
        elif item.key == "system_file_repair":
            result = run_system_file_repair(cancel_token, report_progress)
            low = result.output.casefold()
            if result.status in {"cancelled", "timeout", "unsupported"}:
                status = result.status
                summary = result.output or f"SFC /scannow {status}"
            elif result.return_code in {5, 740} or any(token in low for token in ("access is denied", "access denied", "requires elevation", "액세스가 거부", "권한이 없습니다", "winerror 5", "winerror 740")):
                status = "permission_denied"
                summary = "현재 Windows 권한으로 SFC /scannow가 거부됐습니다. UAC를 요청하지 않았습니다."
            elif result.status == "completed" and result.return_code == 0:
                status = "completed"
                summary = _system_file_repair_summary(result.output)
            else:
                status = "failed"
                summary = f"SFC /scannow 실행 실패 (종료 코드 {result.return_code})"
            results.append(DriveMaintenanceResult(item.key, item.title, status, summary, result.output[-4000:]))
        elif item.key == "optimize_drives":
            if not drives:
                results.append(DriveMaintenanceResult(item.key, item.title, "failed", "최적화할 드라이브가 없습니다."))
            else:
                checks = [run_drive_optimization(drive, cancel_token) for drive in drives]
                summaries = [f"{check.drive}: {check.summary}" for check in checks]
                status = _aggregate_operation_status(check.status for check in checks)
                results.append(DriveMaintenanceResult(item.key, item.title, status, " / ".join(summaries), "\n".join(check.detail for check in checks if check.detail)))

        latest = results[-1]
        _log(log_cb, "INFO" if latest.status in {"completed", "scheduled", "launched"} else "WARN", f"[드라이브 보완] {latest.summary}")
        advance(item.title)
    return results


def _aggregate_operation_status(statuses) -> str:
    values = tuple(str(status) for status in statuses)
    for status in ("permission_denied", "confirmation_required", "cancelled", "timeout", "failed", "unsupported", "blocked"):
        if status in values:
            return status
    if values and all(status == "scheduled" for status in values):
        return "scheduled"
    if values and all(status == "launched" for status in values):
        return "launched"
    return "completed"


def _system_file_repair_summary(output: str) -> str:
    low = (output or "").casefold()
    if "did not find any integrity violations" in low or "무결성 위반을 발견하지" in output:
        return "SFC 완료 · 보호된 시스템 파일에 무결성 위반이 없습니다."
    if "successfully repaired" in low or "복구했습니다" in output or "복구했습니다." in output:
        return "SFC 완료 · Windows가 손상된 시스템 파일을 복구했습니다."
    return "SFC /scannow가 완료됐습니다. 세부 결과를 확인하세요."
