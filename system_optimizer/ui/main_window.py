from __future__ import annotations

import os
import tkinter as tk
from typing import List

from system_optimizer.config import APP_NAME, APP_VERSION_DISPLAY, COLORS
from system_optimizer.models import CleanupCandidate
from system_optimizer.ui.accessibility import configure_accessibility
from system_optimizer.ui.help_actions import show_usage_guide as show_usage_guide_action
from system_optimizer.ui.file_analysis_results import show_file_analysis_results as show_file_analysis_results_action
from system_optimizer.ui.diagnostic_results import show_diagnostic_results as show_diagnostic_results_action
from system_optimizer.ui.layout import build_main_layout
from system_optimizer.ui.current_ui_contract import (
    DEFAULT_WINDOW_HEIGHT, DEFAULT_WINDOW_WIDTH,
    FIXED_WINDOW_HEIGHT, FIXED_WINDOW_WIDTH, WINDOW_RESIZABLE,
    WINDOW_WORKAREA_MARGIN_X, WINDOW_WORKAREA_MARGIN_Y,
)
from system_optimizer.ui.drive_recommendations import show_drive_recommendations as show_drive_recommendations_action
from system_optimizer.ui.drive_cleanup_actions import run_selected_drive_cleanup as run_selected_drive_cleanup_action
from system_optimizer.ui.progress import emit_delete_progress, emit_search_progress, refresh_elapsed_labels
from system_optimizer.ui.queue_router import poll_queue
from system_optimizer.ui.report_actions import save_report as save_report_action, show_deleted_records as show_deleted_records_action
from system_optimizer.ui.security_actions import run_defender_quick_scan as run_defender_quick_scan_action
from system_optimizer.ui.selection_controller import ask_select as ask_select_action, handle_select_request as handle_select_request_action
from system_optimizer.ui.state import initialize_app_state
from system_optimizer.ui.support_actions import create_support_bundle_action
from system_optimizer.ui.quarantine_actions import show_quarantine_center as show_quarantine_center_action
from system_optimizer.ui.settings_actions import show_settings as show_settings_action
from system_optimizer.ui.text_views import append_log, set_summary
from system_optimizer.ui.theme import DEFAULT_COLORS, apply_app_styles, set_progress_style
from system_optimizer.ui.update_controller import check_for_updates as check_for_updates_action, show_notice as show_notice_action, show_security_policy as show_security_policy_action, start_notice_monitor
from system_optimizer.ui.workflow_actions import close_app, on_workflow_done, start_workflow as start_workflow_action, stop_workflow as stop_workflow_action
from system_optimizer.utils.resources import try_apply_window_icon


class ModernApp(tk.Tk):
    def __init__(self, *, start_background_services: bool = True) -> None:
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION_DISPLAY}")
        self._apply_screen_aware_window_envelope()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        initialize_app_state(self)
        # Always construct the widget tree from the single active Sunrise palette.
        COLORS.update(DEFAULT_COLORS)
        self.configure(bg=COLORS["bg"])
        apply_app_styles(self)
        build_main_layout(self)
        # R13: production height is bounded. Many drives scroll inside the drive
        # table instead of making the whole application grow vertically.
        self._apply_useful_resize_limit()
        configure_accessibility(self)
        try_apply_window_icon(self)
        self._apply_hidden_test_window_mode()
        self.after(100, self._poll_queue)
        self.after(1000, self._tick_elapsed)
        self.logger.log(f"{APP_NAME}가 준비되었습니다.", "SUCCESS")
        if start_background_services:
            start_notice_monitor(self)


    def _screen_work_area(self) -> tuple[int, int, int, int]:
        """Return usable monitor bounds as (x, y, width, height).

        Windows uses SPI_GETWORKAREA so the taskbar is excluded. Other
        platforms/tests fall back to Tk screen bounds. The result is used only
        to select a fixed frame that fits the monitor work area.
        """
        try:
            import os
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes

                rect = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
        except Exception:
            pass
        try:
            return 0, 0, int(self.winfo_screenwidth()), int(self.winfo_screenheight())
        except tk.TclError:
            return 0, 0, DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT

    def _apply_screen_aware_window_envelope(self) -> None:
        x0, y0, work_w, work_h = self._screen_work_area()
        usable_w = max(1, work_w - WINDOW_WORKAREA_MARGIN_X)
        usable_h = max(1, work_h - WINDOW_WORKAREA_MARGIN_Y)
        fit = min(1.0, usable_w / FIXED_WINDOW_WIDTH, usable_h / FIXED_WINDOW_HEIGHT)
        launch_w = max(1, int(FIXED_WINDOW_WIDTH * fit))
        launch_h = max(1, int(FIXED_WINDOW_HEIGHT * fit))
        min_w = launch_w
        min_h = launch_h

        # Center inside the usable work area without assuming a specific
        # monitor diagonal or DPI.
        x = x0 + max(0, (work_w - launch_w) // 2)
        y = y0 + max(0, (work_h - launch_h) // 2)
        self.geometry(f"{launch_w}x{launch_h}+{x}+{y}")
        self.minsize(min_w, min_h)
        self.maxsize(min_w, min_h)
        self.resizable(WINDOW_RESIZABLE, WINDOW_RESIZABLE)
        self._screen_envelope = {
            "work_area": (x0, y0, work_w, work_h),
            "preferred": (FIXED_WINDOW_WIDTH, FIXED_WINDOW_HEIGHT),
            "launch": (launch_w, launch_h),
            "minimum": (min_w, min_h),
            "maximum": (min_w, min_h),
            "scaled_for_work_area": fit < 1.0,
        }

    def _expand_for_drive_inventory(self) -> None:
        """Compatibility no-op.

        R13 retires drive-count-owned top-level growth. The drive table owns
        overflow with an internal scrollbar, so the application frame remains
        stable and predictable.
        """
        self._drive_inventory_preferred_height = int(self.winfo_height() or DEFAULT_WINDOW_HEIGHT)

    def _apply_useful_resize_limit(self) -> None:
        """Keep the main window at its selected R27 fixed geometry."""
        try:
            launch = getattr(self, "_screen_envelope", {}).get(
                "launch", (FIXED_WINDOW_WIDTH, FIXED_WINDOW_HEIGHT)
            )
            width, height = max(1, int(launch[0])), max(1, int(launch[1]))
            self.minsize(width, height)
            self.maxsize(width, height)
            self.resizable(WINDOW_RESIZABLE, WINDOW_RESIZABLE)
            self._fixed_interactive_size = (width, height)
            self._useful_maximum = (width, height)
        except (tk.TclError, TypeError, ValueError):
            return

    def _apply_hidden_test_window_mode(self) -> None:
        """Hide build-time UI validation windows from the visible desktop.

        Build/acceptance gates still need a real realized Tk surface so they
        can measure geometry, pump events and open dialogs. Withdrawing the
        root breaks several of those checks, so instead we keep the window
        realized while moving it off-screen and setting alpha to zero when the
        build pipeline explicitly requests hidden test windows.
        """
        if os.environ.get("SUNRISE_HIDE_TEST_WINDOWS") != "1":
            return
        try:
            self.update_idletasks()
        except tk.TclError:
            return
        try:
            x0, y0, work_w, work_h = self._screen_work_area()
            height = max(int(self.winfo_height() or 0), int(self.winfo_reqheight() or 0), DEFAULT_WINDOW_HEIGHT)
            hidden_x = int(x0) + int(work_w) + 160
            hidden_y = int(y0) + max(0, min(80, int(work_h) - height))
            # Test-only hiding must not own the window size. Re-emitting the
            # fixed R27 size here can leave a delayed Windows Configure
            # event in the queue; a later DPI probe may then be snapped back to
            # the launch geometry and report a false fixed-window failure. Move the
            # realized window off-screen while preserving its current geometry.
            self.geometry(f"+{hidden_x}+{hidden_y}")
        except Exception:
            pass
        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass


    def _tick_elapsed(self) -> None:
        try:
            refresh_elapsed_labels(self)
            if self.winfo_exists():
                self.after(1000, self._tick_elapsed)
        except tk.TclError:
            return

    def _set_progress_style(self, widget, state: str) -> None:
        set_progress_style(widget, state)

    def _poll_queue(self) -> None:
        poll_queue(self)

    def _append_log(self, text: str) -> None:
        append_log(self, text)

    def _set_summary(self, text: str) -> None:
        set_summary(self, text)

    def _emit_search_progress(self, pct: float, phase: str, path: str = "-", drive: str = "-", scan: str = "-", state: str = "run") -> None:
        emit_search_progress(self, pct, phase, path, drive, scan, state)

    def _emit_delete_progress(self, pct: float, phase: str, path: str = "-", count: str = "-", state: str = "run") -> None:
        emit_delete_progress(self, pct, phase, path, count, state)

    def _ask_select(self, candidates: List[CleanupCandidate]) -> List[CleanupCandidate]:
        return ask_select_action(self, candidates)

    def _handle_select_request(self, payload: object) -> None:
        handle_select_request_action(self, payload)

    def _show_deleted(self, text: str) -> None:
        self.ui_queue.put(("show_deleted", text))

    def _done(self, interrupted: bool) -> None:
        self.ui_queue.put(("done", interrupted))

    def start_workflow(self, *, options_override=None) -> None:
        start_workflow_action(self, options_override=options_override)

    def stop_workflow(self) -> None:
        stop_workflow_action(self)

    def show_security_policy(self) -> None:
        show_security_policy_action(self)

    def run_defender_quick_scan(self) -> None:
        run_defender_quick_scan_action(self)

    def show_usage_guide(self) -> None:
        show_usage_guide_action(self)

    def check_for_updates(self) -> None:
        check_for_updates_action(self)

    def show_notice(self) -> None:
        show_notice_action(self)

    def show_deleted_records(self) -> None:
        show_deleted_records_action(self)

    def show_file_analysis_results(self) -> None:
        show_file_analysis_results_action(self)

    def show_diagnostic_results(self) -> None:
        show_diagnostic_results_action(self)

    def save_report(self) -> None:
        save_report_action(self)

    def create_support_bundle(self) -> None:
        create_support_bundle_action(self)

    def show_drive_recommendations(self) -> None:
        show_drive_recommendations_action(self)


    def run_selected_drive_cleanup(self) -> None:
        run_selected_drive_cleanup_action(self)

    def show_quarantine_center(self) -> None:
        show_quarantine_center_action(self)

    def show_settings(self) -> None:
        show_settings_action(self)

    def _on_workflow_done(self, interrupted: bool) -> None:
        on_workflow_done(self, interrupted)

    def on_close(self) -> None:
        close_app(self)
