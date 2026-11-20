from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from system_optimizer.core.activex_cleanup import (
    build_activex_cleanup_candidates,
    build_orphan_downloaded_program_candidates,
)
from system_optimizer.core.disk_health import normalize_drive, order_selected_drives, run_disk_health_check
from system_optimizer.core.storage_diagnostics import build_storage_summary, collect_storage_preflight
from system_optimizer.core.storage_models import StorageDiagnosticsResult
from system_optimizer.core.programs import analyze_programs
from system_optimizer.core.system_diagnostics import collect_system_diagnostics
from system_optimizer.core.diagnostic_models import SystemDiagnosticResult
from system_optimizer.core.file_analysis import FileAnalysisResult, analyze_file_roots, default_user_roots
from system_optimizer.core.space_recovery import SpaceRecoveryResult, collect_space_recovery
from system_optimizer.core.security_scan import SecurityScanResult, run_security_scan
from system_optimizer.core.drive_performance import DrivePerformanceResult, run_drive_performance_test
from system_optimizer.models import CleanupCandidate, ProgramInfo
from system_optimizer.utils.filesystem import format_size
from system_optimizer.utils.logger import Logger

SearchProgressCB = Callable[[float, str, str, str, str, str], None]


@dataclass(frozen=True)
class ProgramsActiveXStepResult:
    installed_programs: list[ProgramInfo]
    candidates: list[CleanupCandidate]
    summary_lines: list[str]


@dataclass(frozen=True)
class DiskHealthStepResult:
    summary_lines: list[str]
    drives: tuple[str, ...]
    final_state: str
    diagnostics: StorageDiagnosticsResult


@dataclass(frozen=True)
class SystemDiagnosticsStepResult:
    result: SystemDiagnosticResult
    summary_lines: list[str]
    final_state: str


@dataclass(frozen=True)
class FileAnalysisStepResult:
    result: FileAnalysisResult
    summary_lines: list[str]
    final_state: str


@dataclass(frozen=True)
class SpaceRecoveryStepResult:
    result: SpaceRecoveryResult


@dataclass(frozen=True)
class SecurityScanStepResult:
    result: SecurityScanResult


@dataclass(frozen=True)
class PerformanceStepResult:
    result: DrivePerformanceResult


def run_programs_activex_step(
    *,
    cancel_token: threading.Event,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> ProgramsActiveXStepResult:
    """Analyze installed programs and ActiveX through one explicit feature boundary."""
    search_progress_cb(
        start,
        "오래된 프로그램/ActiveX 분석 중...",
        "-",
        "-",
        "설치 정보 및 ActiveX 사용 흔적 확인",
        "run",
    )
    installed_programs = analyze_programs(cancel_token)
    activex_candidates = build_activex_cleanup_candidates(cancel_token)
    orphan_candidates = build_orphan_downloaded_program_candidates(cancel_token)
    search_progress_cb(
        start + width,
        "오래된 프로그램/ActiveX 분석 완료",
        "-",
        "-",
        f"설치 프로그램 {len(installed_programs)}개 / ActiveX 후보 {len(activex_candidates)}개",
        "run",
    )

    old_programs: list[tuple[str, int, datetime]] = []
    now = datetime.now()
    for info in installed_programs:
        if info.install_date is None:
            continue
        days_old = (now - info.install_date).days
        if days_old >= 365:
            old_programs.append((info.name, days_old, info.install_date))
    old_programs.sort(key=lambda item: item[1], reverse=True)

    summary = [f"🔍 [오래된 프로그램] 1년 이상 경과된 앱 {len(old_programs)}개"]
    for name, days, install_date in old_programs[:15]:
        summary.append(f"  - {name} ({days}일 경과 / 설치일 {install_date.strftime('%Y-%m-%d')})")

    removable = sum(1 for item in activex_candidates if item.deletion_scope == "activex_unregister")
    review_only = len(activex_candidates) - removable
    summary.extend(
        [
            f"🧩 [ActiveX 제거 후보] {len(activex_candidates)}개",
            f"  - 자동 안전 제거 가능: {removable}개 / 수동 제거 안내·잠금: {review_only}개",
            (
                "🗂️ [ActiveX 고아 파일 검토] 365일 이상·전체 레지스트리 미참조 후보 "
                f"{len(orphan_candidates)}개 / {format_size(sum(item.size for item in orphan_candidates))}"
            ),
            "  - Distribution Units와 CLSID/InprocServer32 32·64비트 전체 역참조가 모두 없는 파일만 표시합니다.",
            "  - 다른 설치 프로그램 소유 가능성 때문에 자동 삭제하지 않고 검토 전용으로 잠급니다.",
            "  - 마지막 사용일이 없거나 6개월 이상 미사용인 등록 ActiveX만 제거 후보화하며 모두 기본 미선택입니다.",
            "  - 최근 사용 흔적이 확인된 ActiveX는 설치일이 오래되어도 후보에서 제외합니다.",
            "",
        ]
    )
    return ProgramsActiveXStepResult(
        installed_programs=installed_programs,
        candidates=[*activex_candidates, *orphan_candidates],
        summary_lines=summary,
    )


def run_disk_health_step(
    *,
    selected_drives: tuple[str, ...],
    include_fragmentation: bool,
    cancel_token: threading.Event,
    logger: Logger,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> DiskHealthStepResult:
    """Run the read-only storage health pipeline through modular feature boundaries."""
    system_drive = normalize_drive(os.environ.get("SystemDrive", "C:"))
    drives = order_selected_drives(selected_drives, system_drive)
    detail_mode = " + 조각화 정밀 분석" if include_fragmentation else ""
    logger.log(f"드라이브 및 저장장치 건강 진단을 시작합니다{detail_mode}. 대상: {', '.join(drives)}", "INFO")

    preflight_width = width * 0.28
    chkdsk_width = width * 0.64
    finalize_width = width - preflight_width - chkdsk_width

    def preflight_progress(elapsed: float, label: str) -> None:
        ratio = min(max(float(elapsed), 0.0) / 80.0, 0.95)
        search_progress_cb(
            start + preflight_width * ratio,
            "저장장치 인벤토리·이벤트·건강정보 조회 중...",
            ", ".join(drives),
            "읽기 전용 진단",
            label,
            "run",
        )

    preflight = collect_storage_preflight(
        drives,
        system_drive,
        cancel_token,
        preflight_progress,
        include_fragmentation=include_fragmentation,
    )

    chkdsk_results = []
    per_width = chkdsk_width / max(len(drives), 1)
    for position, drive in enumerate(drives):
        if cancel_token.is_set():
            break
        drive_start = start + preflight_width + per_width * position
        search_progress_cb(
            drive_start,
            f"파일시스템 읽기 전용 점검 준비({position + 1}/{len(drives)})...",
            drive,
            "CHKDSK 읽기 전용",
            "복구 옵션 /f·/r·/x 사용 안 함",
            "run",
        )

        def disk_health_progress(
            elapsed: float,
            label: str,
            _start: float = drive_start,
            _width: float = per_width,
            _drive: str = drive,
        ) -> None:
            ratio = min(elapsed / 120.0, 0.92)
            search_progress_cb(
                _start + _width * ratio,
                f"파일시스템 읽기 전용 점검 중({_drive})...",
                _drive,
                "CHKDSK 읽기 전용",
                f"{label} / {elapsed:.1f}초",
                "run",
            )

        health = run_disk_health_check(drive, cancel_token, disk_health_progress)
        chkdsk_results.append(health)
        if health.status in {"requires_admin", "permission_denied", "unsupported"}:
            break

    search_progress_cb(
        start + preflight_width + chkdsk_width,
        "종합 건강등급·이전 검사 추세 계산 중...",
        ", ".join(drives),
        "진단 결과 통합",
        "개인 식별정보를 제외한 검사 이력 저장",
        "run",
    )
    diagnostics = build_storage_summary(drives, preflight, tuple(chkdsk_results))
    search_progress_cb(
        start + preflight_width + chkdsk_width + finalize_width,
        f"저장장치 건강 진단 완료 · {diagnostics.assessment.title}",
        ", ".join(drives),
        "읽기 전용 진단 완료",
        f"물리 디스크 {len(diagnostics.physical_disks)}개 / 볼륨 {len(diagnostics.volumes)}개",
        diagnostics.final_state,
    )
    return DiskHealthStepResult(
        summary_lines=list(diagnostics.summary_lines),
        drives=drives,
        final_state=diagnostics.final_state,
        diagnostics=diagnostics,
    )

def run_system_diagnostics_step(
    *,
    cancel_token: threading.Event,
    logger: Logger,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> SystemDiagnosticsStepResult:
    """Run read-only Windows integrity, update-health and startup analysis."""
    logger.log("Windows 시스템 건강 진단을 시작합니다. 자동 복구는 실행하지 않습니다.", "INFO")

    def progress(ratio: float, label: str) -> None:
        search_progress_cb(
            start + width * min(max(float(ratio), 0.0), 0.98),
            "Windows 시스템 건강 진단 중...",
            "Windows 구성요소·업데이트·시작프로그램",
            "읽기 전용",
            label,
            "run",
        )

    result = collect_system_diagnostics(cancel_token, progress)
    search_progress_cb(
        start + width,
        "Windows 시스템 건강 진단 완료",
        "-",
        "자동 복구 없음",
        f"검사 {len(result.checks)}개 / 문제 카드 {len(result.cards)}개",
        result.final_state,
    )
    return SystemDiagnosticsStepResult(result, list(result.summary_lines), result.final_state)

def run_file_analysis_step(
    *,
    cancel_token: threading.Event,
    logger: Logger,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> FileAnalysisStepResult:
    """Analyze user-folder large/duplicate files without creating delete candidates."""
    roots = default_user_roots()
    logger.log(f"사용자 폴더 대용량·중복 파일 분석 시작: 루트 {len(roots)}개", "INFO")

    def progress(ratio: float, label: str) -> None:
        search_progress_cb(
            start + width * min(max(float(ratio), 0.0), 0.98),
            "사용자 폴더 대용량·중복 분석 중...",
            ", ".join(roots) if roots else "사용자 표준 폴더 미확인",
            "분석 전용",
            label,
            "run",
        )

    result = analyze_file_roots(roots, cancel_token, progress)
    search_progress_cb(
        start + width,
        "사용자 폴더 대용량·중복 분석 완료",
        "-",
        "자동삭제 없음",
        f"파일 {result.scanned_files:,}개 / 대용량 {len(result.large_files)}개 / 중복 {len(result.duplicate_groups)}그룹",
        "warn" if result.truncated else "done",
    )
    return FileAnalysisStepResult(result, list(result.summary_lines), "warn" if result.truncated else "done")


def run_space_recovery_step(
    *,
    selected_drives: tuple[str, ...],
    cancel_token: threading.Event,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> SpaceRecoveryStepResult:
    """Build an approval-ready space dashboard without deleting anything."""
    def progress(ratio: float, label: str, path: str, item_count: int, size: int) -> None:
        search_progress_cb(
            start + width * min(max(float(ratio), 0.0), 0.98),
            "용량 확보 센터 분석 중...",
            path,
            ", ".join(selected_drives) if selected_drives else "시스템 드라이브",
            f"{label} / 항목 {int(item_count):,}개 / {format_size(int(size))}",
            "run",
        )

    result = collect_space_recovery(selected_drives, cancel_token, progress)
    search_progress_cb(
        start + width,
        "용량 확보 센터 분석 완료",
        "-",
        ", ".join(result.drives),
        f"드라이브 {len(result.reports)}개 / 후보 {len(result.candidates):,}개",
        result.final_state,
    )
    return SpaceRecoveryStepResult(result)


def run_security_scan_step(
    *,
    cancel_token: threading.Event,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> SecurityScanStepResult:
    """Run bounded exposure analysis; Defender execution is a separate UI action."""
    def progress(ratio: float, label: str, path: str) -> None:
        search_progress_cb(
            start + width * min(max(float(ratio), 0.0), 0.98),
            "보안 노출·백신 상태 점검 중...",
            path,
            "읽기 전용",
            label,
            "run",
        )

    result = run_security_scan(cancel_token, progress)
    search_progress_cb(
        start + width,
        "보안 노출·백신 상태 점검 완료",
        "-",
        "읽기 전용",
        f"파일 {result.scanned_files:,}개 / 검토 {len(result.findings):,}개",
        result.final_state,
    )
    return SecurityScanStepResult(result)


def run_performance_step(
    *,
    selected_drives: tuple[str, ...],
    cancel_token: threading.Event,
    search_progress_cb: SearchProgressCB,
    start: float,
    width: float,
) -> PerformanceStepResult:
    """Run the explicitly approved, bounded temporary-file performance sample."""
    def progress(ratio: float, label: str, detail: str) -> None:
        search_progress_cb(
            start + width * min(max(float(ratio), 0.0), 0.98),
            "드라이브 성능 샘플 검사 중...",
            detail,
            ", ".join(selected_drives) if selected_drives else "시스템 드라이브",
            label,
            "run",
        )

    result = run_drive_performance_test(selected_drives, cancel_token, progress)
    search_progress_cb(
        start + width,
        "드라이브 성능 샘플 검사 완료",
        "-",
        ", ".join(result.drives),
        f"프로필 {len(result.profiles):,}개 / 반복 샘플 {len(result.samples):,}개 / 임시 파일 즉시 삭제",
        result.final_state,
    )
    return PerformanceStepResult(result)
