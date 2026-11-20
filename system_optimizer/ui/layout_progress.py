from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Iterable

from system_optimizer.config import COLORS
from system_optimizer.ui.layout_constants import PROGRESS_CARD_HEIGHT
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.ui.tooltips import Tooltip
from system_optimizer.ui.current_ui_contract import PROGRESS_DETAIL_LINES


_PROGRESS_PALETTES = {
    "search": {
        "accent": "#1769B0",
        "soft": "#EDF5FE",
        "group": "#F7FAFE",
        "detail": "#EEF5FC",
        "icon": "⌕",
    },
    "delete": {
        "accent": "#16845B",
        "soft": "#EDF9F3",
        "group": "#F6FBF8",
        "detail": "#EDF8F2",
        "icon": "✓",
    },
}


def progress_style_map(kind: str) -> dict[str, str]:
    scope = StyleScope(f"Progress{kind.title()}")
    return {
        state: scope.name(state.title(), "Horizontal.TProgressbar")
        for state in ("idle", "run", "done", "warn")
    }


def _apply_progress_styles(window, kind: str) -> None:
    palette = _PROGRESS_PALETTES[kind]
    styles = progress_style_map(kind)
    style = ttk.Style(window)
    style.configure(
        styles["idle"],
        troughcolor=COLORS["panel"],
        background=COLORS["idle"],
        bordercolor=COLORS["idle"],
        thickness=14,
    )
    style.configure(
        styles["run"],
        troughcolor=COLORS["panel"],
        background=palette["accent"],
        bordercolor=palette["accent"],
        thickness=14,
    )
    style.configure(
        styles["done"],
        troughcolor=COLORS["panel"],
        background=COLORS["success"],
        bordercolor=COLORS["success"],
        thickness=14,
    )
    style.configure(
        styles["warn"],
        troughcolor=COLORS["panel"],
        background=COLORS["warning"],
        bordercolor=COLORS["warning"],
        thickness=14,
    )


def _value_label(
    parent: tk.Widget,
    textvariable,
    *,
    fg: str,
    bg: str,
    height: int = 1,
    font=("Malgun Gothic", 9, "bold"),
) -> tk.Label:
    label = tk.Label(
        parent,
        textvariable=textvariable,
        bg=bg,
        fg=fg,
        font=font,
        anchor="center",
        justify="center",
        width=0,
        height=height,
        padx=2,
        pady=0,
    )
    Tooltip(label, text_getter=textvariable.get)
    return label


def _metric_cell(parent: tk.Widget, column: int, label: str, variable, *, accent: str, bg: str) -> None:
    cell = tk.Frame(parent, bg=bg)
    cell.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 4, 0))
    if column:
        tk.Frame(cell, width=1, bg=COLORS["border"]).pack(side="left", fill="y", padx=(0, 7))
    content = tk.Frame(cell, bg=bg)
    content.pack(fill="both", expand=True)
    tk.Label(
        content,
        text=label,
        bg=bg,
        fg=COLORS["muted"],
        font=("Malgun Gothic", 8),
    ).pack(anchor="center")
    _value_label(content, variable, fg=accent, bg=bg, height=1).pack(anchor="center", pady=(2, 0), fill="x")


def build_progress_card(
    parent: tk.Widget,
    *,
    title: str,
    kind: str,
    phase_var,
    percent_var,
    detail_var,
    metrics: Iterable[tuple[str, object]],
    app=None,
) -> tk.Frame:
    palette = _PROGRESS_PALETTES[kind]
    style_target = app or parent.winfo_toplevel()
    register_style_owner(
        style_target,
        f"progress-card:{kind}",
        lambda: _apply_progress_styles(style_target, kind),
    )
    progress_styles = progress_style_map(kind)
    group_bg = palette["group"]
    frame = tk.Frame(
        parent,
        bg=COLORS["border"],
        height=PROGRESS_CARD_HEIGHT,
        highlightthickness=0,
        bd=0,
    )
    frame.grid_propagate(False)
    frame.pack_propagate(False)
    surface = tk.Frame(frame, bg=group_bg, bd=0, highlightthickness=0)
    surface.pack(fill="both", expand=True, padx=1, pady=1)

    # Natural-height header: fixed pixel heights clipped Korean title/percent
    # glyphs on Windows at 125/150% scaling.
    header = tk.Frame(surface, bg=palette["soft"])
    header.pack(fill="x")
    tk.Frame(header, width=4, bg=palette["accent"]).pack(side="left", fill="y")
    title_label = tk.Label(
        header,
        text=f"{palette['icon']}  {title}",
        bg=palette["soft"],
        fg=palette["accent"],
        font=("Malgun Gothic", 10, "bold"),
        anchor="w",
        pady=0,
    )
    title_label.pack(side="left", padx=(10, 8), pady=5)
    percent_label = tk.Label(
        header,
        textvariable=percent_var,
        bg=palette["soft"],
        fg=palette["accent"],
        font=("Malgun Gothic", 11, "bold"),
        anchor="e",
        pady=0,
    )
    percent_label.pack(side="right", padx=10, pady=4)
    tk.Frame(surface, bg=COLORS["border"], height=1).pack(fill="x")

    footer = tk.Frame(surface, bg=group_bg, height=7, bd=0, highlightthickness=0)
    footer.pack(side="bottom", fill="x")
    footer.pack_propagate(False)
    tk.Frame(footer, bg=COLORS["border"], height=1, bd=0, highlightthickness=0).pack(side="bottom", fill="x")

    content = tk.Frame(surface, bg=group_bg)
    content.pack(fill="both", expand=True, padx=8, pady=(6, 0))
    frame.sunrise_surface = surface  # type: ignore[attr-defined]
    frame.sunrise_header = header  # type: ignore[attr-defined]
    frame.sunrise_title_label = title_label  # type: ignore[attr-defined]
    frame.sunrise_percent_label = percent_label  # type: ignore[attr-defined]
    frame.sunrise_content = content  # type: ignore[attr-defined]
    frame.sunrise_footer = footer  # type: ignore[attr-defined]
    frame.sunrise_group_bg = group_bg  # type: ignore[attr-defined]

    phase_label = tk.Label(
        content,
        textvariable=phase_var,
        bg=group_bg,
        fg=palette["accent"],
        font=("Malgun Gothic", 9, "bold"),
        anchor="w",
        justify="left",
        wraplength=360,
    )
    phase_label.pack(fill="x", pady=(0, 1))
    Tooltip(phase_label, text_getter=phase_var.get)

    progress = ttk.Progressbar(
        content,
        mode="determinate",
        maximum=100.0,
        style=progress_styles["idle"],
    )
    progress.pack(fill="x", pady=(5, 6), ipady=2)
    progress.sunrise_style_by_state = progress_styles  # type: ignore[attr-defined]
    progress.sunrise_progress_kind = kind  # type: ignore[attr-defined]
    frame.progressbar = progress  # type: ignore[attr-defined]

    metric_frame = tk.Frame(content, bg=group_bg)
    metric_frame.pack(fill="x", pady=(0, 3))
    metric_items = list(metrics)
    for column in range(len(metric_items)):
        metric_frame.grid_columnconfigure(column, weight=1, uniform="progress_metric")
    for column, (label, variable) in enumerate(metric_items):
        _metric_cell(metric_frame, column, label, variable, accent=palette["accent"], bg=group_bg)

    detail_bg = palette["detail"]
    detail_shell = tk.Frame(
        content,
        bg=detail_bg,
        height=44,
        highlightthickness=1,
        highlightbackground=COLORS["border"],
        bd=0,
    )
    detail_shell.pack(fill="x", pady=(6, 0))
    detail_shell.pack_propagate(False)
    detail_inner = tk.Frame(detail_shell, bg=detail_bg, bd=0, highlightthickness=0)
    detail_inner.pack(fill="both", expand=True, padx=1, pady=1)
    detail = tk.Label(
        detail_inner,
        textvariable=detail_var,
        bg=detail_bg,
        fg=COLORS["muted"],
        font=("Malgun Gothic", 8),
        anchor="nw",
        justify="left",
        height=PROGRESS_DETAIL_LINES,
        padx=7,
        pady=5,
        relief="flat",
        borderwidth=0,
    )
    detail.pack(fill="both", expand=True)
    frame.detail_full_var = tk.StringVar(value=detail_var.get())  # type: ignore[attr-defined]
    Tooltip(detail, text_getter=frame.detail_full_var.get, wraplength=700)  # type: ignore[attr-defined]
    frame.detail_label = detail  # type: ignore[attr-defined]
    frame.detail_shell = detail_shell  # type: ignore[attr-defined]
    frame.detail_inner = detail_inner  # type: ignore[attr-defined]
    return frame
