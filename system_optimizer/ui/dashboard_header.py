from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import APP_VERSION_DISPLAY, COLORS
from system_optimizer.core.workflow_profiles import PROFILE_NAMES
from system_optimizer.ui.accessibility import FONT_SCALE_VALUES
from system_optimizer.ui.dashboard_icons import get_icon
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.localization import LANGUAGE_NAMES, display_language, normalize_language

HEADER_BG = "#F5FAFE"


def build_dashboard_header(app, parent: tk.Widget) -> tk.Frame:
    frame = tk.Frame(parent, bg=HEADER_BG, height=STYLE.header_height, bd=0, highlightthickness=0)
    frame.grid(row=0, column=0, sticky="ew")
    frame.grid_propagate(False)
    frame.grid_columnconfigure(0, weight=1)
    frame.grid_columnconfigure(1, weight=1)
    app.dashboard_header = frame

    left = tk.Frame(frame, bg=HEADER_BG)
    left.grid(row=0, column=0, sticky="nw", padx=(14, 10), pady=(15, 8))
    app.dashboard_nav_toggle = tk.Button(
        left, text="☰", command=app.toggle_navigation_rail,
        bg="#EAF4FF", fg=COLORS["header"], activebackground="#D6EAFC",
        activeforeground=COLORS["primary_dark"], relief="flat", bd=0,
        highlightthickness=1, highlightbackground="#C8DFF3",
        font=("Malgun Gothic", 12, "bold"), width=3, padx=0, pady=3,
        cursor="hand2",
    )
    app.dashboard_nav_toggle.pack(side="left", anchor="n", padx=(0, 10), pady=(1, 0))
    text_wrap = tk.Frame(left, bg=HEADER_BG)
    text_wrap.pack(side="left", anchor="n")
    greeting = tk.Label(text_wrap, text="안녕하세요!", bg=HEADER_BG, fg="#0870CE", font=("Malgun Gothic", 21, "bold"), anchor="w")
    greeting.pack(anchor="w")
    subtitle = tk.Label(text_wrap, text="Sunrise Cleaner와 함께 더 빠르고 쾌적한 PC 환경을 만들어보세요.", bg=HEADER_BG, fg=COLORS["text"], font=("Malgun Gothic", 11), anchor="w")
    subtitle.pack(anchor="w", pady=(2, 0))
    app.dashboard_header_texts = (greeting, subtitle)

    right = tk.Frame(frame, bg=HEADER_BG)
    right.grid(row=0, column=1, sticky="ne", padx=(10, 20), pady=(11, 7))
    tools = tk.Frame(right, bg=HEADER_BG)
    tools.pack(anchor="e")

    app.dashboard_search_var = tk.StringVar(value="")
    search = ttk.Entry(tools, textvariable=app.dashboard_search_var, width=36)
    search.pack(side="left", padx=(0, 7))
    search.insert(0, "드라이브, 파일, 기능을 검색하세요")
    search.bind("<FocusIn>", lambda _e: search.delete(0, "end") if search.get().startswith("드라이브,") else None)
    search.bind("<Return>", lambda _e: app.run_dashboard_search())
    app.dashboard_search_entry = search

    user_icon = get_icon(app, "header_user", 16)
    user_mark = tk.Label(tools, image=user_icon if user_icon is not None else "", bg=HEADER_BG, bd=0)
    user_mark.pack(side="left", padx=(0, 3))
    app.dashboard_header_user_mark = user_mark

    app.profile_combo = ttk.Combobox(tools, textvariable=app.profile_var, values=PROFILE_NAMES, state="readonly", width=9)
    app.profile_combo.pack(side="left", padx=(0, 5))
    app.font_scale_combo = ttk.Combobox(tools, textvariable=app.font_scale_var, values=FONT_SCALE_VALUES, state="readonly", width=5)
    app.font_scale_combo.pack(side="left", padx=(0, 5))
    app.language_display_var = tk.StringVar(value=display_language(app.language_var.get()))
    app.language_combo = ttk.Combobox(tools, textvariable=app.language_display_var, values=LANGUAGE_NAMES, state="readonly", width=7)
    app.language_combo.pack(side="left", padx=(0, 5))
    app.language_combo.bind("<<ComboboxSelected>>", lambda _e: app.language_var.set(normalize_language(app.language_display_var.get())))
    app.language_var.trace_add("write", lambda *_a: app.language_display_var.set(display_language(app.language_var.get())))


    slogan = tk.Label(right, text=f"v{APP_VERSION_DISPLAY} · 작은 정리가 더 좋은 하루를 만듭니다.", bg=HEADER_BG, fg=COLORS["header"], font=("Malgun Gothic", 9, "bold"), anchor="e")
    slogan.pack(anchor="e", pady=(9, 0))
    app.dashboard_header_slogan = slogan
    return frame


def set_header_mode(app, mode: str) -> None:
    header = getattr(app, "dashboard_header", None)
    if header is None:
        return
    short = mode in {"laptop", "compact"}
    header.configure(height=STYLE.header_height_laptop if short else STYLE.header_height)
    texts = getattr(app, "dashboard_header_texts", ())
    if texts:
        texts[0].configure(font=("Malgun Gothic", 14 if short else 21, "bold"))
        texts[1].configure(font=("Malgun Gothic", 9 if short else 11))
    entry = getattr(app, "dashboard_search_entry", None)
    mark = getattr(app, "dashboard_header_user_mark", None)
    if short:
        if entry is not None:
            entry.pack_forget()
        if mark is not None:
            mark.pack_forget()
    else:
        if mark is not None and not mark.winfo_manager():
            mark.pack(side="left", padx=(0, 3), before=app.profile_combo)
        if entry is not None and not entry.winfo_manager():
            entry.pack(side="left", padx=(0, 7), before=mark if mark is not None and mark.winfo_manager() else app.profile_combo)
    slogan = getattr(app, "dashboard_header_slogan", None)
    if slogan is not None:
        slogan.configure(text=f"v{APP_VERSION_DISPLAY}" if short else f"v{APP_VERSION_DISPLAY} · 작은 정리가 더 좋은 하루를 만듭니다.")
    toggle = getattr(app, "dashboard_nav_toggle", None)
    if toggle is not None:
        toggle.configure(font=("Malgun Gothic", 11 if short else 12, "bold"), width=3)
