from __future__ import annotations

"""Stable R27 layout controller for the fixed-size Sunrise dashboard.

The main window is fixed at the approved 110% frame. A single normal-density
layout is applied at startup and after the user toggles the navigation rail.
No resize event schedules a page rebuild, wrap recalculation, or data refresh.
"""

from tkinter import TclError

from system_optimizer.ui.dashboard_detail import set_detail_mode
from system_optimizer.ui.dashboard_header import set_header_mode
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_workspace import apply_workspace_responsive_widths, set_workspace_mode
from system_optimizer.ui.navigation_rail import set_navigation_mode

FIXED_LAYOUT_MODE = "normal"


def _mode(app) -> str:
    return FIXED_LAYOUT_MODE


def _layout_signature(app) -> str:
    return f"R27:{_mode(app)}"


def _state_matches(app, mode: str) -> bool:
    laptop = mode == "laptop"
    expected_nav = STYLE.nav_width_laptop if laptop else STYLE.nav_width_compact if mode == "compact" else STYLE.nav_width
    expected_header = STYLE.header_height_laptop if laptop else STYLE.header_height
    expected_summary = STYLE.summary_height_laptop if laptop else STYLE.summary_height
    expected_detail = STYLE.detail_width_laptop if laptop else STYLE.detail_width_compact if mode == "compact" else STYLE.detail_width
    try:
        if int(app.nav_rail.cget("width")) != expected_nav:
            return False
        if int(app.dashboard_header.cget("height")) != expected_header:
            return False
        if int(app.dashboard_summary_row.cget("height")) != expected_summary:
            return False
        if int(app.dashboard_detail_shell.cget("width")) != expected_detail:
            return False
    except (TclError, AttributeError, ValueError):
        return False
    return True


def bind_responsive_layout(app) -> None:
    if getattr(app, "_dashboard_responsive_bound", False):
        return
    app._dashboard_responsive_bound = True
    app._dashboard_responsive_after = None
    app._dashboard_resize_generation = 0
    app._dashboard_last_configure_at = 0.0
    app._dashboard_mode = FIXED_LAYOUT_MODE
    app._dashboard_layout_signature = None
    app._dashboard_responsive_apply_count = 0
    app._apply_dashboard_responsive_layout = lambda *, force=False: apply_responsive_layout(app, force=force)
    # Apply exactly once after Tk has measured the fixed widget tree.
    try:
        app._dashboard_responsive_after = app.after_idle(lambda: apply_responsive_layout(app, force=True))
    except TclError:
        app._dashboard_responsive_after = None


def apply_responsive_layout(app, *, force: bool = False) -> None:
    if getattr(app, "_dashboard_responsive_applying", False):
        return
    app._dashboard_responsive_applying = True
    try:
        signature = _layout_signature(app)
        mode = FIXED_LAYOUT_MODE
        if not force and signature == getattr(app, "_dashboard_layout_signature", None) and _state_matches(app, mode):
            apply_workspace_responsive_widths(app)
            return
        app._dashboard_layout_signature = signature
        app._dashboard_mode = mode
        app._dashboard_responsive_apply_count = int(getattr(app, "_dashboard_responsive_apply_count", 0) or 0) + 1
        set_navigation_mode(app, mode)
        set_header_mode(app, mode)
        set_workspace_mode(app, mode)
        set_detail_mode(app, mode)
        apply_workspace_responsive_widths(app)
    except (TclError, AttributeError):
        return
    finally:
        app._dashboard_responsive_applying = False
