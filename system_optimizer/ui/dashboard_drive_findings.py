from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_icons import get_icon
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import make_surface


def build_findings_panel(app, bottom: tk.Widget) -> None:
    findings_outer, findings = make_surface(bottom)
    app.dashboard_findings_outer = findings_outer
    findings_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    title = tk.Frame(findings, bg="white")
    title.pack(fill="x", padx=10, pady=(4, 2))
    app.dashboard_findings_title_var = tk.StringVar(value="주요 발견 항목")
    tk.Label(title, textvariable=app.dashboard_findings_title_var, bg="white", fg=COLORS["header"], font=("Malgun Gothic", 11, "bold")).pack(side="left")
    tk.Button(
        title,
        text="상세 보기",
        command=app.show_deleted_records,
        bg="white",
        fg="#0878D1",
        activebackground="#F2F8FE",
        activeforeground="#065DA7",
        relief="flat",
        bd=0,
        font=("Malgun Gothic", 9, "bold"),
        cursor="hand2",
        padx=6,
        pady=3,
    ).pack(side="right")
    list_frame = tk.Frame(findings, bg="white")
    list_frame.pack(fill="both", expand=True, padx=11, pady=(1, 3))
    list_frame.grid_columnconfigure(0, weight=1)
    app.dashboard_findings_list_frame = list_frame
    app.dashboard_finding_rows = {}
    app.dashboard_finding_frames = []
    finding_defs = [
        ("temp", "임시 파일", app.opt_auto, "finding_temp"),
        ("browser", "브라우저 캐시", app.opt_selectable, "finding_browser"),
        ("log", "로그 파일", app.opt_programs, "finding_log"),
        ("recycle", "휴지통 파일", app.opt_auto, "finding_recycle"),
    ]
    for i, (key, label, variable, icon_name) in enumerate(finding_defs):
        row_height = STYLE.findings_row_height
        row_slot_height = row_height + 2
        list_frame.grid_rowconfigure(i * 2, weight=1, uniform="finding_rows", minsize=row_slot_height)
        r = tk.Frame(list_frame, bg="white", height=row_height)
        r.grid(row=i * 2, column=0, sticky="ew", pady=1)
        r.pack_propagate(False)
        app.dashboard_finding_frames.append(r)
        cb = ttk.Checkbutton(r, variable=variable)
        cb.pack(side="left", padx=(1, 6), pady=4)
        if key == "recycle":
            cb.state(["disabled"])
        icon = get_icon(app, icon_name, 16)
        tk.Label(r, image=icon if icon is not None else "", bg="white", bd=0).pack(side="left", padx=(1, 7), pady=4)
        tk.Label(r, text=label, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w").pack(side="left", fill="x", expand=True, padx=(0, 8), pady=4)
        size_var = tk.StringVar(value="분석 후 계산")
        count_var = tk.StringVar(value="-")
        tk.Label(r, textvariable=size_var, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), width=12, anchor="e").pack(side="right", pady=4)
        tk.Label(r, textvariable=count_var, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9), width=6, anchor="e").pack(side="right", padx=(8, 0), pady=4)
        app.dashboard_finding_rows[key] = (size_var, count_var)
        if i < len(finding_defs) - 1:
            tk.Frame(list_frame, bg="#EEF3F7", height=1).grid(row=i * 2 + 1, column=0, sticky="ew", padx=2)
    footer = tk.Frame(findings, bg="#F7FAFD")
    footer.pack(fill="x")
    app.dashboard_findings_footer = footer
    app.dashboard_selected_count_var = tk.StringVar(value="선택 작업 계산 중")
    app.dashboard_selected_summary_var = tk.StringVar(value="진단 드라이브 계산 중")
    tk.Label(footer, textvariable=app.dashboard_selected_count_var, bg="#F7FAFD", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w").pack(side="left", padx=(8, 4), pady=2)
    tk.Label(footer, textvariable=app.dashboard_selected_summary_var, bg="#F7FAFD", fg=COLORS["header"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="e").pack(side="right", padx=(4, 8), pady=2)

