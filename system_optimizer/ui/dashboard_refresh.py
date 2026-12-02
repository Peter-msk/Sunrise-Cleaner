from __future__ import annotations

import json
import os
import shutil
import tkinter as tk
from datetime import datetime
from pathlib import Path

from system_optimizer.core.activity_history import format_recent_activity
from system_optimizer.core.cleanup_history import history_path
from system_optimizer.ui.home_page import refresh_home_page, refresh_home_drive
from system_optimizer.ui.option_state import enabled_option_count
from system_optimizer.utils.filesystem import format_size

ROW_SELECTED = "#EEF7FF"


def _drive_row_status(app, drive: str, selected: bool) -> str:
    if selected:
        return "분석 선택"
    panel = getattr(app, "drive_analysis_panel", None)
    if panel is not None:
        try:
            summary = panel.summary_for_drive(drive)
            if bool(getattr(summary, "analyzed", False)):
                return "진단 완료"
        except Exception:
            pass
    return "대기"


def _safe_disk_usage(drive: str) -> tuple[int, int, int]:
    try:
        root = f"{drive}\\" if os.name == "nt" else "/"
        usage = shutil.disk_usage(root)
        return int(usage.total), int(usage.used), int(usage.free)
    except Exception:
        return 0, 0, 0


def _recent_cleanup_label() -> str:
    try:
        path = Path(history_path())
        if not path.exists():
            return "기록 없음"
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        runs = payload.get("runs", []) if isinstance(payload, dict) else []
        if not runs:
            return "기록 없음"
        stamp = str(runs[-1].get("created_utc", ""))
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return "기록 없음"


def _record_groups(records) -> dict[str, tuple[int, int]]:
    groups = {key: [0, 0] for key in ("temp", "update", "browser", "log", "recycle")}
    for item in records or ():
        hay = f"{getattr(item, 'category', '')} {getattr(item, 'path', '')} {getattr(item, 'source', '')}".lower()
        key = "temp"
        if "update" in hay or "softwaredistribution" in hay or "업데이트" in hay: key = "update"
        elif "browser" in hay or "chrome" in hay or "edge" in hay or "cache" in hay: key = "browser"
        elif "log" in hay or "로그" in hay: key = "log"
        elif "recycle" in hay or "$recycle.bin" in hay or "휴지통" in hay: key = "recycle"
        groups[key][0] += max(0, int(getattr(item, "size", 0) or 0))
        groups[key][1] += 1
    return {key: (value[0], value[1]) for key, value in groups.items()}


def refresh_dashboard(app, *, refresh_disk_usage: bool = True) -> None:
    """Refresh dashboard widgets while controlling when fixed-drive I/O runs.

    Explicit refreshes and completed work request current disk usage. Navigation,
    selection, and option changes can pass ``False`` to reuse the last snapshot.
    """
    cached_snapshot = getattr(app, "_dashboard_disk_usage_snapshot", None)
    if refresh_disk_usage or not isinstance(cached_snapshot, dict):
        usage_snapshot = {
            drive: _safe_disk_usage(drive)
            for drive in app.disk_health_drive_vars
        }
        app._dashboard_disk_usage_snapshot = usage_snapshot
    else:
        usage_snapshot = cached_snapshot
    refresh_dashboard_selection(app, full=True)
    app.dashboard_system_status_var.set("양호" if not getattr(app, "last_run_had_disk_health", False) else "진단 완료")
    app.dashboard_recent_var.set(_recent_cleanup_label())
    app.dashboard_recent_detail_var.set("최근 정리 기록")

    records = list(getattr(app, "last_records", []) or [])
    total_size = sum(
        max(0, int(getattr(item, "size", 0) or 0))
        for item in records
        if getattr(item, "status", "") in {"deleted", "quarantined"}
    )
    app.dashboard_reclaim_var.set(format_size(total_size) if records else "분석 전")
    app.dashboard_reclaim_detail_var.set(f"총 {len(records):,}개 처리 기록" if records else "검색·검토 후 계산")
    for drive, widgets in getattr(app, "dashboard_drive_rows", {}).items():
        total, used, free = usage_snapshot.get(drive, (0, 0, 0))
        pct = (used / total * 100.0) if total else 0.0
        widgets["total"].set(format_size(total) if total else "-")
        widgets["used"].set(format_size(used) if used else "-")
        widgets["free"].set(format_size(free) if free else "-")
        widgets["pct"].set(f"{pct:.0f}%" if total else "-")
        widgets["bar"]["value"] = pct

    groups = _record_groups(records)
    for key, (size_var, count_var) in getattr(app, "dashboard_finding_rows", {}).items():
        size, count = groups.get(key, (0, 0))
        size_var.set(format_size(size) if count else "분석 후 계산")
        count_var.set(f"{count:,}개" if count else "-")

    refresh_status_pages(app)
    refresh_home_page(app, drive_usage=usage_snapshot)
    if hasattr(app, "refresh_dashboard_detail"):
        focus_drive = str(getattr(app, "dashboard_focus_drive_var").get() or "").upper().rstrip("\\")
        app.refresh_dashboard_detail(drive_usage=usage_snapshot.get(focus_drive))


def refresh_dashboard_selection(app, *, full: bool = False) -> None:
    """Refresh selection-owned state only; never rescan history or records.

    A focus change still refreshes the focused drive's actual metadata. Full
    refreshes own history, records, disk snapshots, and workflow result data.
    """
    selected = tuple(drive for drive, var in app.disk_health_drive_vars.items() if bool(var.get()))
    focus = str(app.dashboard_focus_drive_var.get() or "")
    count = enabled_option_count(app)
    previous = getattr(app, "_dashboard_selection_snapshot", None)
    snapshot = (selected, focus, count)
    if not full and previous == snapshot:
        return
    app.dashboard_drive_count_var.set(f"{len(selected)} 개")
    app.dashboard_drive_detail_var.set(" ".join(selected) if selected else "드라이브 미선택")
    app.dashboard_system_detail_var.set("추가 정리 권장" if count else "선택 작업 없음")
    app.dashboard_selected_count_var.set(f"전체 선택 · 작업 {count}개")
    app.dashboard_selected_summary_var.set(f"진단 드라이브 {len(selected)}개")
    if hasattr(app, "dashboard_history_options_var"):
        app.dashboard_history_options_var.set(f"{count:,}개")
    drive_changed = full or previous is None or previous[:2] != snapshot[:2]
    focus_changed = previous is None or previous[1] != focus
    if drive_changed:
        if hasattr(app, "dashboard_findings_title_var"):
            drive_label = focus.rstrip("\\")
            app.dashboard_findings_title_var.set(f"주요 발견 항목 · {drive_label} 드라이브" if drive_label else "주요 발견 항목")
        for drive, widgets in getattr(app, "dashboard_drive_rows", {}).items():
            is_selected = bool(app.disk_health_drive_vars[drive].get())
            widgets["status"].set(_drive_row_status(app, drive, is_selected))
            focused = drive == app.dashboard_focus_drive_var.get()
            row_bg = ROW_SELECTED if is_selected else "white"
            widgets["frame"].configure(bg=row_bg, highlightthickness=1 if focused else 0, highlightbackground="#4DA3F4")
            for child in widgets.get("surface_widgets", ()):
                try:
                    child.configure(bg=row_bg)
                    if child is widgets.get("check"):
                        child.configure(activebackground=row_bg, selectcolor=row_bg)
                except (tk.TclError, TypeError):
                    pass
            widgets["status_widget"].configure(bg="#EAF8EF")
        if not full:
            refresh_status_pages(app, page="health")
            if focus_changed:
                usage = getattr(app, "_dashboard_disk_usage_snapshot", {})
                refresh_home_drive(app, drive_usage=usage)
                if hasattr(app, "refresh_dashboard_detail"):
                    app.refresh_dashboard_detail(drive_usage=usage.get(focus.upper().rstrip("\\")))
    app._dashboard_selection_snapshot = snapshot


def refresh_status_pages(app, *, page: str | None = None) -> None:
    """Populate only materialized status views; first entry uses current state."""
    if page in (None, "health") and hasattr(app, "dashboard_health_text_var"):
        selected = [drive for drive, var in app.disk_health_drive_vars.items() if bool(var.get())]
        health_lines: list[str] = []
        diag = getattr(app, "last_storage_diagnostics", None)
        if diag is not None:
            assessment = getattr(diag, "assessment", None)
            title = str(getattr(assessment, "title", "진단 완료") or "진단 완료")
            grade = str(getattr(assessment, "grade", "unknown") or "unknown")
            health_lines.append(f"저장장치: {title} · 등급 {grade} · {', '.join(selected) if selected else '-'}")
        system_diag = getattr(app, "last_system_diagnostics", None)
        if system_diag is not None:
            health_lines.append(f"Windows 시스템: 검사 {len(system_diag.checks)}개 · 문제 카드 {len(system_diag.cards)}개")
        security_diag = getattr(app, "last_security_scan", None)
        if security_diag is not None:
            health_lines.append(f"보안 노출: 검토 {len(security_diag.findings)}개 · 공급자 {len(security_diag.providers)}개")
        if health_lines:
            health_lines.append("상세 검색·필터·내보내기는 [진단 결과 센터]에서 확인하세요.")
            app.dashboard_health_text_var.set("\n".join(health_lines))
    if page in (None, "history") and hasattr(app, "dashboard_history_text_var"):
        records = getattr(app, "last_records", []) or []
        app.dashboard_history_text_var.set(format_recent_activity(limit=8))
        if hasattr(app, "dashboard_history_status_var"):
            app.dashboard_history_status_var.set(str(app.workflow_status_var.get() or "대기"))
            app.dashboard_history_records_var.set(f"{len(records):,}개")
            app.dashboard_history_options_var.set(f"{enabled_option_count(app):,}개")
