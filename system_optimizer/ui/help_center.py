from __future__ import annotations

import tkinter as tk
import tkinter.scrolledtext as scrolledtext

from system_optimizer.config import APP_NAME, APP_VERSION_DISPLAY, COLORS, USAGE_GUIDE_TEXT
from system_optimizer.ui.popup_chrome import create_popup_window

HELP_SECTIONS: tuple[tuple[str, str], ...] = (
    (
        "시작하기",
        "Sunrise Cleaner는 검색 → 검토 → 사용자 승인 → 실행 순서로 동작합니다.\n\n"
        "삭제나 정리 기능은 사용자가 승인한 항목만 처리하며, 드라이브 분석과 일반 정리 기능은 서로 분리되어 있습니다.\n\n"
        + USAGE_GUIDE_TEXT,
    ),
    (
        "홈",
        "홈은 최근 정리 이력, 현재 드라이브 상태, 빠른 실행, 드라이브 도구와 공지사항을 한 곳에서 확인하는 시작 화면입니다.\n\n"
        "드라이브 전체 분석은 왼쪽의 '드라이브 분석' 메뉴에서 실행하고, 홈에서는 작업 상태를 빠르게 확인하거나 주요 기능으로 이동합니다.",
    ),
    (
        "드라이브 분석",
        "드라이브 분석에서는 드라이브별 전체 용량·사용량·여유 공간·사용률과 주요 발견 항목을 확인합니다.\n\n"
        "드라이브 건강 진단 대상은 현재 세션에서 사용자가 직접 선택해야 합니다. 자동으로 모든 드라이브를 정리 대상으로 확대하지 않습니다.",
    ),
    (
        "정리·삭제",
        "정리·삭제는 먼저 후보를 검색하고 결과를 검토한 뒤 사용자가 승인한 항목만 실행합니다.\n\n"
        "대용량·중복 파일 분석 결과는 실행 기록의 ‘파일 분석 결과’에서 검색·정렬·경로 복사·CSV 내보내기로 확인할 수 있으며 자동 삭제 후보로 전달되지 않습니다.\n\n"
        "드라이브 카드의 제한 정리는 미디어 최적화와 임시/캐시 범위만 허용하며, CHKDSK 복구·SFC·광범위 사용자 파일 삭제는 자동 실행하지 않습니다.",
    ),
    (
        "설정·예약",
        "프로필, 글자 배율, 언어, 알림과 정리 옵션을 조정할 수 있습니다.\n\n"
        "설정은 사용자 데이터 영역에 보존되며 프로그램 업데이트 파일과 분리됩니다. Windows 유지관리 작업은 현재 계정 권한으로 시도하고 UAC 권한 상승은 요청하지 않습니다. Windows가 거부하면 해당 작업의 실패 이유를 표시합니다.",
    ),
    (
        "자주 묻는 질문",
        "Q. 분석만 해도 파일이 삭제되나요?\nA. 아니요. 분석 결과를 확인한 뒤 별도의 사용자 승인이 있어야 삭제가 진행됩니다.\n\n"
        "Q. 업데이트는 자동 설치되나요?\nA. 아니요. 새 버전을 확인하더라도 다운로드와 적용은 사용자가 승인해야 합니다.\n\n"
        "Q. 드라이브 분석과 정리 기능은 같은 기능인가요?\nA. 아닙니다. 드라이브 분석은 상태와 후보를 보여주는 기능이며 실제 정리는 별도 승인 흐름을 거칩니다.\n\n"
        "Q. 현재 버전은 무엇인가요?\nA. v" + APP_VERSION_DISPLAY + "입니다.",
    ),
)


def show_help_center(app) -> tk.Toplevel:
    win, body = create_popup_window(app, f"{APP_NAME} 도움말", width=920, height=620, min_width=720, min_height=480)
    tab_surface = tk.Frame(body, bg="#F3F7FB", highlightthickness=1, highlightbackground="#D6E2EE")
    tab_surface.pack(fill="x", padx=10, pady=(10, 0))
    for index in range(len(HELP_SECTIONS)):
        tab_surface.grid_columnconfigure(index, weight=1, uniform="sunrise_help_tabs")

    tab_buttons: list[tk.Button] = []
    selected_index = [0]
    content = scrolledtext.ScrolledText(
        body,
        wrap="word",
        font=("Malgun Gothic", 10),
        relief="flat",
        bd=0,
        padx=16,
        pady=14,
        background="#F8FBFE",
        foreground=COLORS["text"],
        insertbackground=COLORS["primary"],
        selectbackground="#CFE5FA",
        selectforeground=COLORS["primary_dark"],
        highlightthickness=1,
        highlightbackground="#D6E6F4",
        highlightcolor=COLORS["primary"],
    )
    content.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def select_section(index: int, *, focus: bool = False) -> None:
        index = max(0, min(len(HELP_SECTIONS) - 1, int(index)))
        selected_index[0] = index
        for button_index, button in enumerate(tab_buttons):
            active = button_index == index
            button.configure(
                bg=COLORS["primary"] if active else "#EAF4FF",
                fg="#FFFFFF" if active else COLORS["header"],
                activebackground=COLORS["primary_dark"] if active else "#D6EAFC",
                activeforeground="#FFFFFF" if active else COLORS["primary_dark"],
                highlightbackground=COLORS["primary"] if active else "#D6E6F4",
                relief="flat",
            )
        content.configure(state="normal")
        content.delete("1.0", "end")
        content.insert("1.0", HELP_SECTIONS[index][1])
        content.configure(state="disabled")
        content.yview_moveto(0.0)
        if focus:
            tab_buttons[index].focus_set()

    def move_section(index: int, event) -> str:
        key = str(getattr(event, "keysym", ""))
        if key == "Left":
            target = (index - 1) % len(HELP_SECTIONS)
        elif key == "Right":
            target = (index + 1) % len(HELP_SECTIONS)
        elif key == "Home":
            target = 0
        else:
            target = len(HELP_SECTIONS) - 1
        select_section(target, focus=True)
        return "break"

    for index, (title, _article) in enumerate(HELP_SECTIONS):
        button = tk.Button(
            tab_surface,
            text=title,
            command=lambda selected=index: select_section(selected),
            bg="#EAF4FF",
            fg=COLORS["header"],
            activebackground="#D6EAFC",
            activeforeground=COLORS["primary_dark"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#D6E6F4",
            highlightcolor=COLORS["primary"],
            font=("Malgun Gothic", 10, "bold"),
            anchor="center",
            justify="center",
            padx=7,
            pady=9,
            cursor="hand2",
            takefocus=True,
        )
        button.grid(row=0, column=index, sticky="nsew", padx=2, pady=2)
        button.bind("<Left>", lambda event, selected=index: move_section(selected, event), add="+")
        button.bind("<Right>", lambda event, selected=index: move_section(selected, event), add="+")
        button.bind("<Home>", lambda event, selected=index: move_section(selected, event), add="+")
        button.bind("<End>", lambda event, selected=index: move_section(selected, event), add="+")
        tab_buttons.append(button)

    select_section(0)
    win.sunrise_help_tabs = tab_surface  # type: ignore[attr-defined]
    win.sunrise_help_tab_buttons = tuple(tab_buttons)  # type: ignore[attr-defined]
    win.sunrise_help_selected_index = selected_index  # type: ignore[attr-defined]
    win.sunrise_help_content = content  # type: ignore[attr-defined]
    win.sunrise_help_style = "SunriseHelp.ButtonTabs"  # type: ignore[attr-defined]
    return win
