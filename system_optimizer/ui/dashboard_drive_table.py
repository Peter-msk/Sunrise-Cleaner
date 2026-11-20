from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_icons import get_icon
from system_optimizer.ui.dashboard_style import STYLE

# The drive header and every data row share this local column contract. The
# integer ratios are calibrated to the six center guides in the user's marked
# screenshot; Tk's grid weights must be integers, so these use 1/100 units.
DRIVE_TABLE_COLUMN_WEIGHTS = (400, 192, 208, 184, 313, 203)
DRIVE_CHECK_GUTTER_WIDTH = 30
DRIVE_USAGE_BAR_WIDTH = 104


def _drive_row(app, parent: tk.Widget, drive: str, row_index: int) -> tk.Frame:
    selected = app.disk_health_drive_vars[drive]
    row = tk.Frame(parent, bg="white", height=STYLE.drive_row_height, bd=0, highlightthickness=0)
    # Symmetric top/bottom breathing room keeps the focus border visually centered.
    row.grid(row=row_index, column=0, sticky="ew", padx=4, pady=2)
    row.grid_propagate(False)
    for col, weight in enumerate(DRIVE_TABLE_COLUMN_WEIGHTS):
        row.grid_columnconfigure(col, weight=weight, uniform="drive_table_columns")

    is_system = drive.upper() == os.environ.get("SystemDrive", "C:").upper()

    def focus() -> None:
        app.dashboard_focus_drive_var.set(drive)

    def toggle_selection(_event=None) -> str:
        selected.set(not bool(selected.get()))
        focus()
        return "break"

    def bind_row_click(widget: tk.Widget) -> None:
        widget.bind("<Button-1>", toggle_selection, add="+")
        try:
            widget.configure(cursor="hand2")
        except tk.TclError:
            pass

    row.grid_rowconfigure(0, weight=1)
    drive_cell = tk.Frame(row, bg="white", bd=0, highlightthickness=0)
    drive_cell.grid(row=0, column=0, sticky="nsew")
    drive_cell.grid_rowconfigure(0, weight=1)
    # Reserve the same checkbox gutter used by the header. The drive name and
    # its heading then share a true center line instead of centering the
    # checkbox+name pair as one block and shifting the text to the right.
    drive_cell.grid_columnconfigure(0, minsize=DRIVE_CHECK_GUTTER_WIDTH, weight=0)
    drive_cell.grid_columnconfigure(1, weight=1)
    drive_cell.grid_columnconfigure(2, minsize=DRIVE_CHECK_GUTTER_WIDTH, weight=0)
    drive_group = tk.Frame(drive_cell, bg="white", bd=0, highlightthickness=0)
    drive_group.grid(row=0, column=1, sticky="nsew")
    check = tk.Checkbutton(
        drive_cell,
        variable=selected,
        command=focus,
        bg="white",
        activebackground="white",
        selectcolor="white",
        bd=0,
        highlightthickness=0,
        padx=0,
        pady=0,
        cursor="hand2",
    )
    check.grid(row=0, column=0, sticky="e", padx=(0, 5))
    label = tk.Label(
        drive_group,
        text=f"{drive}  {'시스템' if is_system else '데이터'}",
        bg="white",
        fg=COLORS["text"],
        font=("Malgun Gothic", STYLE.body_font_size, "bold"),
        anchor="center",
        padx=0,
        pady=0,
        cursor="hand2",
    )
    label.pack(fill="both", expand=True)
    bind_row_click(drive_cell)
    bind_row_click(drive_group)
    bind_row_click(label)

    # The first dashboard refresh owns one shared disk-usage snapshot for all
    # rows and the selected-drive cards. Avoid a second OS query while the
    # table widget tree is being constructed.
    total_var = tk.StringVar(value="-")
    used_var = tk.StringVar(value="-")
    free_var = tk.StringVar(value="-")
    pct = 0.0
    pct_var = tk.StringVar(value="-")

    surface_widgets: list[tk.Widget] = [drive_cell, drive_group, label, check]
    table_cells: list[tk.Widget] = [drive_cell]
    click_widgets: list[tk.Widget] = [row, drive_cell, drive_group, label]
    for col, var in ((1, total_var), (2, used_var), (3, free_var)):
        cell = tk.Label(row, textvariable=var, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), anchor="center", cursor="hand2")
        cell.grid(row=0, column=col, sticky="nsew")
        bind_row_click(cell)
        surface_widgets.append(cell)
        click_widgets.append(cell)
        table_cells.append(cell)

    usage_cell = tk.Frame(row, bg="white", bd=0, highlightthickness=0, cursor="hand2")
    usage_cell.grid(row=0, column=4, sticky="nsew", padx=6)
    usage_cell.grid_rowconfigure(0, weight=1)
    usage_cell.grid_columnconfigure(0, weight=1)
    usage_cell.grid_columnconfigure(2, weight=1)
    bind_row_click(usage_cell)
    usage_group = tk.Frame(usage_cell, bg="white", bd=0, highlightthickness=0)
    usage_group.grid(row=0, column=1, sticky="")
    usage_group.grid_columnconfigure(0, weight=1)
    bar = ttk.Progressbar(usage_group, maximum=100.0, value=pct, length=DRIVE_USAGE_BAR_WIDTH, cursor="hand2")
    bar.grid(row=0, column=0, sticky="ew", padx=(0, 5), pady=5)
    bind_row_click(bar)
    pct_label = tk.Label(usage_group, textvariable=pct_var, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), anchor="center", cursor="hand2")
    pct_label.grid(row=0, column=1, sticky="", pady=1)
    bind_row_click(pct_label)
    bind_row_click(usage_group)
    surface_widgets.extend((usage_cell, usage_group, pct_label))
    click_widgets.extend((usage_cell, bar, pct_label))
    table_cells.append(usage_cell)

    status_var = tk.StringVar(value="분석 선택" if selected.get() else "대기")
    status = tk.Label(row, textvariable=status_var, bg="#EAF8EF", fg=COLORS["success"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="center", padx=6, pady=2, cursor="hand2")
    status.grid(row=0, column=5, sticky="ew", padx=6, pady=3)
    bind_row_click(status)
    click_widgets.append(status)
    table_cells.append(status)

    # The row itself is also clickable in any uncovered gap.
    bind_row_click(row)

    app.dashboard_drive_rows[drive] = {
        "frame": row, "drive_cell": drive_cell, "drive_group": drive_group, "drive_label": label, "check": check,
        "total": total_var, "used": used_var, "free": free_var, "pct": pct_var,
        "bar": bar, "usage_group": usage_group, "status": status_var, "status_widget": status,
        "cells": tuple(table_cells), "surface_widgets": tuple(surface_widgets), "click_widgets": tuple(click_widgets),
    }
    return row



def build_drive_table(app, page: tk.Widget) -> None:
    drive_box = tk.Frame(page, bg="white")
    drive_box.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))
    drive_box.grid_columnconfigure(0, weight=1)

    drive_count = max(1, len(app.disk_health_drive_vars))
    # Keep the lower findings/actions panels fully visible in the fixed-size
    # dashboard. Extra drives remain available through the local scrollbar.
    visible_rows = min(drive_count, 3)
    table = tk.Frame(drive_box, bg="white")
    table.grid(row=0, column=0, sticky="ew")
    table.grid_columnconfigure(0, weight=1)

    # The header and row canvas share the same table column. Reserve exactly
    # the scrollbar's width beside both so their six column edges stay aligned
    # when the drive inventory needs an internal scrollbar.
    rows_canvas = tk.Canvas(table, bg="white", bd=0, highlightthickness=0, height=visible_rows * (STYLE.drive_row_height + 5))
    rows_scroll = ttk.Scrollbar(table, orient="vertical", command=rows_canvas.yview)
    gutter_width = max(1, int(rows_scroll.winfo_reqwidth() or 14))
    table.grid_columnconfigure(1, minsize=gutter_width, weight=0)

    header = tk.Frame(table, bg="white", height=38)
    header.grid(row=0, column=0, sticky="ew")
    header.grid_propagate(False)
    header_cells = tk.Frame(header, bg="#F7FAFD")
    header_cells.pack(fill="both", expand=True, padx=4)
    header_cells.grid_rowconfigure(0, weight=1)
    for col, weight in enumerate(DRIVE_TABLE_COLUMN_WEIGHTS):
        header_cells.grid_columnconfigure(col, weight=weight, uniform="drive_table_columns")
    header_widgets: list[tk.Widget] = []
    for col, text_value in enumerate(("드라이브", "전체 용량", "사용 중", "여유 공간", "사용률", "상태")):
        if col == 0:
            header_cell = tk.Frame(header_cells, bg="#F7FAFD", bd=0, highlightthickness=0)
            header_cell.grid(row=0, column=col, sticky="nsew")
            header_cell.grid_columnconfigure(0, minsize=DRIVE_CHECK_GUTTER_WIDTH, weight=0)
            header_cell.grid_columnconfigure(1, weight=1)
            header_cell.grid_columnconfigure(2, minsize=DRIVE_CHECK_GUTTER_WIDTH, weight=0)
            drive_heading = tk.Label(
                header_cell,
                text=text_value,
                bg="#F7FAFD",
                fg=COLORS["text"],
                font=("Malgun Gothic", STYLE.body_font_size, "bold"),
                anchor="center",
            )
            # The title remains centered on the data label; the checkbox sits
            # in the leading gutter without changing the heading's alignment.
            drive_heading.grid(row=0, column=1, sticky="nsew")
            app.dashboard_drive_header_label = drive_heading
            header_widgets.append(header_cell)
        else:
            heading = tk.Label(
                header_cells,
                text=text_value,
                bg="#F7FAFD",
                fg=COLORS["text"],
                font=("Malgun Gothic", STYLE.body_font_size, "bold"),
                anchor="center",
            )
            heading.grid(row=0, column=col, sticky="nsew")
            header_widgets.append(heading)
    app.dashboard_drive_header_widgets = tuple(header_widgets)
    app.dashboard_drive_header_cells = header_cells
    header_gutter = tk.Frame(table, bg="white", width=gutter_width, height=38)
    header_gutter.grid(row=0, column=1, sticky="nsew")
    header_gutter.grid_propagate(False)

    rows_canvas.grid(row=1, column=0, sticky="ew")
    if drive_count > visible_rows:
        rows_scroll.grid(row=1, column=1, sticky="ns")
    rows_canvas.configure(yscrollcommand=rows_scroll.set)
    rows_host = tk.Frame(rows_canvas, bg="white")
    rows_window = rows_canvas.create_window((0, 0), window=rows_host, anchor="nw")
    rows_host.grid_columnconfigure(0, weight=1)
    rows_host.bind("<Configure>", lambda _e: rows_canvas.configure(scrollregion=rows_canvas.bbox("all")), add="+")
    rows_canvas.bind("<Configure>", lambda e: rows_canvas.itemconfigure(rows_window, width=max(1, int(e.width))), add="+")
    app.dashboard_drive_rows_canvas = rows_canvas
    app.dashboard_drive_rows_scroll = rows_scroll
    app.dashboard_drive_rows_host = rows_host
    app.dashboard_drive_visible_rows = visible_rows
    app.dashboard_drive_table = table
    app.dashboard_drive_table_header = header
    app.dashboard_drive_table_header_cells = header_cells

    app.dashboard_drive_rows = {}
    for index, drive in enumerate(app.disk_health_drive_vars):
        grid_row = index * 2
        _drive_row(app, rows_host, drive, grid_row)
        if index < len(app.disk_health_drive_vars) - 1:
            tk.Frame(rows_host, bg="#E6EDF4", height=1).grid(row=grid_row + 1, column=0, sticky="ew", padx=4)

    def scroll_drive_rows(event, direction: int | None = None):
        if direction is None:
            delta = int(getattr(event, "delta", 0) or 0)
            if not delta:
                return "break"
            direction = -1 if delta > 0 else 1
            direction *= max(1, abs(delta) // 120)
        rows_canvas.yview_scroll(direction, "units")
        return "break"

    def bind_drive_row_wheel(widget: tk.Widget) -> None:
        widget.bind("<MouseWheel>", scroll_drive_rows, add="+")
        widget.bind("<Button-4>", lambda event: scroll_drive_rows(event, -1), add="+")
        widget.bind("<Button-5>", lambda event: scroll_drive_rows(event, 1), add="+")
        for child in widget.winfo_children():
            bind_drive_row_wheel(child)

    # Tk does not bubble pointer wheel events from row labels/buttons to the
    # Canvas. Bind only inside this viewport so other panes keep their own
    # scrolling behavior and the app does not acquire a global wheel hook.
    bind_drive_row_wheel(rows_canvas)
