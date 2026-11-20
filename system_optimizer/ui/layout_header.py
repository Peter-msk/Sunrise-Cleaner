from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import APP_NAME, APP_VERSION_DISPLAY, COLORS
from system_optimizer.core.workflow_profiles import PROFILE_NAMES
from system_optimizer.ui.accessibility import FONT_SCALE_VALUES
from system_optimizer.ui.localization import LANGUAGE_NAMES, display_language, normalize_language
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.utils.resources import build_icon_photo


_HEADER_SCOPE = StyleScope("MainHeader")
_HEADER_STYLES = {
    "title": _HEADER_SCOPE.name("Title", "TLabel"),
    "subtitle": _HEADER_SCOPE.name("Subtitle", "TLabel"),
    "version": _HEADER_SCOPE.name("Version", "TLabel"),
    "muted": _HEADER_SCOPE.name("Muted", "TLabel"),
}


def _apply_header_styles(app) -> None:
    style = ttk.Style(app)
    style.configure(_HEADER_STYLES["title"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 16, "bold"))
    style.configure(_HEADER_STYLES["subtitle"], background=COLORS["bg"], foreground=COLORS["subheader"], font=("Malgun Gothic", 9))
    style.configure(_HEADER_STYLES["version"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 9, "bold"))
    style.configure(_HEADER_STYLES["muted"], background=COLORS["bg"], foreground=COLORS["muted"], font=("Malgun Gothic", 8))


def _build_header_icon(app, parent: tk.Widget) -> None:
    try:
        icon = build_icon_photo()
        max_side = 48
        factor = max(
            (icon.width() + max_side - 1) // max_side,
            (icon.height() + max_side - 1) // max_side,
            1,
        )
        if factor > 1:
            icon = icon.subsample(factor, factor)
        app.header_icon = icon
        tk.Label(parent, image=app.header_icon, bg=COLORS["bg"], borderwidth=0).pack(
            side="left", padx=(0, 9)
        )
    except Exception:
        pass


def build_header(app, parent: tk.Widget) -> None:
    register_style_owner(app, "main-header", lambda: _apply_header_styles(app))
    header = ttk.Frame(parent)
    header.pack(fill="x", pady=(0, 6))

    brand = ttk.Frame(header)
    brand.pack(side="left", fill="x", expand=True)
    _build_header_icon(app, brand)

    text = ttk.Frame(brand)
    text.pack(side="left", fill="x", expand=True, anchor="center")
    ttk.Label(text, text=APP_NAME, style=_HEADER_STYLES["title"]).pack(anchor="w")
    ttk.Label(
        text,
        text="검색 → 검토 → 승인 후 삭제",
        style=_HEADER_STYLES["subtitle"],
    ).pack(anchor="w", pady=(2, 0))

    controls = ttk.Frame(header)
    controls.pack(side="right", anchor="n")

    version = ttk.Frame(controls)
    version.pack(anchor="e")
    ttk.Label(version, text=f"v{APP_VERSION_DISPLAY}", style=_HEADER_STYLES["version"]).pack(side="left")

    selectors = ttk.Frame(controls)
    selectors.pack(anchor="e", pady=(4, 0))
    ttk.Label(selectors, text="프로파일", style=_HEADER_STYLES["muted"]).pack(side="left", padx=(0, 4))
    app.profile_combo = ttk.Combobox(selectors, textvariable=app.profile_var, values=PROFILE_NAMES, state="readonly", width=10)
    app.profile_combo.pack(side="left", padx=(0, 8))
    ttk.Label(selectors, text="배율", style=_HEADER_STYLES["muted"]).pack(side="left", padx=(0, 4))
    app.font_scale_combo = ttk.Combobox(selectors, textvariable=app.font_scale_var, values=FONT_SCALE_VALUES, state="readonly", width=6)
    app.font_scale_combo.pack(side="left")
    ttk.Label(selectors, text="언어", style=_HEADER_STYLES["muted"]).pack(side="left", padx=(8, 4))
    app.language_display_var = tk.StringVar(value=display_language(app.language_var.get()))
    app.language_combo = ttk.Combobox(
        selectors,
        textvariable=app.language_display_var,
        values=LANGUAGE_NAMES,
        state="readonly",
        width=9,
    )
    app.language_combo.pack(side="left", padx=(0, 6))
    app.language_combo.bind(
        "<<ComboboxSelected>>",
        lambda _event: app.language_var.set(normalize_language(app.language_display_var.get())),
    )
    app.language_var.trace_add("write", lambda *_args: app.language_display_var.set(display_language(app.language_var.get())))
