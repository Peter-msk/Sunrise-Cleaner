from __future__ import annotations

import tkinter as tk

from system_optimizer.ui.dashboard_drive_actions import build_drive_actions_panel
from system_optimizer.ui.dashboard_drive_findings import build_findings_panel
from system_optimizer.ui.dashboard_drive_table import (
    DRIVE_CHECK_GUTTER_WIDTH, DRIVE_TABLE_COLUMN_WEIGHTS, DRIVE_USAGE_BAR_WIDTH,
    _drive_row, build_drive_table,
)
from system_optimizer.ui.dashboard_style import STYLE


def build_drive_page(app, stack: tk.Widget) -> tk.Frame:
    page = tk.Frame(stack, bg="white")
    page.grid(row=0, column=0, sticky="nsew")
    page.grid_rowconfigure(0, weight=0)
    page.grid_rowconfigure(1, weight=1, minsize=STYLE.findings_panel_min_height)
    page.grid_columnconfigure(0, weight=1)
    app.dashboard_pages["drives"] = page
    app.dashboard_drive_page = page

    build_drive_table(app, page)

    bottom = tk.Frame(page, bg="white")
    bottom.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
    bottom.grid_columnconfigure(0, weight=11, uniform="lower")
    bottom.grid_columnconfigure(1, weight=8, uniform="lower")
    bottom.grid_rowconfigure(0, weight=1, minsize=STYLE.findings_panel_min_height)
    app.dashboard_drive_bottom = bottom

    build_findings_panel(app, bottom)
    build_drive_actions_panel(app, bottom)
    return page
