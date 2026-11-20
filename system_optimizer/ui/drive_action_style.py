from __future__ import annotations

import tkinter as tk

from system_optimizer.config import COLORS

# v3.7.6 drive-analysis feature family uses the existing Sunrise Cleaner
# operational-dashboard palette.  These values intentionally mirror the
# current Home/Drive tool-button contract; they are not a new color system.
ACTION_SURFACE_BG = "#FAFCFE"
ACTION_CARD_BG = "#F7FBFF"
ACTION_BUTTON_BG = "#EEF7FF"
ACTION_BUTTON_ACTIVE_BG = "#DDEEFF"
ACTION_BUTTON_BORDER = "#C8DFF3"


def make_drive_action_button(
    parent: tk.Misc,
    *,
    text: str,
    command,
    font_size: int = 9,
    bold: bool = True,
    padx: int = 9,
    pady: int = 5,
    state: str = "normal",
) -> tk.Button:
    """Create a feature-local button aligned with Cleaner Home/Drive colors."""
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=ACTION_BUTTON_BG,
        fg=COLORS["header"],
        activebackground=ACTION_BUTTON_ACTIVE_BG,
        activeforeground=COLORS["primary_dark"],
        disabledforeground=COLORS["muted"],
        relief="flat",
        bd=0,
        highlightthickness=1,
        highlightbackground=ACTION_BUTTON_BORDER,
        highlightcolor=ACTION_BUTTON_BORDER,
        font=("Malgun Gothic", font_size, "bold" if bold else "normal"),
        padx=padx,
        pady=pady,
        cursor="hand2",
        state=state,
    )
