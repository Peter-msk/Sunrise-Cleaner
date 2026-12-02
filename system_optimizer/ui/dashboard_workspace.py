from __future__ import annotations

import tkinter as tk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_icons import get_icon, icon_button_kwargs
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import CARD_BORDER, make_surface
from system_optimizer.ui.dashboard_responsive import apply_workspace_responsive_widths, set_workspace_mode, set_cleanup_mode, apply_status_page_width
from system_optimizer.ui.dashboard_refresh import refresh_dashboard, refresh_status_pages
from system_optimizer.ui.home_page import build_home_page, refresh_home_page
from system_optimizer.ui.dashboard_drive_page import build_drive_page as _build_drive_page
from system_optimizer.ui.dashboard_drive_table import (
    DRIVE_CHECK_GUTTER_WIDTH, DRIVE_TABLE_COLUMN_WEIGHTS, DRIVE_USAGE_BAR_WIDTH, _drive_row,
)
from system_optimizer.ui.dashboard_cleanup_page import build_cleanup_page as _build_cleanup_page
from system_optimizer.ui.dashboard_status_pages import (
    build_health_page as _build_health_page, build_history_page as _build_history_page,
)



def _summary_card(parent: tk.Widget, *, app, title: str, icon_name: str, value_var: tk.StringVar, detail_var: tk.StringVar, tone: str) -> tk.Frame:
    outer, body = make_surface(parent)
    body.configure(padx=10, pady=8)
    head = tk.Frame(body, bg="white")
    head.pack(fill="both", expand=True)
    icon_bg = "white"
    icon_wrap = tk.Frame(head, bg=icon_bg, width=34, height=34)
    icon_wrap.pack(side="left", padx=(0, 10), anchor="n")
    icon_wrap.pack_propagate(False)
    icon = get_icon(app, icon_name, 22)
    tk.Label(icon_wrap, image=icon if icon is not None else "", bg=icon_bg, bd=0).pack(expand=True)
    texts = tk.Frame(head, bg="white")
    texts.pack(side="left", fill="both", expand=True)
    title_label = tk.Label(texts, text=title, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.section_title_font_size, "bold"), anchor="w")
    title_label.pack(fill="x")
    value = tk.Label(texts, textvariable=value_var, bg="white", fg=tone, font=("Malgun Gothic", 13, "bold"), anchor="w")
    value.pack(fill="x", pady=(1, 0))
    detail = tk.Label(texts, textvariable=detail_var, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w")
    detail.pack(fill="x", pady=(2, 0))
    chevron = tk.Label(head, text="›", bg="white", fg="#2A6FAF", font=("Malgun Gothic", 12, "bold"), anchor="e")
    chevron.pack(side="right", padx=(4, 0), fill="y")
    outer.sunrise_value = value  # type: ignore[attr-defined]
    outer.sunrise_detail = detail  # type: ignore[attr-defined]
    outer.sunrise_title = title_label  # type: ignore[attr-defined]
    outer.sunrise_icon_wrap = icon_wrap  # type: ignore[attr-defined]
    outer.sunrise_chevron = chevron  # type: ignore[attr-defined]
    return outer


def _build_summary_row(app, parent: tk.Widget) -> tk.Frame:
    row = tk.Frame(parent, bg=COLORS["bg"], height=STYLE.summary_height)
    row.grid(row=0, column=0, sticky="ew", pady=(0, STYLE.section_gap))
    row.grid_propagate(False)
    for i in range(4):
        row.grid_columnconfigure(i, weight=1, uniform="dashboard_summary")
    app.dashboard_summary_row = row

    cards = [
        ("삭제 가능 항목", "summary_trash", app.dashboard_reclaim_var, app.dashboard_reclaim_detail_var, "#1478D4"),
        ("시스템 상태", "summary_check", app.dashboard_system_status_var, app.dashboard_system_detail_var, COLORS["success"]),
        ("분석된 드라이브", "summary_drive", app.dashboard_drive_count_var, app.dashboard_drive_detail_var, "#1874C9"),
        ("최근 정리", "summary_clock", app.dashboard_recent_var, app.dashboard_recent_detail_var, "#1478D4"),
    ]
    app.dashboard_summary_cards = []
    for index, data in enumerate(cards):
        card = _summary_card(row, app=app, title=data[0], icon_name=data[1], value_var=data[2], detail_var=data[3], tone=data[4])
        card.grid(row=0, column=index, sticky="nsew", padx=((0, 4) if index == 0 else (4, 4) if index < 3 else (4, 0)))
        app.dashboard_summary_cards.append(card)
    return row


def _make_tab_button(app, parent: tk.Widget, key: str, label: str, icon_name: str) -> tuple[tk.Frame, tk.Button, tk.Frame]:
    slot = tk.Frame(parent, bg="#FFFFFF", bd=0, highlightthickness=0)
    slot.grid_rowconfigure(0, weight=1)
    slot.grid_columnconfigure(0, weight=1)
    icon = get_icon(app, icon_name, 18)
    btn = tk.Button(
        slot,
        text=label,
        image=icon if icon is not None else "",
        compound="left",
        command=lambda: app.show_dashboard_tab(key),
        bg="#FFFFFF",
        fg=COLORS["text"],
        activebackground="#F4F9FE",
        activeforeground=COLORS["header"],
        relief="flat",
        bd=0,
        padx=9,
        pady=6,
        font=("Malgun Gothic", STYLE.action_font_size, "bold"),
        cursor="hand2",
    )
    btn.grid(row=0, column=0, sticky="nsew")
    underline = tk.Frame(slot, bg="#FFFFFF", height=3, bd=0, highlightthickness=0)
    underline.grid(row=1, column=0, sticky="ew")
    underline.grid_propagate(False)
    return slot, btn, underline


def _build_tabs(app, parent: tk.Widget) -> tuple[tk.Frame, tk.Frame]:
    outer, surface = make_surface(parent)
    outer.grid(row=1, column=0, sticky="nsew")
    surface.grid_rowconfigure(1, weight=1)
    surface.grid_columnconfigure(0, weight=1)
    app.dashboard_center_shell = outer

    tabs = tk.Frame(surface, bg="white", height=STYLE.tab_height)
    tabs.grid(row=0, column=0, sticky="ew")
    tabs.grid_propagate(False)
    for i in range(4): tabs.grid_columnconfigure(i, weight=1, uniform="dashboard_tabs")
    tab_defs = [
        ("drives", "tab_drive", "드라이브 현황"),
        ("cleanup", "tab_cleanup", "정리 권장 항목"),
        ("health", "tab_health", "시스템 건강도"),
        ("history", "tab_history", "최근 작업 내역"),
    ]
    app.dashboard_tab_buttons = {}
    app.dashboard_tab_underlines = {}
    for i, (key, icon, label) in enumerate(tab_defs):
        slot, btn, underline = _make_tab_button(app, tabs, key, label, icon)
        slot.grid(row=0, column=i, sticky="nsew")
        app.dashboard_tab_buttons[key] = btn
        app.dashboard_tab_underlines[key] = underline

    tk.Frame(surface, bg=CARD_BORDER, height=1).grid(row=1, column=0, sticky="new")
    stack = tk.Frame(surface, bg="white")
    stack.grid(row=1, column=0, sticky="nsew", pady=(1, 0))
    stack.grid_rowconfigure(0, weight=1)
    stack.grid_columnconfigure(0, weight=1)
    app.dashboard_stack = stack
    app.dashboard_pages = {}
    return outer, stack










def build_dashboard_workspace(app, parent: tk.Widget) -> tk.Frame:
    workspace = tk.Frame(parent, bg=COLORS["bg"])
    workspace.grid(row=0, column=0, sticky="nsew", padx=(0, STYLE.content_gap))
    workspace.grid_columnconfigure(0, weight=1)
    workspace.grid_rowconfigure(1, weight=1)
    app.dashboard_workspace = workspace
    _build_summary_row(app, workspace)
    _outer, stack = _build_tabs(app, workspace)
    _build_drive_page(app, stack)
    build_home_page(app, workspace)
    return workspace


def show_dashboard_tab(app, key: str, *, refresh: bool = True) -> None:
    pages = app.dashboard_pages
    # Only the home and drive trees are needed by startup. The other pages
    # have their own builders and use the existing live workflow state.
    builders = {"cleanup": _build_cleanup_page, "health": _build_health_page,
                "history": _build_history_page}
    if key not in pages and key in builders:
        builders[key](app, app.dashboard_stack)
        if key == "cleanup":
            set_cleanup_mode(app, getattr(app, "_dashboard_mode", "normal"))
        else:
            refresh_status_pages(app, page=key)
            label = getattr(app, f"dashboard_{key}_text_label")
            # The fixed root does not resize when a lazy page is first mapped.
            # Its own text container must establish the final wrap width.
            label.master.bind("<Configure>", lambda _event, k=key, w=label: apply_status_page_width(app, k, w), add="+")
    if key not in pages:
        key = "home"

    home_page = getattr(app, "dashboard_home_page", None)
    summary = getattr(app, "dashboard_summary_row", None)
    center = getattr(app, "dashboard_center_shell", None)
    if key == "home":
        if summary is not None:
            summary.grid_remove()
        if center is not None:
            center.grid_remove()
        if home_page is not None:
            home_page.grid(row=0, column=0, rowspan=2, sticky="nsew")
        if refresh:
            snapshot = getattr(app, "_dashboard_disk_usage_snapshot", None)
            refresh_home_page(app, drive_usage=snapshot if isinstance(snapshot, dict) else None)
    else:
        if home_page is not None:
            home_page.grid_remove()
        if summary is not None and not summary.winfo_manager():
            summary.grid(row=0, column=0, sticky="ew", pady=(0, STYLE.section_gap))
        if center is not None and not center.winfo_manager():
            center.grid(row=1, column=0, sticky="nsew")
        pages[key].tkraise()

    app.dashboard_active_tab = key
    for tab_key, button in getattr(app, "dashboard_tab_buttons", {}).items():
        active = tab_key == key
        button.configure(bg="#FFFFFF", fg="#0870CE" if active else COLORS["text"], font=("Malgun Gothic", STYLE.action_font_size, "bold" if active else "normal"))
        underline = getattr(app, "dashboard_tab_underlines", {}).get(tab_key)
        if underline is not None:
            underline.configure(bg="#1685E5" if active else "#FFFFFF")
    nav_key = {"home": "home", "drives": "drives", "cleanup": "cleanup", "history": "history", "health": "drives"}.get(key, "home")
    for key_name, button in getattr(app, "nav_buttons", {}).items():
        button.configure(bg="#176FC1" if key_name == nav_key else "#0F4F88")
