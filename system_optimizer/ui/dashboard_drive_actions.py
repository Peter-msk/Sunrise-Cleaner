from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_icons import icon_button_kwargs
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import make_surface


def build_drive_actions_panel(app, bottom: tk.Widget) -> None:
    actions_outer, actions = make_surface(bottom, bg="#FAFCFE")
    actions_outer.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
    app.dashboard_drive_actions_outer = actions_outer
    actions.configure(bg="#FAFCFE")
    actions.grid_columnconfigure(0, weight=1)
    actions.grid_rowconfigure(2, weight=1)

    action_head = tk.Frame(actions, bg="#FAFCFE")
    action_head.grid(row=0, column=0, sticky="ew", padx=10, pady=(5, 2))
    action_title = tk.Label(action_head, text="실행 작업", bg="#FAFCFE", fg=COLORS["header"], font=("Malgun Gothic", -15, "bold"), anchor="w")
    action_title.pack(anchor="w")
    app.dashboard_progress_title_var = tk.StringVar(value="드라이브 분석 진행률")
    app.dashboard_progress_phase_var = tk.StringVar(value="대기 · 분석을 실행하면 여기에 진행 상태가 표시됩니다.")
    app.dashboard_progress_percent_var = tk.StringVar(value="0%")
    progress_line = tk.Frame(action_head, bg="#FAFCFE")
    progress_line.pack(fill="x", pady=(2, 0))
    action_description = tk.Label(
        progress_line,
        textvariable=app.dashboard_progress_phase_var,
        bg="#FAFCFE",
        fg=COLORS["muted"],
        font=("Malgun Gothic", -13),
        anchor="w",
        justify="left",
        wraplength=255,
    )
    action_description.pack(side="left", fill="x", expand=True)
    progress_percent = tk.Label(progress_line, textvariable=app.dashboard_progress_percent_var, bg="#FAFCFE", fg=COLORS["header"], font=("Malgun Gothic", -12, "bold"), anchor="e")
    progress_percent.pack(side="right", padx=(4, 0))
    app.dashboard_progress_percent_label = progress_percent
    app.dashboard_workflow_progress = ttk.Progressbar(action_head, maximum=100.0, mode="determinate", style="DriveAction.Horizontal.TProgressbar")
    app.dashboard_workflow_progress.pack(fill="x", pady=(3, 0))
    ttk.Style(app).configure("DriveAction.Horizontal.TProgressbar", thickness=14, troughcolor="#E5EDF5", background=COLORS["primary"])
    app.dashboard_progress_panel = action_head
    app._dashboard_action_wrap_width = 0

    def update_action_description_wrap(_event=None) -> None:
        try:
            width = max(120, int(progress_line.winfo_width()) - 44)
            if abs(width - int(getattr(app, "_dashboard_action_wrap_width", 0) or 0)) >= 6:
                action_description.configure(wraplength=width)
                app._dashboard_action_wrap_width = width
        except (tk.TclError, ValueError):
            return

    action_head.bind("<Configure>", update_action_description_wrap, add="+")
    app.dashboard_drive_action_title = action_title
    app.dashboard_drive_action_description = action_description

    primary = tk.Frame(actions, bg="#FAFCFE")
    primary.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 4))
    primary.grid_columnconfigure(0, weight=1)
    app.btn_start = tk.Button(primary, text="선택 항목 정리 시작", command=app.start_workflow, bg="#0D70D5", fg="white", activebackground="#0A5DB4", activeforeground="white", relief="flat", bd=0, font=("Malgun Gothic", -15, "bold"), anchor="center", justify="center", cursor="hand2", pady=5, **icon_button_kwargs(app, "action_play", 18))
    app.btn_start.grid(row=0, column=0, sticky="ew", pady=(0, 3))
    secondary = tk.Frame(primary, bg="#FAFCFE")
    secondary.grid(row=1, column=0, sticky="ew")
    secondary.grid_columnconfigure(0, weight=1, uniform="drive_primary_secondary")
    secondary.grid_columnconfigure(1, weight=1, uniform="drive_primary_secondary")
    app.btn_stop = tk.Button(secondary, text="작업 중지", command=app.stop_workflow, bg="#E7EDF3", fg="#8090A0", activebackground="#DDE5ED", relief="flat", bd=0, font=("Malgun Gothic", -14, "bold"), anchor="center", justify="center", state="disabled", pady=3, **icon_button_kwargs(app, "action_stop", 14))
    app.btn_stop.grid(row=0, column=0, sticky="ew", padx=(0, 3))
    analyze = tk.Button(secondary, text="전체 드라이브 분석", command=app.start_all_drive_analysis, bg="#EAF4FF", fg=COLORS["header"], activebackground="#D8EBFB", activeforeground=COLORS["primary_dark"], relief="flat", bd=0, font=("Malgun Gothic", -14, "bold"), anchor="center", justify="center", pady=3, **icon_button_kwargs(app, "action_search", 17))
    analyze.grid(row=0, column=1, sticky="ew", padx=(3, 0))
    app.dashboard_primary_action_buttons = (app.btn_start, app.btn_stop, analyze)

    tools_shell = tk.Frame(actions, bg="#FAFCFE")
    tools_shell.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 5))
    app.dashboard_drive_actions_body = actions
    app.dashboard_drive_tools_shell = tools_shell
    tools_shell.grid_columnconfigure(0, weight=1)
    tools_shell.grid_rowconfigure(1, weight=1)
    tools_title = tk.Label(tools_shell, text="도구 바로가기", bg="#FAFCFE", fg=COLORS["header"], font=("Malgun Gothic", -14, "bold"), anchor="w")
    tools_title.grid(row=0, column=0, sticky="w", pady=(0, 3))
    app.dashboard_drive_tools_title = tools_title
    tools = tk.Frame(tools_shell, bg="#FAFCFE")
    tools.grid(row=1, column=0, sticky="new")
    app.dashboard_drive_tools_grid = tools
    tools.grid_columnconfigure(0, weight=1, uniform="drive_tools")
    tools.grid_columnconfigure(1, weight=1, uniform="drive_tools")
    for tool_row in range(3):
        tools.grid_rowconfigure(tool_row, weight=1, minsize=28)
    app.btn_drive_recommendations = None
    # R02: use the formerly empty lower action-card space for the two result
    # destinations users need immediately after a cleanup/diagnostic run.
    # These are navigation-only shortcuts; they do not start deletion or repair.
    tool_defs = [
        ("도움말", "action_help", app.show_usage_guide),
        ("설정 · 예약", "action_settings", app.show_settings),
        ("리포트 저장", "action_report", app.save_report),
        ("드라이브 상세", "action_detail", app.show_drive_recommendations),
        ("삭제 결과", "summary_trash", app.show_deleted_records),
        ("진단 결과", "status_info", app.show_diagnostic_results),
    ]
    tool_buttons = []
    for i, (label, icon_name, cmd) in enumerate(tool_defs):
        b = tk.Button(
            tools,
            text=label,
            command=cmd,
            bg="#EEF7FF",
            fg=COLORS["header"],
            activebackground="#DDEEFF",
            activeforeground=COLORS["primary_dark"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#C8DFF3",
            font=("Malgun Gothic", -14, "bold"),
            anchor="center",
            justify="center",
            pady=2,
            cursor="hand2",
            **icon_button_kwargs(app, icon_name, 15),
        )
        b.grid(
            row=i // 2,
            column=i % 2,
            sticky="nsew",
            padx=((0, 3) if i % 2 == 0 else (3, 0)),
            pady=((0, 2) if i < 2 else (2, 2) if i < 4 else (2, 0)),
        )
        tool_buttons.append(b)
        if label == "드라이브 상세":
            app.btn_drive_recommendations = b
    app.dashboard_tool_buttons = tuple(tool_buttons)
    app.dashboard_tool_button_map = {button.cget("text"): button for button in tool_buttons}
