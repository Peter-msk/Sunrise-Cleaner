from __future__ import annotations

import tkinter as tk

from system_optimizer.config import COLORS
from system_optimizer.ui.current_ui_contract import SECTION_TITLE_PANEL_GAP


def build_section_frame(
    parent: tk.Widget,
    *,
    title: str,
    padding: tuple[int, int] = (8, 7),
    body_bg: str | None = None,
) -> tuple[tk.Frame, tk.Frame]:
    """Create a clean titled surface with a subtle bordered body."""
    outer = tk.Frame(parent, bg=COLORS["bg"], bd=0, highlightthickness=0)
    title_label = tk.Label(
        outer,
        text=title,
        bg=COLORS["bg"],
        fg=COLORS["header"],
        font=("Malgun Gothic", 10, "bold"),
        anchor="w",
        padx=2,
        pady=0,
    )
    # Let Tk derive label height from the current font metrics. Extra external
    # padding supplies breathing room without imposing a clipping-prone height.
    title_label.pack(fill="x", pady=(2, SECTION_TITLE_PANEL_GAP))

    # Own the border as a physical 1px ring. Tk highlight borders can be
    # visually covered by a child surface on Windows at fractional DPI, which
    # makes the lower edge look open even when geometry is technically valid.
    panel = tk.Frame(outer, bg=COLORS["border"], bd=0, highlightthickness=0)
    panel.pack(fill="both", expand=True)
    panel_surface = tk.Frame(panel, bg=COLORS["surface"], bd=0, highlightthickness=0)
    panel_surface.pack(fill="both", expand=True, padx=1, pady=1)
    body = tk.Frame(panel_surface, bg=body_bg or COLORS["surface"], bd=0, highlightthickness=0)
    body.pack(fill="both", expand=True, padx=padding[0], pady=padding[1])

    outer.panel = panel  # type: ignore[attr-defined]
    outer.panel_surface = panel_surface  # type: ignore[attr-defined]
    outer.body = body  # type: ignore[attr-defined]
    outer.title_label = title_label  # type: ignore[attr-defined]
    return outer, body
