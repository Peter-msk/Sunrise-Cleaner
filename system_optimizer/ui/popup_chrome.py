from __future__ import annotations

import os
import tkinter as tk

from system_optimizer.config import COLORS
from system_optimizer.utils.resources import try_apply_window_icon

POPUP_BG = "#F3F7FB"
POPUP_HEADER_BG = "#F7FBFF"
POPUP_BORDER = "#D6E2EE"


def bind_escape_to_close(window: tk.Misc, close_callback=None) -> None:
    """Bind Esc to close the popup while keeping feature-specific WM handlers.

    If ``close_callback`` is omitted, ``window.destroy`` is used. Widgets such
    as modal dialogs may pass a custom close routine that releases grabs or
    persists data before closing.
    """
    callback = close_callback or getattr(window, "destroy", None)
    if callback is None:
        return

    def _close(_event=None):
        try:
            callback()
        except tk.TclError:
            return "break"
        return "break"

    try:
        window.bind("<Escape>", _close, add="+")
    except (tk.TclError, AttributeError):
        return



def apply_build_test_window_visibility(window: tk.Misc, owner: tk.Misc | None = None) -> None:
    """Keep build-time Tk windows fully realized but invisible to the user."""
    if os.environ.get("SUNRISE_HIDE_TEST_WINDOWS") != "1":
        return
    try:
        window.attributes("-alpha", 0.0)
    except (tk.TclError, AttributeError):
        pass
    try:
        anchor = owner.winfo_toplevel() if owner is not None else window.winfo_toplevel()
        x = int(anchor.winfo_rootx()) + max(int(anchor.winfo_width()), 1200) + 160
        y = int(anchor.winfo_rooty()) + 24
        width = max(1, int(window.winfo_width() or window.winfo_reqwidth() or 1))
        height = max(1, int(window.winfo_height() or window.winfo_reqheight() or 1))
        window.geometry(f"{width}x{height}+{x}+{y}")
    except Exception:
        pass


def create_popup_window(
    master: tk.Misc,
    title: str,
    *,
    width: int = 880,
    height: int = 580,
    min_width: int = 640,
    min_height: int = 420,
) -> tuple[tk.Toplevel, tk.Frame]:
    """Create a work-area-aware v3.7 popup shell and return ``(window, body)``.

    The shell owns geometry, icon, header and outer surface. Feature dialogs own
    only their body content so local changes do not leak into unrelated popups.
    """
    win = tk.Toplevel(master)
    win.title(title)
    win.configure(bg=POPUP_BG)
    try_apply_window_icon(win)

    try:
        owner = master.winfo_toplevel()
        if hasattr(owner, "_screen_work_area"):
            x0, y0, work_w, work_h = owner._screen_work_area()
        else:
            x0, y0, work_w, work_h = 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()
        actual_w = min(int(width), max(int(min_width), int(work_w) - 48))
        actual_h = min(int(height), max(int(min_height), int(work_h) - 48))
        x = int(x0) + max(0, (int(work_w) - actual_w) // 2)
        y = int(y0) + max(0, (int(work_h) - actual_h) // 2)
        win.geometry(f"{actual_w}x{actual_h}+{x}+{y}")
        win.minsize(min(int(min_width), actual_w), min(int(min_height), actual_h))
    except Exception:
        win.geometry(f"{width}x{height}")
        win.minsize(min_width, min_height)

    shell = tk.Frame(win, bg=POPUP_BORDER, bd=0, highlightthickness=0)
    shell.pack(fill="both", expand=True, padx=10, pady=10)
    surface = tk.Frame(shell, bg="white", bd=0, highlightthickness=0)
    surface.pack(fill="both", expand=True, padx=1, pady=1)

    header = tk.Frame(surface, bg=POPUP_HEADER_BG, height=54, bd=0, highlightthickness=0)
    header.pack(fill="x")
    header.pack_propagate(False)
    tk.Label(
        header,
        text=title,
        bg=POPUP_HEADER_BG,
        fg=COLORS["header"],
        font=("Malgun Gothic", 13, "bold"),
        anchor="w",
    ).pack(side="left", fill="x", expand=True, padx=(14, 8))
    tk.Button(
        header,
        text="닫기",
        command=win.destroy,
        bg=POPUP_HEADER_BG,
        fg=COLORS["text"],
        activebackground="#EAF3FB",
        relief="flat",
        bd=0,
        padx=12,
        pady=7,
        font=("Malgun Gothic", 9, "bold"),
        cursor="hand2",
    ).pack(side="right", padx=(4, 10))

    body = tk.Frame(surface, bg="white", bd=0, highlightthickness=0)
    body.pack(fill="both", expand=True)
    bind_escape_to_close(win)
    apply_build_test_window_visibility(win, master)
    return win, body
