from __future__ import annotations

import tkinter as tk
import tkinter.scrolledtext as scrolledtext
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.section_panel import build_section_frame
from system_optimizer.ui.current_ui_contract import RESULTS_DIVIDER_WIDTH, RESULTS_PANEL_TOP_GAP


def _build_text_panel(parent: tk.Widget, title: str, *, font: tuple[str, int], background: str):
    frame, body = build_section_frame(parent, title=title, padding=(6, 6), body_bg=COLORS["surface"])
    text = scrolledtext.ScrolledText(
        body,
        height=10,
        font=font,
        wrap="word",
        bg=background,
        fg=COLORS["text"],
        relief="flat",
        borderwidth=0,
    )
    text.pack(fill="both", expand=True)
    return frame, text


def build_results_panel(app, parent: tk.Widget) -> None:
    app.issue_banner = tk.Label(
        parent,
        textvariable=app.issue_summary_var,
        bg=COLORS["panel"],
        fg=COLORS["header"],
        font=("Malgun Gothic", 9, "bold"),
        anchor="w",
        justify="left",
        padx=9,
        pady=5,
        highlightthickness=1,
        highlightbackground=COLORS["border"],
    )

    results_grid = tk.Frame(parent, bg=COLORS["bg"], bd=0, highlightthickness=0)
    results_grid.pack(fill="both", expand=True, pady=(RESULTS_PANEL_TOP_GAP, 0))
    results_grid.grid_columnconfigure(0, weight=1, uniform="results_half")
    results_grid.grid_columnconfigure(1, minsize=RESULTS_DIVIDER_WIDTH)
    results_grid.grid_columnconfigure(2, weight=1, uniform="results_half")
    results_grid.grid_rowconfigure(0, weight=1)
    divider = tk.Frame(results_grid, width=RESULTS_DIVIDER_WIDTH, bg=COLORS["bg"], bd=0, highlightthickness=0)
    divider.grid(row=0, column=1, sticky="ns")
    app.results_pane = results_grid

    def update_issue_banner(*_args) -> None:  # type: ignore[no-untyped-def]
        text = str(app.issue_summary_var.get()).strip()
        if text:
            if not app.issue_banner.winfo_ismapped():
                app.issue_banner.pack(fill="x", pady=(0, 6), before=results_grid)
        else:
            if app.issue_banner.winfo_ismapped():
                app.issue_banner.pack_forget()

    app.issue_summary_var.trace_add("write", update_issue_banner)
    update_issue_banner()

    summary_frame, summary_body = build_section_frame(
        results_grid,
        title="요약 리포트",
        padding=(6, 6),
        body_bg=COLORS["surface"],
    )
    app.summary_section = summary_frame
    app.summary_body = summary_body
    summary_content = tk.Frame(summary_body, bg=COLORS["surface"], bd=0, highlightthickness=0)
    summary_content.pack(fill="both", expand=True)
    app.summary_content = summary_content
    app.txt_summary = scrolledtext.ScrolledText(
        summary_content,
        height=10,
        font=("Consolas", 10),
        wrap="word",
        bg=COLORS["surface"],
        fg=COLORS["text"],
        relief="flat",
        borderwidth=0,
    )
    app.txt_summary.pack(fill="both", expand=True)
    app.summary = app.txt_summary
    app.txt_summary.insert("1.0", app.summary_text_cache)
    app.txt_summary.configure(state="disabled")

    log_frame, app.txt_log = _build_text_panel(
        results_grid,
        "실시간 실행 로그",
        font=("Consolas", 9),
        background="#FFFFFF",
    )
    app.log_section = log_frame
    app.txt_log.configure(state="disabled")

    summary_frame.grid(row=0, column=0, sticky="nsew")
    log_frame.grid(row=0, column=2, sticky="nsew")
