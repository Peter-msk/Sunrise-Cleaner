from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import make_surface


def build_health_page(app, stack: tk.Widget) -> tk.Frame:
    page = tk.Frame(stack, bg="white")
    page.grid(row=0, column=0, sticky="nsew")
    app.dashboard_pages["health"] = page
    tk.Label(page, text="시스템 건강도", bg="white", fg=COLORS["header"], font=("Malgun Gothic", 12, "bold")).pack(anchor="w", padx=16, pady=(14, 6))
    app.dashboard_health_text_var = tk.StringVar(value="드라이브 건강 진단을 실행하면 저장장치 상태와 진단 범위를 이 화면에서 요약합니다.")
    app.dashboard_health_text_label = tk.Label(page, textvariable=app.dashboard_health_text_var, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), justify="left", anchor="nw", wraplength=720)
    app.dashboard_health_text_label.pack(fill="both", expand=True, padx=16, pady=(4, 10))
    row = tk.Frame(page, bg="white")
    row.pack(fill="x", padx=16, pady=(0, 14))
    ttk.Button(row, text="전체 드라이브 분석", command=app.start_all_drive_analysis).pack(side="left")
    ttk.Button(row, text="드라이브 작업 센터", command=app.show_drive_recommendations).pack(side="left", padx=(6, 0))
    ttk.Button(row, text="진단 결과 센터", command=app.show_diagnostic_results).pack(side="left", padx=(6, 0))
    return page



def build_history_page(app, stack: tk.Widget) -> tk.Frame:
    page = tk.Frame(stack, bg="white")
    page.grid(row=0, column=0, sticky="nsew")
    page.grid_columnconfigure(0, weight=1)
    page.grid_rowconfigure(2, weight=1)
    app.dashboard_pages["history"] = page
    tk.Label(page, text="최근 작업 내역", bg="white", fg=COLORS["header"], font=("Malgun Gothic", 12, "bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 7))

    summary = tk.Frame(page, bg="white")
    summary.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 9))
    for column in range(3):
        summary.grid_columnconfigure(column, weight=1, uniform="history_summary")
    app.dashboard_history_status_var = tk.StringVar(value="대기")
    app.dashboard_history_records_var = tk.StringVar(value="0개")
    app.dashboard_history_options_var = tk.StringVar(value="0개")
    history_stats = (
        ("현재 상태", app.dashboard_history_status_var, "앱 실행 상태"),
        ("세션 기록", app.dashboard_history_records_var, "현재 세션의 처리 결과"),
        ("선택 작업", app.dashboard_history_options_var, "정리 설정에서 선택한 항목"),
    )
    for index, (title, value_var, detail) in enumerate(history_stats):
        outer, body = make_surface(summary)
        outer.grid(row=0, column=index, sticky="nsew", padx=(0, 6) if index < 2 else 0)
        tk.Label(body, text=title, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w").pack(fill="x", padx=10, pady=(8, 0))
        tk.Label(body, textvariable=value_var, bg="white", fg=COLORS["header"], font=("Malgun Gothic", 10, "bold"), anchor="w", justify="left", wraplength=270).pack(fill="x", padx=10, pady=(1, 0))
        tk.Label(body, text=detail, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w").pack(fill="x", padx=10, pady=(2, 8))

    activity_outer, activity = make_surface(page)
    activity_outer.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 9))
    tk.Label(activity, text="최근 작업 요약", bg="white", fg=COLORS["header"], font=("Malgun Gothic", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(9, 4))
    app.dashboard_history_text_var = tk.StringVar(value="최근 실행 기록을 준비 중입니다.")
    app.dashboard_history_text_label = tk.Label(activity, textvariable=app.dashboard_history_text_var, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size), justify="left", anchor="nw", wraplength=760)
    app.dashboard_history_text_label.pack(fill="both", expand=True, padx=12, pady=(0, 10))
    row = tk.Frame(page, bg="white")
    row.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 14))
    ttk.Button(row, text="삭제 결과", command=app.show_deleted_records).pack(side="left")
    ttk.Button(row, text="파일 분석 결과", command=app.show_file_analysis_results).pack(side="left", padx=(6, 0))
    ttk.Button(row, text="진단 결과", command=app.show_diagnostic_results).pack(side="left", padx=(6, 0))
    ttk.Button(row, text="리포트 저장", command=app.save_report).pack(side="left", padx=(6, 0))
    return page

