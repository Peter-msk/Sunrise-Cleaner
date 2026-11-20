from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.ui.current_ui_contract import DRIVE_CHECK_COLUMNS, HEALTH_SCOPE_LINES, HEALTH_SCOPE_WRAP_LENGTH
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.ui.tooltips import Tooltip


_CARD_PALETTES = {
    "safety": {
        "accent": "#1769B0",
        "header_bg": "#F2F7FD",
    },
    "health": {
        "accent": "#16845B",
        "header_bg": "#F0FAF5",
    },
}


def _card_style_names(kind: str) -> dict[str, str]:
    scope = StyleScope(f"Task{kind.title()}")
    return {
        "body": scope.name("Body", "TFrame"),
        "option": scope.name("Option", "TCheckbutton"),
        "drive": scope.name("Drive", "TCheckbutton"),
        "field": scope.name("Field", "TLabel"),
    }


def _apply_card_style(window, kind: str) -> None:
    names = _card_style_names(kind)
    style = ttk.Style(window)
    style.configure(names["body"], background=COLORS["surface"])
    style.configure(
        names["option"],
        background=COLORS["surface"],
        foreground=COLORS["text"],
        font=("Malgun Gothic", 9),
    )
    style.map(names["option"], background=[("active", COLORS["surface"]), ("disabled", COLORS["surface"])])
    style.configure(
        names["drive"],
        background=COLORS["surface"],
        foreground=COLORS["header"],
        font=("Malgun Gothic", 9, "bold"),
    )
    style.map(names["drive"], background=[("active", COLORS["surface"]), ("disabled", COLORS["surface"])])
    style.configure(
        names["field"],
        background=COLORS["surface"],
        foreground=COLORS["muted"],
        font=("Malgun Gothic", 8, "bold"),
    )


def configure_task_card_styles(app) -> None:
    for kind in _CARD_PALETTES:
        register_style_owner(
            app,
            f"task-card:{kind}",
            lambda _kind=kind: _apply_card_style(app, _kind),
        )


def _card(app, parent: tk.Widget, *, title: str, icon: str, kind: str) -> tuple[tk.Frame, ttk.Frame]:
    palette = _CARD_PALETTES[kind]
    # Use a real 1px structural ring instead of Tk highlight borders. On
    # Windows/DPI builds a highlight border can visually disappear under a
    # child surface at the bottom edge, making the card look open. The ring is
    # owned by this card and remains visible on all four sides.
    outer = tk.Frame(parent, bg=COLORS["border"], bd=0, highlightthickness=0)
    surface = tk.Frame(outer, bg=COLORS["surface"], bd=0, highlightthickness=0)
    surface.pack(fill="both", expand=True, padx=1, pady=1)

    # Do not force a pixel header height. Let the label's font metrics define
    # the row height so Malgun Gothic at 125/150% cannot be vertically clipped.
    header = tk.Frame(surface, bg=palette["header_bg"])
    header.pack(fill="x")
    tk.Frame(header, width=5, bg=palette["accent"]).pack(side="left", fill="y")
    title_label = tk.Label(
        header,
        text=f"{icon}  {title}",
        bg=palette["header_bg"],
        fg=palette["accent"],
        font=("Malgun Gothic", 10, "bold"),
        anchor="w",
        pady=0,
    )
    title_label.pack(side="left", padx=(10, 10), pady=5)
    body = ttk.Frame(surface, style=_card_style_names(kind)["body"], padding=(10, 7))
    body.pack(fill="both", expand=True)
    outer.sunrise_surface = surface  # type: ignore[attr-defined]
    outer.sunrise_header = header  # type: ignore[attr-defined]
    outer.sunrise_title_label = title_label  # type: ignore[attr-defined]
    outer.sunrise_body = body  # type: ignore[attr-defined]
    return outer, body


def _option_check(
    parent: tk.Widget,
    *,
    text: str,
    variable,
    row: int,
    column: int,
    columnspan: int = 1,
    pady: int = 2,
    app=None,
    full_text: str | None = None,
    compact_text: str | None = None,
    style: str,
):
    check = ttk.Checkbutton(parent, text=full_text or text, variable=variable, style=style)
    check.sunrise_full_text = full_text or text  # type: ignore[attr-defined]
    check.sunrise_compact_text = compact_text or text  # type: ignore[attr-defined]
    check.sunrise_full_grid_pady = pady  # type: ignore[attr-defined]
    check.grid(
        row=row,
        column=column,
        columnspan=columnspan,
        sticky="w",
        padx=(0, 6) if column == 0 else (6, 0),
        pady=pady,
    )
    if app is not None and full_text and compact_text:
        responsive_widgets = getattr(app, "responsive_text_widgets", None)
        if responsive_widgets is None:
            responsive_widgets = []
            app.responsive_text_widgets = responsive_widgets
        responsive_widgets.append((check, full_text, compact_text))
    return check


def build_safety_card(app, parent: tk.Widget) -> tk.Frame:
    styles = _card_style_names("safety")
    outer, body = _card(app, parent, title="안전 정리 및 분석", icon="◆", kind="safety")
    for column in range(2):
        body.grid_columnconfigure(column, weight=1, uniform="safety_option")

    auto_check = _option_check(
        body,
        text="자동 정리",
        full_text="자동 안전 정리",
        compact_text="자동 정리",
        variable=app.opt_auto,
        row=0,
        column=0,
        app=app,
        style=styles["option"],
    )
    Tooltip(auto_check, text_getter=lambda: "임시 파일·캐시·오류 덤프 등 안전 후보를 검색합니다. 실제 삭제는 사용자 승인 후 수행합니다.")
    space_check = _option_check(
        body,
        text="용량 확보",
        full_text="용량 확보 센터",
        compact_text="용량 확보",
        variable=app.opt_space_recovery,
        row=0,
        column=1,
        app=app,
        style=styles["option"],
    )
    app.chk_space_recovery = space_check
    Tooltip(space_check, text_getter=lambda: "휴지통·임시·캐시·오류덤프 등 재생성 가능한 공간을 분석합니다. 실제 삭제는 최종 선택 후에만 수행합니다.")
    app_cache_check = _option_check(
        body,
        text="앱 캐시",
        full_text="앱 캐시·잔여 데이터",
        compact_text="앱 캐시",
        variable=app.opt_selectable,
        row=1,
        column=0,
        app=app,
        style=styles["option"],
    )
    Tooltip(app_cache_check, text_getter=lambda: "앱 캐시·로그와 제거된 앱의 잔여 후보를 검토합니다.")
    program_check = _option_check(
        body,
        text="프로그램",
        full_text="프로그램·ActiveX 분석",
        compact_text="프로그램",
        variable=app.opt_programs,
        row=1,
        column=1,
        app=app,
        style=styles["option"],
    )
    Tooltip(program_check, text_getter=lambda: "오래된 설치 프로그램과 등록된 ActiveX 사용 흔적을 분석합니다. 자동 삭제 대상이 아닌 항목은 검토 전용으로 표시합니다.")
    disk_check = _option_check(
        body,
        text="디스크 정밀",
        full_text="시스템 드라이브 정밀 분석",
        compact_text="디스크 정밀",
        variable=app.opt_disk,
        row=2,
        column=0,
        app=app,
        style=styles["option"],
    )
    Tooltip(disk_check, text_getter=lambda: "시스템 드라이브의 저장장치·파일시스템 상태를 읽기 전용으로 정밀 분석합니다.")
    file_check = _option_check(
        body,
        text="대용량·중복",
        full_text="대용량·중복 파일 분석",
        compact_text="대용량·중복",
        variable=app.opt_file_analysis,
        row=2,
        column=1,
        app=app,
        style=styles["option"],
    )
    Tooltip(file_check, text_getter=lambda: "대용량·중복 파일을 분석만 하며 삭제 후보로 전달하지 않습니다.")

    print_check = _option_check(
        body,
        text="인쇄 대기열",
        full_text="내 인쇄 작업 정리",
        compact_text="인쇄 대기열",
        variable=app.opt_print_queue,
        row=3,
        column=0,
        app=app,
        style=styles["option"],
    )
    app.chk_print_queue = print_check
    Tooltip(print_check, text_getter=lambda: "현재 사용자 계정의 인쇄 작업만 찾아 선택한 작업을 시도합니다. UAC를 띄우지 않으며 Windows가 권한을 거부하면 결과에 표시합니다.")
    update_check = _option_check(
        body,
        text="업데이트 잔여",
        full_text="업데이트 다운로드 잔여 정리",
        compact_text="업데이트 잔여",
        variable=app.opt_update_residue,
        row=3,
        column=1,
        app=app,
        style=styles["option"],
    )
    app.chk_update_residue = update_check
    Tooltip(update_check, text_getter=lambda: "오래된 Windows 업데이트 다운로드 항목만 후보로 표시합니다. 선택한 항목은 현재 권한으로 시도하며 권한 거부 시 중단합니다.")
    return outer


def _drive_checks(app, parent: tk.Widget) -> ttk.Frame:
    styles = _card_style_names("health")
    drive_frame = ttk.Frame(parent, style=styles["body"])
    drive_frame.grid_columnconfigure(0, weight=1)
    header_row = ttk.Frame(drive_frame, style=styles["body"])
    header_row.grid(row=0, column=0, sticky="ew", pady=(1, 3))
    header_row.sunrise_full_grid_pady = (1, 3)  # type: ignore[attr-defined]
    header_row.grid_columnconfigure(0, weight=1)
    ttk.Label(header_row, text="대상 드라이브", style=styles["field"]).grid(row=0, column=0, sticky="w")
    app.chk_disk_fragmentation = ttk.Checkbutton(
        header_row,
        text="조각화 분석",
        variable=app.opt_disk_fragmentation,
        style=styles["drive"],
    )
    app.chk_disk_fragmentation.grid(row=0, column=1, sticky="e", padx=(8, 0))

    checks_frame = ttk.Frame(drive_frame, style=styles["body"])
    checks_frame.grid(row=1, column=0, sticky="ew")
    for column in range(DRIVE_CHECK_COLUMNS):
        checks_frame.grid_columnconfigure(column, weight=1, uniform="disk_drive_check")

    app.disk_health_drive_checks = []
    for index, (drive_letter, drive_var) in enumerate(app.disk_health_drive_vars.items()):
        check = ttk.Checkbutton(
            checks_frame,
            text=drive_letter,
            variable=drive_var,
            style=styles["drive"],
        )
        check.grid(
            row=index // DRIVE_CHECK_COLUMNS,
            column=index % DRIVE_CHECK_COLUMNS,
            sticky="w",
            padx=(0, 10),
            pady=2,
        )
        check.sunrise_full_grid_pady = 2  # type: ignore[attr-defined]
        app.disk_health_drive_checks.append(check)
    return drive_frame


def _bind_drive_state(app) -> None:
    def sync_disk_health_drive_state(*_args) -> None:  # type: ignore[no-untyped-def]
        state = "normal" if app.opt_disk_health.get() else "disabled"
        for check in app.disk_health_drive_checks:
            check.configure(state=state)
        if getattr(app, "chk_disk_fragmentation", None) is not None:
            app.chk_disk_fragmentation.configure(state=state)
        if state == "disabled":
            app.opt_disk_fragmentation.set(False)

    app.opt_disk_health.trace_add("write", sync_disk_health_drive_state)
    sync_disk_health_drive_state()


def build_health_card(app, parent: tk.Widget) -> tk.Frame:
    styles = _card_style_names("health")
    outer, body = _card(app, parent, title="읽기 전용 건강 진단", icon="●", kind="health")
    for column in range(2):
        body.grid_columnconfigure(column, weight=1, uniform="health_option")

    app.chk_disk_health = _option_check(
        body,
        text="종합 진단",
        full_text="종합 진단 · 읽기 전용",
        compact_text="종합 진단",
        variable=app.opt_disk_health,
        row=0,
        column=0,
        app=app,
        style=styles["option"],
    )
    Tooltip(app.chk_disk_health, text_getter=lambda: "저장장치 상태를 읽기 전용으로 점검합니다. 자동 복구·강제 수정은 수행하지 않습니다.")
    system_health_check = _option_check(
        body,
        text="시스템 건강",
        full_text="Windows 시스템 건강 진단",
        compact_text="시스템 건강",
        variable=app.opt_system_diagnostics,
        row=0,
        column=1,
        app=app,
        style=styles["option"],
    )
    Tooltip(system_health_check, text_getter=lambda: "Windows 구성요소·업데이트·시작프로그램 상태를 읽기 전용으로 확인합니다. 자동 복구는 수행하지 않습니다.")
    drive_frame = _drive_checks(app, body)
    drive_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(1, 3))
    drive_frame.sunrise_full_grid_pady = (1, 3)  # type: ignore[attr-defined]

    security_check = _option_check(
        body,
        text="보안 점검",
        full_text="보안 노출·백신 점검",
        compact_text="보안 점검",
        variable=app.opt_security_scan,
        row=2,
        column=0,
        app=app,
        style=styles["option"],
    )
    app.chk_security_scan = security_check
    Tooltip(security_check, text_getter=lambda: "Windows 보안 공급자·시작프로그램·다운로드/임시 실행파일의 위험 신호를 점검합니다. 악성코드 확정 진단은 아닙니다.")
    performance_check = _option_check(
        body,
        text="성능 샘플",
        full_text="드라이브 성능 샘플 검사",
        compact_text="성능 샘플",
        variable=app.opt_performance_test,
        row=2,
        column=1,
        app=app,
        style=styles["option"],
    )
    app.chk_performance_test = performance_check
    Tooltip(performance_check, text_getter=lambda: "선택 드라이브에 최대 64MiB 임시 파일을 쓰고 읽는 비파괴 샘플입니다. 전체 스트레스 테스트나 장애 확정 진단은 하지 않습니다.")
    app.storage_health_scope_full_text = (
        "연결관계 · SMART 예측 · SSD/NVMe 상세정보 · 오류이벤트 · CHKDSK · TRIM · 공간위험 · 종합등급 · 진단신뢰도 · 이전추세"
    )
    app.storage_health_scope_label = tk.Label(
        body,
        text="SMART · SSD/NVMe · 오류 · CHKDSK\n연결 · TRIM · 공간 · 등급 · 추세",
        bg=COLORS["surface"],
        fg=COLORS["muted"],
        font=("Malgun Gothic", 8),
        anchor="w",
        justify="left",
        wraplength=HEALTH_SCOPE_WRAP_LENGTH,
        height=HEALTH_SCOPE_LINES,
    )
    app.storage_health_scope_label.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(3, 0))
    app.storage_health_scope_label.sunrise_full_grid_pady = (3, 0)  # type: ignore[attr-defined]
    Tooltip(app.storage_health_scope_label, text_getter=lambda: app.storage_health_scope_full_text)
    _bind_drive_state(app)
    return outer
