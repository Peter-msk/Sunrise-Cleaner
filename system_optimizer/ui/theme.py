from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS

DEFAULT_COLORS = dict(COLORS)

# Compatibility map for callers that still ask for a progress state by name.
# Detailed colors are owned by layout_progress per progress-card kind.
PROGRESS_STYLES = {state: "TProgressbar" for state in ("idle", "run", "done", "warn")}


def apply_app_styles(window) -> None:
    """Apply Sunrise foundation defaults only.

    Detailed menu/card geometry and component styling stay with their local
    owners.  The retired high-contrast override is intentionally absent: the
    product now has one normal Sunrise visual contract plus font scaling.
    """
    style = ttk.Style(window)
    theme_name = "clam" if "clam" in style.theme_names() else "vista" if "vista" in style.theme_names() else None
    if theme_name and getattr(window, "_sunrise_ttk_theme_name", None) != theme_name:
        style.theme_use(theme_name)
        try:
            window._sunrise_ttk_theme_name = theme_name
        except (AttributeError, TypeError):
            pass
    style.configure("TFrame", background=COLORS["bg"])
    style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Malgun Gothic", 10))
    style.configure("TCheckbutton", background=COLORS["surface"], foreground=COLORS["text"], font=("Malgun Gothic", 10))
    style.map("TCheckbutton", background=[("active", COLORS["surface"]), ("disabled", COLORS["surface"])])
    style.configure(
        "TButton",
        font=("Malgun Gothic", 10, "bold"),
        padding=(11, 7),
        background="#F7FBFF",
        foreground=COLORS["header"],
        borderwidth=1,
        relief="flat",
        focusthickness=0,
        focuscolor=COLORS["surface"],
    )
    style.map(
        "TButton",
        background=[("disabled", "#EEF3F8"), ("pressed", "#D9EAFE"), ("active", "#EAF4FF")],
        foreground=[("disabled", COLORS["muted"]), ("pressed", COLORS["primary_dark"]), ("active", COLORS["primary_dark"])],
        bordercolor=[("disabled", "#D8E1EA"), ("pressed", "#8CB8E5"), ("active", "#B7D3EE")],
        lightcolor=[("pressed", "#D9EAFE"), ("active", "#F7FBFF")],
        darkcolor=[("pressed", "#A7C9EC"), ("active", "#C6DBF0")],
    )
    style.configure(
        "Primary.TButton",
        font=("Malgun Gothic", 10, "bold"),
        padding=(13, 8),
        background=COLORS["primary"],
        foreground="#FFFFFF",
        borderwidth=0,
        relief="flat",
        focusthickness=0,
        focuscolor=COLORS["primary"],
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", "#B9D5F2"), ("pressed", COLORS["primary_dark"]), ("active", "#3790EA")],
        foreground=[("disabled", "#F3F7FB"), ("pressed", "#FFFFFF"), ("active", "#FFFFFF")],
        bordercolor=[("disabled", "#B9D5F2"), ("pressed", COLORS["primary_dark"]), ("active", "#3790EA")],
        lightcolor=[("pressed", COLORS["primary_dark"]), ("active", "#4AA0F3")],
        darkcolor=[("pressed", COLORS["primary_dark"]), ("active", COLORS["primary"])],
    )
    style.configure("TEntry", fieldbackground=COLORS["surface"], foreground=COLORS["text"])
    style.configure("TCombobox", fieldbackground=COLORS["surface"], foreground=COLORS["text"])
    style.configure("Treeview", background=COLORS["surface"], fieldbackground=COLORS["surface"], foreground=COLORS["text"], rowheight=30, font=("Malgun Gothic", 10))
    style.configure("Treeview.Heading", font=("Malgun Gothic", 10, "bold"), padding=(8, 7))
    style.configure("TProgressbar", troughcolor=COLORS["panel"], background=COLORS["primary"], bordercolor=COLORS["primary"], thickness=14)


def set_progress_style(widget: ttk.Progressbar, state: str) -> None:
    local_styles = getattr(widget, "sunrise_style_by_state", None)
    if isinstance(local_styles, dict):
        style_name = local_styles.get(state) or local_styles.get("run")
    else:
        style_name = None
    target = style_name or "TProgressbar"
    try:
        if widget.cget("style") == target:
            return
    except (tk.TclError, TypeError):
        pass
    widget.configure(style=target)
