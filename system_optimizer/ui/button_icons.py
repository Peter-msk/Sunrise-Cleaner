from __future__ import annotations

import tkinter as tk
from typing import Dict, Mapping

from system_optimizer.utils.filesystem import safe_exists
from system_optimizer.utils.resources import resource_path

BUTTON_ICON_FILES: Mapping[str, str] = {
    "start": "start.png",
    "stop": "stop.png",
    "help": "help.png",
    "deleted_results": "deleted_results.png",
    "log_folder": "log_folder.png",
    "security": "security.png",
    "update": "update.png",
    "notice": "help.png",
    "report_save": "report_save.png",
}


def _button_icon_candidates(filename: str) -> list[str]:
    return [
        resource_path("assets", "button_icons", filename),
        resource_path("system_optimizer", "assets", "button_icons", filename),
    ]


def load_button_icons(owner: object) -> Dict[str, tk.PhotoImage]:
    """
    기능 버튼 전용 아이콘을 로드한다.

    Tkinter PhotoImage는 참조가 끊기면 UI에서 사라질 수 있으므로,
    owner._button_icon_refs에 반드시 보관한다. 아이콘 파일이 없더라도
    버튼 텍스트만 표시되도록 조용히 fallback한다.
    """
    icons: Dict[str, tk.PhotoImage] = {}
    for key, filename in BUTTON_ICON_FILES.items():
        for candidate in _button_icon_candidates(filename):
            if not safe_exists(candidate):
                continue
            try:
                icons[key] = tk.PhotoImage(file=candidate)
                break
            except Exception:
                continue

    setattr(owner, "_button_icon_refs", icons)
    return icons


def button_icon_kwargs(icons: Mapping[str, tk.PhotoImage], key: str) -> dict[str, object]:
    icon = icons.get(key)
    if icon is None:
        return {}
    return {"image": icon, "compound": "left"}
