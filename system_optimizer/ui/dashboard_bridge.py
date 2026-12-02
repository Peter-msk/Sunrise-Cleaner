from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from tkinter import messagebox

from system_optimizer.config import COLORS
from system_optimizer.core.workflow_contracts import WorkflowOptions
from system_optimizer.ui.dashboard_detail import refresh_dashboard_detail
from system_optimizer.ui.dashboard_refresh import refresh_dashboard_selection
from system_optimizer.ui.dashboard_workspace import refresh_dashboard, show_dashboard_tab
from system_optimizer.ui.drive_analysis_panel import build_drive_analysis_panel


def install_dashboard_commands(app) -> None:
    app.show_dashboard_tab = lambda key="home": show_dashboard_tab(app, key)

    def refresh_commands(*, refresh_disk_usage: bool = True) -> None:
        refresh_dashboard(app, refresh_disk_usage=refresh_disk_usage)

    app.refresh_dashboard = refresh_commands
    app.refresh_dashboard_detail = lambda **kwargs: refresh_dashboard_detail(app, **kwargs)

    def start_all_drive_analysis() -> None:
        app.show_dashboard_tab("drives")
        app.opt_disk.set(True)
        app.opt_disk_health.set(True)
        for variable in app.disk_health_drive_vars.values():
            variable.set(True)
        app.refresh_dashboard(refresh_disk_usage=False)
        app.start_workflow()

    app.start_all_drive_analysis = start_all_drive_analysis

    def start_selected_drive_analysis() -> None:
        drive = str(app.dashboard_focus_drive_var.get() or "").strip().upper().rstrip("\\")
        if drive not in app.disk_health_drive_vars:
            messagebox.showwarning("드라이브 선택", "분석할 드라이브를 목록에서 선택하세요.", parent=app)
            return
        app.show_dashboard_tab("drives")
        options = WorkflowOptions(
            disk=True,
            disk_analysis_drives=(drive,),
            disk_health=True,
            disk_health_drives=(drive,),
        )
        app.start_workflow(options_override=options)

    app.start_selected_drive_analysis = start_selected_drive_analysis

    def run_dashboard_search() -> None:
        text = str(app.dashboard_search_var.get() or "").strip().lower()
        if not text or text.startswith("드라이브,"):
            return
        if any(token in text for token in ("홈", "시작", "home")):
            app.show_dashboard_tab("home")
        elif any(token in text for token in ("드라이브", "disk", "용량")):
            app.show_dashboard_tab("drives")
        elif any(token in text for token in ("정리", "캐시", "임시", "cleanup")):
            app.show_dashboard_tab("cleanup")
        elif any(token in text for token in ("건강", "상태", "health")):
            app.show_dashboard_tab("health")
        elif any(token in text for token in ("기록", "이력", "history", "로그")):
            app.show_dashboard_tab("history")
        elif any(token in text for token in ("설정", "예약", "setting")):
            app.show_settings()
        else:
            app.show_dashboard_tab("home")

    app.run_dashboard_search = run_dashboard_search


def build_compatibility_owner(app, parent: tk.Widget) -> None:
    """Preserve v3.6 engine/UI object contracts without rendering legacy cards."""
    hidden = tk.Frame(parent, bg=COLORS["bg"])
    app.compatibility_ui = hidden
    app.progress_grid = hidden
    app.workspace_panel = app.dashboard_workspace
    app.options_panel = app.dashboard_workspace
    app.task_group_frames = ()
    app.selection_summary_bar = None
    app.search_progress = ttk.Progressbar(hidden, maximum=100.0)
    app.delete_progress = ttk.Progressbar(hidden, maximum=100.0)

    search_card = tk.Frame(hidden)
    search_card.detail_full_var = tk.StringVar(value=app.search_path_var.get())  # type: ignore[attr-defined]
    search_card.detail_label = tk.Label(search_card, textvariable=app.search_path_var, height=2)  # type: ignore[attr-defined]
    delete_card = tk.Frame(hidden)
    delete_card.detail_full_var = tk.StringVar(value=app.delete_path_var.get())  # type: ignore[attr-defined]
    delete_card.detail_label = tk.Label(delete_card, textvariable=app.delete_path_var, height=2)  # type: ignore[attr-defined]
    app.search_progress_card = search_card
    app.delete_progress_card = delete_card
    build_drive_analysis_panel(app, hidden)


def bind_dashboard_refresh(app) -> None:
    """Bind option changes to one coalesced dashboard refresh per idle turn.

    Several profile/drive toggles can change together. Scheduling a full refresh
    for each trace rebuilt unrelated history and result widgets. Selection-only
    refresh owns one pending idle callback; full refresh remains explicit.
    """
    app._dashboard_refresh_after = None

    def run_pending_refresh() -> None:
        app._dashboard_refresh_after = None
        try:
            if app.winfo_exists():
                refresh_dashboard_selection(app)
        except tk.TclError:
            return

    def request_dashboard_refresh(*_args) -> None:
        if getattr(app, "_dashboard_refresh_after", None) is not None:
            return
        try:
            app._dashboard_refresh_after = app.after_idle(run_pending_refresh)
        except tk.TclError:
            app._dashboard_refresh_after = None

    def refresh_history_status(*_args) -> None:
        status = getattr(app, "dashboard_history_status_var", None)
        if status is not None:
            status.set(str(app.workflow_status_var.get() or "대기"))

    app.workflow_status_var.trace_add("write", refresh_history_status)
    app.request_dashboard_refresh = request_dashboard_refresh
    for variable in app.disk_health_drive_vars.values():
        variable.trace_add("write", request_dashboard_refresh)
    focus_drive_var = getattr(app, "dashboard_focus_drive_var", None)
    if focus_drive_var is not None:
        focus_drive_var.trace_add("write", request_dashboard_refresh)
    option_vars = (
        app.opt_auto, app.opt_space_recovery, app.opt_selectable, app.opt_programs,
        app.opt_disk, app.opt_disk_health, app.opt_disk_fragmentation,
        app.opt_security_scan, app.opt_performance_test, app.opt_system_diagnostics,
        app.opt_file_analysis, app.opt_print_queue, app.opt_update_residue,
    )
    for variable in option_vars:
        variable.trace_add("write", request_dashboard_refresh)
