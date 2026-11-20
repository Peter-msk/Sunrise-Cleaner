from __future__ import annotations

from pathlib import Path
from typing import Dict

from PIL import Image, ImageTk

from system_optimizer.utils.resources import resource_path

ICON_FAMILY_ID = "SUNRISE-CLEANER-DASHBOARD-SOLID-1.0"
ICON_ROOT = ("assets", "ui_icons_v370")


def _candidate(name: str) -> Path:
    return Path(resource_path(*ICON_ROOT, f"{name}.png"))


def get_icon(owner: object, name: str, size: int) -> ImageTk.PhotoImage | None:
    cache: Dict[tuple[str, int], ImageTk.PhotoImage] = getattr(owner, "_dashboard_icon_refs", {})
    key = (name, int(size))
    cached = cache.get(key)
    if cached is not None:
        return cached
    path = _candidate(name)
    if not path.is_file():
        return None
    try:
        with Image.open(path) as src:
            image = src.convert("RGBA").resize((int(size), int(size)), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(image)
    except Exception:
        return None
    cache[key] = photo
    setattr(owner, "_dashboard_icon_refs", cache)
    return photo


def icon_button_kwargs(owner: object, name: str, size: int) -> dict[str, object]:
    icon = get_icon(owner, name, size)
    if icon is None:
        return {}
    return {"image": icon, "compound": "left"}


def get_header_banner(owner: object) -> ImageTk.PhotoImage | None:
    current = getattr(owner, "_dashboard_header_banner_ref", None)
    if current is not None:
        return current
    path = Path(resource_path(*ICON_ROOT, "header_banner.png"))
    if not path.is_file():
        return None
    try:
        with Image.open(path) as src:
            image = src.convert("RGBA")
        photo = ImageTk.PhotoImage(image)
    except Exception:
        return None
    setattr(owner, "_dashboard_header_banner_ref", photo)
    return photo
