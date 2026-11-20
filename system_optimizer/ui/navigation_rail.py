from __future__ import annotations

import tkinter as tk

from system_optimizer.config import APP_NAME, APP_VERSION_DISPLAY
from system_optimizer.ui.dashboard_icons import get_icon
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.utils.resources import build_icon_photo

NAV_BG = "#0F4F88"
NAV_BG_DARK = "#0B477B"
NAV_ACTIVE = "#176FC1"
NAV_FG = "#F7FBFF"
NAV_MUTED = "#C8DCEE"


def _logo_photo(app):
    try:
        icon = build_icon_photo()
        max_side = 44
        factor = max((icon.width() + max_side - 1) // max_side, (icon.height() + max_side - 1) // max_side, 1)
        if factor > 1:
            icon = icon.subsample(factor, factor)
        app.nav_logo_photo = icon
        return icon
    except Exception:
        return None


def build_navigation_rail(app, parent: tk.Widget) -> tk.Frame:
    rail = tk.Frame(parent, bg=NAV_BG, width=STYLE.nav_width, bd=0, highlightthickness=0)
    rail.grid(row=0, column=0, sticky="nsw")
    rail.grid_propagate(False)
    rail.pack_propagate(False)
    app.nav_rail = rail
    app.nav_user_collapsed = False

    brand = tk.Frame(rail, bg=NAV_BG_DARK, height=104)
    brand.pack(fill="x")
    brand.pack_propagate(False)
    logo = _logo_photo(app)
    if logo is not None:
        tk.Label(brand, image=logo, bg=NAV_BG_DARK, bd=0).pack(side="left", padx=(12, 8), pady=19)
    brand_text = tk.Frame(brand, bg=NAV_BG_DARK)
    brand_text.pack(side="left", fill="y", expand=True, pady=(16, 10))
    title = tk.Label(brand_text, text=APP_NAME, bg=NAV_BG_DARK, fg="white", font=("Malgun Gothic", 11, "bold"), anchor="w")
    title.pack(fill="x")
    subtitle = tk.Label(brand_text, text="PC를 더 가볍고 쾌적하게", bg=NAV_BG_DARK, fg=NAV_MUTED, font=("Malgun Gothic", 7), anchor="w")
    subtitle.pack(fill="x", pady=(4, 0))
    version = tk.Label(brand_text, text=f"v{APP_VERSION_DISPLAY}", bg=NAV_BG_DARK, fg=NAV_MUTED, font=("Malgun Gothic", 8), anchor="w")
    version.pack(fill="x", pady=(3, 0))
    app.nav_brand_labels = (title, subtitle, version)

    menu = tk.Frame(rail, bg=NAV_BG)
    menu.pack(fill="x", pady=(9, 0))
    app.nav_buttons = {}

    items = [
        ("home", "nav_home", "홈", lambda: app.show_dashboard_tab("home")),
        ("drives", "nav_drive", "드라이브 분석", lambda: app.show_dashboard_tab("drives")),
        ("cleanup", "nav_settings", "정리 설정", lambda: app.show_dashboard_tab("cleanup")),
        ("history", "nav_history", "실행 기록", lambda: app.show_dashboard_tab("history")),
        ("tools", "nav_tools", "도구 모음", app.show_drive_recommendations),
        ("settings", "nav_settings", "설정", app.show_settings),
    ]
    for index, (key, icon_name, label, command) in enumerate(items):
        icon = get_icon(app, icon_name, 20)
        button = tk.Button(
            menu,
            text=label,
            image=icon if icon is not None else "",
            compound="left",
            command=command,
            bg=NAV_ACTIVE if index == 0 else NAV_BG,
            fg=NAV_FG,
            activebackground=NAV_ACTIVE,
            activeforeground="white",
            relief="flat",
            bd=0,
            anchor="w",
            padx=16,
            pady=12,
            cursor="hand2",
            font=("Malgun Gothic", 10, "bold"),
        )
        button.pack(fill="x")
        app.nav_buttons[key] = button
        button.sunrise_full_text = label  # type: ignore[attr-defined]
        button.sunrise_icon_name = icon_name  # type: ignore[attr-defined]

    footer = tk.Frame(rail, bg=NAV_BG)
    footer.pack(side="bottom", fill="x", padx=16, pady=16)
    foot_title = tk.Label(footer, text=APP_NAME, bg=NAV_BG, fg="white", font=("Malgun Gothic", 9, "bold"), anchor="w")
    foot_title.pack(fill="x")
    foot_version = tk.Label(footer, text=f"v{APP_VERSION_DISPLAY}", bg=NAV_BG, fg=NAV_MUTED, font=("Malgun Gothic", 8), anchor="w")
    foot_version.pack(fill="x", pady=(2, 5))
    foot_links = tk.Label(footer, text="도움말", bg=NAV_BG, fg=NAV_MUTED, font=("Malgun Gothic", 8), anchor="w", cursor="hand2")
    foot_links.pack(fill="x")
    foot_links.bind("<Button-1>", lambda _e: app.show_usage_guide())
    app.nav_footer_widgets = (foot_title, foot_version, foot_links)
    return rail


def toggle_navigation_rail(app) -> None:
    """User-owned open/close contract for the left navigation panel.

    The toggle lives in the header, so the rail can be fully removed rather
    than leaving an unexplained icon-only strip. Tk then gives the freed column
    directly to the central workspace without recreating any page widgets.
    """
    rail = getattr(app, "nav_rail", None)
    if rail is None:
        return
    collapsed = not bool(getattr(app, "nav_user_collapsed", False))
    app.nav_user_collapsed = collapsed
    if collapsed:
        rail.grid_remove()
    else:
        rail.grid(row=0, column=0, sticky="nsw")
        set_navigation_mode(app, getattr(app, "_dashboard_mode", None) or "normal")
    toggle = getattr(app, "dashboard_nav_toggle", None)
    if toggle is not None:
        toggle.configure(text="☰")
    # Recalculate wrapped text and capacity drawing after this explicit action.
    try:
        app.update_idletasks()
        apply_layout = getattr(app, "_apply_dashboard_responsive_layout", None)
        if callable(apply_layout):
            apply_layout(force=True)
    except Exception:
        pass


def set_navigation_mode(app, mode: str) -> None:
    rail = getattr(app, "nav_rail", None)
    if rail is None:
        return
    rail.configure(width=STYLE.nav_width_laptop if mode == "laptop" else STYLE.nav_width_compact if mode == "compact" else STYLE.nav_width)
    for button in getattr(app, "nav_buttons", {}).values():
        icon = get_icon(app, getattr(button, "sunrise_icon_name", "nav_home"), 20)
        button.configure(
            text=getattr(button, "sunrise_full_text", button.cget("text")),
            image=icon if icon is not None else "",
            compound="left",
            anchor="w",
            padx=16,
            font=("Malgun Gothic", 10, "bold"),
        )
