from __future__ import annotations

import tkinter as tk
import tkinter.scrolledtext as scrolledtext

from system_optimizer.ui.candidate_dialog import SelectableCandidatesDialog
from system_optimizer.ui.popup_chrome import create_popup_window

__all__ = ["SelectableCandidatesDialog", "show_text_window"]


def show_text_window(master: tk.Misc, title: str, text: str) -> tk.Toplevel:
    win, body = create_popup_window(master, title, width=860, height=560, min_width=620, min_height=380)
    box = scrolledtext.ScrolledText(
        body,
        font=("Malgun Gothic", 10),
        wrap="word",
        relief="flat",
        bd=0,
        padx=14,
        pady=12,
        background="white",
    )
    box.pack(fill="both", expand=True, padx=8, pady=8)
    box.insert("1.0", text)
    box.configure(state="disabled")
    return win
