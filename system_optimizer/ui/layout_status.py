from __future__ import annotations

import tkinter as tk

from system_optimizer.config import COLORS


def build_status_bar(app, parent: tk.Widget) -> None:
    bar = tk.Frame(parent, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["border"])
    bar.pack(side="bottom", fill="x", pady=(5, 0))
    app.status_bar = bar
    tk.Label(
        bar,
        textvariable=app.workflow_status_var,
        bg=COLORS["panel"],
        fg=COLORS["header"],
        font=("Malgun Gothic", 10, "bold"),
        anchor="w",
    ).pack(side="left", padx=7, pady=3)
    tk.Label(
        bar,
        textvariable=app.runtime_update_status_var,
        bg=COLORS["panel"],
        fg=COLORS["subheader"],
        font=("Malgun Gothic", 9),
        anchor="center",
    ).pack(side="left", fill="x", expand=True, padx=7, pady=3)
    tk.Label(
        bar,
        textvariable=app.accessibility_status_var,
        bg=COLORS["panel"],
        fg=COLORS["muted"],
        font=("Malgun Gothic", 9),
        anchor="e",
    ).pack(side="right", padx=7, pady=3)
