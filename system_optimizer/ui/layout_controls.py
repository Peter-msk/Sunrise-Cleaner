from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.button_icons import button_icon_kwargs, load_button_icons
from system_optimizer.ui.current_ui_contract import (
    CONTROL_PANEL_LEFT_GAP,
    CONTROL_SECTION_ROW_GAP,
    CONTROL_TOOL_ROW_GAP,
)
from system_optimizer.ui.layout_constants import CONTROL_BUTTON_MIN_WIDTH, CONTROL_PANEL_WIDTH
from system_optimizer.ui.section_panel import build_section_frame
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.utils.paths import get_app_log_dir, open_folder


_CONTROL_SCOPE = StyleScope("MainControl")
_CONTROL_STYLES = {
    "section": _CONTROL_SCOPE.name("Section", "TLabel"),
    "primary": _CONTROL_SCOPE.name("Primary", "TButton"),
    "stop": _CONTROL_SCOPE.name("Stop", "TButton"),
    "tool": _CONTROL_SCOPE.name("Tool", "TButton"),
}


def _apply_control_styles(app) -> None:
    style = ttk.Style(app)
    style.configure(
        _CONTROL_STYLES["section"],
        background=COLORS["surface"],
        foreground=COLORS["header"],
        font=("Malgun Gothic", 9, "bold"),
    )
    style.configure(
        _CONTROL_STYLES["primary"],
        font=("Malgun Gothic", 9, "bold"),
        padding=(7, 5),
    )
    style.configure(
        _CONTROL_STYLES["stop"],
        font=("Malgun Gothic", 9, "bold"),
        padding=(7, 5),
    )
    style.configure(
        _CONTROL_STYLES["tool"],
        font=("Malgun Gothic", 8),
        padding=(2, 1),
    )


def build_control_panel(app, parent: tk.Widget) -> None:
    register_style_owner(app, "main-control", lambda: _apply_control_styles(app))
    panel_outer, panel = build_section_frame(parent, title="실행 제어", padding=(8, 6))
    panel_outer.grid(row=0, column=1, sticky="new", padx=(CONTROL_PANEL_LEFT_GAP, 0))
    app.control_section = panel_outer
    panel_outer.configure(width=CONTROL_PANEL_WIDTH)
    panel_outer.grid_propagate(False)
    icons = load_button_icons(app)

    for column in range(2):
        panel.grid_columnconfigure(column, weight=1, uniform="ctrl", minsize=CONTROL_BUTTON_MIN_WIDTH)

    ttk.Label(panel, text="핵심 실행", style=_CONTROL_STYLES["section"]).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, CONTROL_SECTION_ROW_GAP)
    )
    app.btn_start = ttk.Button(
        panel,
        text="검색·검토 시작",
        style=_CONTROL_STYLES["primary"],
        command=app.start_workflow,
        **button_icon_kwargs(icons, "start"),
    )
    app.btn_start.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(0, CONTROL_SECTION_ROW_GAP + 2))

    app.btn_stop = ttk.Button(
        panel,
        text="현재 작업 중지",
        style=_CONTROL_STYLES["stop"],
        command=app.stop_workflow,
        state="disabled",
        **button_icon_kwargs(icons, "stop"),
    )
    app.btn_stop.grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(0, CONTROL_SECTION_ROW_GAP + 2))

    ttk.Label(panel, text="관리·지원", style=_CONTROL_STYLES["section"]).grid(
        row=2, column=0, columnspan=2, sticky="w", pady=(0, CONTROL_SECTION_ROW_GAP)
    )
    buttons = [
        ("업데이트 확인", app.check_for_updates, "update"),
        ("공지사항", app.show_notice, "notice"),
        ("사용 방법", app.show_usage_guide, "help"),
        ("삭제 결과", app.show_deleted_records, "deleted_results"),
        ("리포트 저장", app.save_report, "report_save"),
        ("지원 패키지", app.create_support_bundle, "report_save"),
        ("격리·복원 센터", app.show_quarantine_center, "security"),
        ("설정·예약", app.show_settings, "security"),
        ("드라이브 작업 센터", app.show_drive_recommendations, "security"),
        ("Defender 빠른 검사", app.run_defender_quick_scan, "security"),
        ("로그 폴더", lambda: open_folder(get_app_log_dir()), "log_folder"),
        ("보안 정책", app.show_security_policy, "security"),
    ]
    for index, (text, command, icon_key) in enumerate(buttons):
        row = 3 + index // 2
        column = index % 2
        btn = ttk.Button(
            panel,
            text=text,
            style=_CONTROL_STYLES["tool"],
            command=command,
            **button_icon_kwargs(icons, icon_key),
        )
        is_last_odd = index == len(buttons) - 1 and len(buttons) % 2 == 1
        btn.grid(
            row=row,
            column=0 if is_last_odd else column,
            columnspan=2 if is_last_odd else 1,
            sticky="ew",
            padx=0 if is_last_odd else ((0, 4) if column == 0 else (4, 0)),
            pady=CONTROL_TOOL_ROW_GAP,
        )
        if text == "드라이브 작업 센터":
            app.btn_drive_recommendations = btn
            btn.configure(state="normal")

