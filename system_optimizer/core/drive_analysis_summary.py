from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from system_optimizer.core.storage_models import StorageDiagnosticsResult, VolumeStorageInfo
from system_optimizer.core.space_recovery import SpaceRecoveryResult, SpaceDriveReport


@dataclass(frozen=True)
class DriveAnalysisSummary:
    drive: str
    total_bytes: int = 0
    free_bytes: int = 0
    used_bytes: int = 0
    used_percent: float = 0.0
    free_percent: float = 0.0
    file_system: str = ""
    system_volume: bool = False
    space_status: str = "unknown"
    health_title: str = "분석 대기"
    health_grade: str = "unknown"
    coverage_level: str = "미확인"
    chkdsk_status: str = "미확인"
    chkdsk_summary: str = "분석 전"
    fragmentation_percent: float | None = None
    fragmentation_status: str = "미확인"
    fragmentation_summary: str = "분석 전"
    trim_summary: str = "미확인"
    media_type: str = "미확인"
    device_name: str = "미확인"
    reclaimable_bytes: int = 0
    top_consumers: tuple[tuple[str, int], ...] = ()
    allow_optimize: bool = False
    allow_temp_cache: bool = True
    cleanup_note: str = "분석 완료 후 정리 여부를 선택할 수 있습니다."
    analyzed: bool = False


def _volume_for_drive(diagnostics: StorageDiagnosticsResult | None, drive: str) -> VolumeStorageInfo | None:
    if diagnostics is None:
        return None
    wanted = str(drive).upper().rstrip("\\")
    for volume in diagnostics.volumes:
        if str(volume.drive).upper().rstrip("\\") == wanted:
            return volume
    return None


def _space_report_for_drive(space_recovery: SpaceRecoveryResult | None, drive: str) -> SpaceDriveReport | None:
    if space_recovery is None:
        return None
    wanted = str(drive).upper().rstrip("\\")
    for report in space_recovery.reports:
        if str(report.drive).upper().rstrip("\\") == wanted:
            return report
    return None


def build_drive_analysis_summary(
    drive: str,
    diagnostics: StorageDiagnosticsResult | None,
    space_recovery: SpaceRecoveryResult | None = None,
) -> DriveAnalysisSummary:
    drive = str(drive).strip().upper().rstrip("\\") or "C:"
    volume = _volume_for_drive(diagnostics, drive)
    space_report = _space_report_for_drive(space_recovery, drive)

    total = int(getattr(volume, "total_bytes", 0) or getattr(space_report, "total_bytes", 0) or 0)
    free = int(getattr(volume, "free_bytes", 0) or getattr(space_report, "free_bytes", 0) or 0)
    used = max(0, total - free)
    used_pct = (used / total * 100.0) if total else 0.0
    free_pct = (free / total * 100.0) if total else 0.0

    if diagnostics is None:
        return DriveAnalysisSummary(
            drive=drive,
            total_bytes=total,
            free_bytes=free,
            used_bytes=used,
            used_percent=used_pct,
            free_percent=free_pct,
            file_system=str(getattr(volume, "file_system", "") or ""),
            system_volume=bool(getattr(volume, "system_volume", False)),
            space_status=str(getattr(volume, "space_status", "unknown") or "unknown"),
            reclaimable_bytes=int(getattr(space_report, "reclaimable_bytes", 0) or 0),
            top_consumers=tuple(getattr(space_report, "top_consumers", ()) or ())[:3],
            analyzed=False,
        )

    chkdsk_status = "미확인"
    chkdsk_summary = "결과 없음"
    for item in diagnostics.chkdsk_results:
        if str(getattr(item, "drive", "")).upper().rstrip("\\") == drive:
            chkdsk_status = str(getattr(item, "status", "unknown") or "unknown")
            chkdsk_summary = str(getattr(item, "summary", "") or chkdsk_status)
            break

    frag_pct: float | None = None
    frag_status = "미분석"
    frag_summary = "조각화 분석 미선택"
    for item in diagnostics.fragmentation:
        if str(getattr(item, "drive", "")).upper().rstrip("\\") == drive:
            value = getattr(item, "fragmented_percent", None)
            frag_pct = float(value) if value is not None else None
            frag_status = str(getattr(item, "status", "unknown") or "unknown")
            frag_summary = str(getattr(item, "summary", "") or frag_status)
            break

    trim_summary = "미확인"
    fs_name = str(getattr(volume, "file_system", "") or "")
    for item in diagnostics.trim_status:
        if fs_name and str(getattr(item, "file_system", "")).upper() == fs_name.upper():
            trim_summary = str(getattr(item, "summary", "") or "미확인")
            break

    media_type = "미확인"
    device_name = "미확인"
    disk_numbers = set(getattr(volume, "disk_numbers", ()) or ())
    for disk in diagnostics.physical_disks:
        disk_no = getattr(disk, "disk_number", None)
        volumes = {str(v).upper().rstrip("\\") for v in (getattr(disk, "volumes", ()) or ())}
        if (disk_no is not None and disk_no in disk_numbers) or drive in volumes:
            media_type = str(getattr(disk, "media_type", "") or "미확인")
            device_name = str(getattr(disk, "friendly_name", "") or getattr(disk, "model", "") or "미확인")
            break

    high_risk = diagnostics.assessment.grade == "backup"
    allow_optimize = False
    cleanup_note = "대용량·중복·오래된 파일 분석과 임시·캐시 정리를 현재 권한에서 실행할 수 있습니다."
    if high_risk:
        cleanup_note = "물리 저장장치 위험 신호 · 정리보다 중요 데이터 백업을 우선하세요."

    coverage = getattr(diagnostics, "coverage", None)
    return DriveAnalysisSummary(
        drive=drive,
        total_bytes=total,
        free_bytes=free,
        used_bytes=used,
        used_percent=used_pct,
        free_percent=free_pct,
        file_system=fs_name,
        system_volume=bool(getattr(volume, "system_volume", False)),
        space_status=str(getattr(volume, "space_status", "unknown") or "unknown"),
        health_title=str(getattr(diagnostics.assessment, "title", "진단 완료") or "진단 완료"),
        health_grade=str(getattr(diagnostics.assessment, "grade", "unknown") or "unknown"),
        coverage_level=str(getattr(coverage, "level", "미확인") if coverage is not None else "미확인"),
        chkdsk_status=chkdsk_status,
        chkdsk_summary=chkdsk_summary,
        fragmentation_percent=frag_pct,
        fragmentation_status=frag_status,
        fragmentation_summary=frag_summary,
        trim_summary=trim_summary,
        media_type=media_type,
        device_name=device_name,
        reclaimable_bytes=int(getattr(space_report, "reclaimable_bytes", 0) or 0),
        top_consumers=tuple(getattr(space_report, "top_consumers", ()) or ())[:3],
        allow_optimize=allow_optimize,
        allow_temp_cache=not high_risk,
        cleanup_note=cleanup_note,
        analyzed=True,
    )
