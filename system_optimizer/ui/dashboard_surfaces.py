from __future__ import annotations

import tkinter as tk

# CLEANER-v3.7.0-CURRENT structural surface primitive.
# The shell owns a one-pixel border plus a two-pixel lower/right visual shadow.
# It intentionally does not own per-card padding, typography or geometry.
CARD_BORDER = "#CFDCE8"
CARD_SHADOW = "#E5EDF4"


def make_surface(parent: tk.Widget, *, bg: str = "#FFFFFF", shadow: bool = True) -> tuple[tk.Frame, tk.Frame]:
    shell = tk.Frame(parent, bg=CARD_SHADOW if shadow else CARD_BORDER, bd=0, highlightthickness=0)
    border = tk.Frame(shell, bg=CARD_BORDER, bd=0, highlightthickness=0)
    border.pack(
        fill="both",
        expand=True,
        padx=(0, 2) if shadow else 0,
        pady=(0, 2) if shadow else 0,
    )
    inner = tk.Frame(border, bg=bg, bd=0, highlightthickness=0)
    inner.pack(fill="both", expand=True, padx=1, pady=1)
    shell.sunrise_border = border  # type: ignore[attr-defined]
    shell.sunrise_inner = inner  # type: ignore[attr-defined]
    return shell, inner
