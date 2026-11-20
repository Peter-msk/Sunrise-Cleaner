from __future__ import annotations

import os
import sys
import tkinter as tk
from pathlib import Path
from typing import Iterable, Optional

from system_optimizer.config import EMBEDDED_APP_ICON_PNG_BASE64, ICON_ICO_CANDIDATES, ICON_PNG_CANDIDATES
from system_optimizer.utils.filesystem import safe_exists


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resource_path(*parts: str) -> str:
    relative = os.path.join(*parts)
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return str(Path(getattr(sys, "_MEIPASS")) / relative)
    return str(app_base_dir() / relative)


def first_existing_resource(candidates: Iterable[str]) -> Optional[str]:
    for candidate in candidates:
        path = resource_path(candidate)
        if safe_exists(path):
            return path
    return None


def build_icon_photo() -> tk.PhotoImage:
    png_path = first_existing_resource(ICON_PNG_CANDIDATES)
    if png_path:
        try:
            return tk.PhotoImage(file=png_path)
        except Exception:
            pass
    return tk.PhotoImage(data=EMBEDDED_APP_ICON_PNG_BASE64)


def try_apply_window_icon(window: tk.Tk) -> None:
    try:
        icon = build_icon_photo()
        window.iconphoto(True, icon)
        window._icon_ref = icon  # type: ignore[attr-defined]
    except Exception:
        pass
    ico_path = first_existing_resource(ICON_ICO_CANDIDATES)
    if ico_path:
        try:
            window.iconbitmap(ico_path)
        except Exception:
            pass
