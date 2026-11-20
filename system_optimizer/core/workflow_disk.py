"""Disk-analysis orchestration kept separate from the main workflow state machine."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any, List, Sequence

from system_optimizer.core.directory_analysis import DriveDirectorySummary, scan_directory_detailed
from system_optimizer.utils.filesystem import format_size


_DRIVE_LETTER = re.compile(r"^[A-Z]:$")


def _normalize_drives(drives: Sequence[str] | None) -> tuple[str, ...]:
    requested = tuple(drives or ())
    if not requested:
        requested = (os.environ.get("SystemDrive", "C:"),)
    normalized: list[str] = []
    for raw in requested:
        drive = str(raw).strip().upper().rstrip("\\")
        if not _DRIVE_LETTER.fullmatch(drive):
            raise ValueError("드라이브 분석 대상은 고정 드라이브 문자 형식이어야 합니다.")
        if drive not in normalized:
            normalized.append(drive)
    return tuple(normalized)


def _drive_root(drive: str) -> str:
    if os.name != "nt":
        raise OSError("실제 드라이브 유형 분석은 Windows에서만 실행할 수 있습니다.")
    return f"{drive}\\"


def run_disk_analysis(
    manager: Any,
    summary_lines: List[str],
    start: float,
    width: float,
    *,
    drives: Sequence[str] | None = None,
) -> None:
    """Scan selected fixed drives and retain extension-group sizes per drive.

    The operation runs inside the existing workflow worker. It is opt-in, emits
    the same cancelable progress events as the old system-drive scan, and stores
    only aggregate sizes and counts for the UI treemap.
    """
    targets = _normalize_drives(drives)
    manager.last_directory_analysis = {}
    span = float(width) / max(1, len(targets))

    for index, drive in enumerate(targets):
        if manager.cancel_token.is_set():
            break
        root = _drive_root(drive)
        usage = shutil.disk_usage(root)
        drive_start = float(start) + span * index
        last_ratio = 0.0

        def disk_progress(
            path: str,
            scanned_bytes: int,
            file_count: int,
            dir_count: int,
            completed_roots: int,
            total_roots: int,
        ) -> None:
            nonlocal last_ratio
            bytes_ratio = min(float(scanned_bytes) / float(max(1, usage.used)), 1.0) if usage.used > 0 else 0.0
            roots_ratio = min(float(completed_roots) / float(total_roots), 1.0) if total_roots > 0 else 0.0
            ratio = min((bytes_ratio * 0.80) + (roots_ratio * 0.20), 0.98)
            last_ratio = max(last_ratio, ratio)
            pct = drive_start + (last_ratio * span)
            drive_text = f"드라이브: 총 {format_size(usage.total)} / 사용 {format_size(usage.used)} / 여유 {format_size(usage.free)}"
            scan_text = f"실측 파일 유형 분석: {format_size(scanned_bytes)} / 파일 {file_count:,}개 / 폴더 {dir_count:,}개 / 최상위 {completed_roots}/{total_roots}"
            manager.search_progress_cb(pct, f"{drive} 파일 유형 분석 중", path, drive_text, scan_text, "run")

        total_size, total_files, total_dirs, grouped_stats, top_items = scan_directory_detailed(
            root,
            manager.cancel_token,
            disk_progress,
        )
        if manager.cancel_token.is_set():
            break

        manager.last_directory_analysis[drive] = DriveDirectorySummary(
            drive=drive,
            scanned_bytes=int(total_size),
            file_count=int(total_files),
            directory_count=int(total_dirs),
            bytes_by_type=tuple(
                sorted(
                    ((str(name), max(0, int(size))) for name, size in grouped_stats.items()),
                    key=lambda item: (-item[1], item[0].casefold()),
                )
            ),
            top_items=tuple((str(path), max(0, int(size))) for path, size in top_items),
        )
        summary_lines.extend(
            (
                f"📊 [디스크 정보 ({drive})]",
                f"  - 총 용량: {format_size(usage.total)}",
                f"  - 사용량 : {format_size(usage.used)}",
                f"  - 남은량 : {format_size(usage.free)}",
                f"  - 스캔 객체: 파일 {total_files:,}개 / 폴더 {total_dirs:,}개 / 스캔 바이트 {format_size(total_size)}",
            )
        )
        if grouped_stats:
            summary_lines.append("  - 파일 유형별 크기 상위 9개:")
            for name, size in sorted(grouped_stats.items(), key=lambda item: (-item[1], item[0].casefold()))[:9]:
                summary_lines.append(f"      * {name}: {format_size(size)}")
        if top_items:
            summary_lines.append("  - 상위 폴더/파일 10개:")
            for path, size in top_items:
                summary_lines.append(f"      * {path} : {format_size(size)}")
        summary_lines.append("")
        manager.search_progress_cb(drive_start + span, f"{drive} 파일 유형 분석 완료", "-", "-", "-", "run")
