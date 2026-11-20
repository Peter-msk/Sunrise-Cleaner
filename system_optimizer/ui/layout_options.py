from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.layout_constants import PROGRESS_CARD_HEIGHT, TOP_FIXED_HEIGHT
from system_optimizer.ui.current_ui_contract import (
    PROGRESS_BOTTOM_RESERVE,
    PROGRESS_CARD_COLUMN_GAP,
    PROGRESS_GRID_ROW_WEIGHT,
    PROGRESS_ROW_TOP_GAP,
    SELECTION_SUMMARY_TOP_GAP,
    TASK_CARD_COLUMN_GAP,
)
from system_optimizer.ui.layout_progress import build_progress_card
from system_optimizer.ui.section_panel import build_section_frame
from system_optimizer.ui.layout_task_cards import (
    build_health_card,
    build_safety_card,
    configure_task_card_styles,
)
from system_optimizer.ui.option_state import bind_option_summary
from system_optimizer.ui.profile_controller import bind_profile_controls


def _build_selection_summary(app, parent: tk.Widget) -> tk.Label:
    summary = tk.Label(
        parent,
        textvariable=app.selection_summary_var,
        bg="#EDF4FB",
        fg=COLORS["header"],
        font=("Malgun Gothic", 8, "bold"),
        anchor="w",
        justify="left",
        padx=8,
        pady=4,
        highlightthickness=1,
        highlightbackground=COLORS["border"],
    )
    return summary


def build_options_panel(app, parent: tk.Widget) -> None:
    configure_task_card_styles(app)
    workspace = ttk.Frame(parent)
    workspace.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
    workspace.configure(height=TOP_FIXED_HEIGHT)
    workspace.grid_propagate(False)
    workspace.grid_columnconfigure(0, weight=1)
    workspace.grid_rowconfigure(1, weight=1)
    app.workspace_panel = workspace

    options_outer, options = build_section_frame(workspace, title="작업 선택", padding=(7, 6))
    options_outer.grid(row=0, column=0, sticky="new")
    options.grid_columnconfigure(0, weight=1)
    app.options_section = options_outer
    app.options_panel = options

    card_grid = tk.Frame(options, bg=COLORS["surface"], bd=0, highlightthickness=0)
    card_grid.grid(row=0, column=0, sticky="ew")
    for column in range(2):
        card_grid.grid_columnconfigure(column, weight=1, uniform="task_group")

    safety = build_safety_card(app, card_grid)
    safety.grid(row=0, column=0, sticky="nsew", padx=(0, TASK_CARD_COLUMN_GAP))
    health = build_health_card(app, card_grid)
    health.grid(row=0, column=1, sticky="nsew", padx=TASK_CARD_COLUMN_GAP)
    app.task_group_frames = (safety, health)

    summary_bar = _build_selection_summary(app, options)
    summary_bar.grid(row=1, column=0, sticky="ew", pady=(SELECTION_SUMMARY_TOP_GAP, 0))
    app.selection_summary_bar = summary_bar
    bind_option_summary(app)
    bind_profile_controls(app)

    progress_grid = ttk.Frame(workspace)
    progress_grid.grid(row=1, column=0, sticky="nsew", pady=(PROGRESS_ROW_TOP_GAP, PROGRESS_BOTTOM_RESERVE))
    progress_grid.grid_columnconfigure(0, weight=1, uniform="progress")
    progress_grid.grid_columnconfigure(1, weight=1, uniform="progress")
    progress_grid.grid_rowconfigure(0, weight=PROGRESS_GRID_ROW_WEIGHT, minsize=PROGRESS_CARD_HEIGHT)
    progress_grid.grid_propagate(False)
    app.progress_grid = progress_grid

    search_frame = build_progress_card(
        progress_grid,
        title="1. 검색·검토 현황",
        kind="search",
        phase_var=app.search_phase_var,
        percent_var=app.search_percent_var,
        detail_var=app.search_path_var,
        metrics=(
            ("현재 작업", app.search_metric_task_var),
            ("발견 항목", app.search_metric_items_var),
            ("실측·예상 크기", app.search_metric_size_var),
            ("경과 시간", app.search_metric_elapsed_var),
        ),
        app=app,
    )
    search_frame.grid(row=0, column=0, sticky="nsew", padx=(0, PROGRESS_CARD_COLUMN_GAP))
    app.search_progress = search_frame.progressbar  # type: ignore[attr-defined]
    app.search_progress_card = search_frame

    delete_frame = build_progress_card(
        progress_grid,
        title="2. 사용자 승인·삭제 현황",
        kind="delete",
        phase_var=app.delete_phase_var,
        percent_var=app.delete_percent_var,
        detail_var=app.delete_path_var,
        metrics=(
            ("대기 항목", app.delete_metric_pending_var),
            ("예상 크기", app.delete_metric_size_var),
            ("처리 현황", app.delete_metric_processed_var),
            ("경과 시간", app.delete_metric_elapsed_var),
        ),
        app=app,
    )
    delete_frame.grid(row=0, column=1, sticky="nsew", padx=(PROGRESS_CARD_COLUMN_GAP, 0))
    app.delete_progress = delete_frame.progressbar  # type: ignore[attr-defined]
    app.delete_progress_card = delete_frame
