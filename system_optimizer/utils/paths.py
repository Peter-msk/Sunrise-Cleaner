from __future__ import annotations

import os
import webbrowser
from datetime import datetime

from system_optimizer.config import APP_NAME
from system_optimizer.utils.group_paths import local_product_data_root
from system_optimizer.utils.platform import show_fatal_error


def get_desktop_path() -> str:
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    return desktop if os.path.isdir(desktop) else os.path.expanduser("~")


def _managed_data_subdir(name: str) -> str:
    path = local_product_data_root() / name
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Sunrise Group 사용자 데이터 폴더를 만들 수 없습니다: {path}") from exc
    return str(path)


def get_app_state_dir() -> str:
    return _managed_data_subdir("state")


def get_update_state_path() -> str:
    return os.path.join(get_app_state_dir(), "update_notice_state.json")


def get_app_update_dir() -> str:
    return _managed_data_subdir("updates")


def get_app_log_dir() -> str:
    return _managed_data_subdir("logs")


def write_crash_log(content: str) -> str:
    log_dir = get_app_log_dir()
    crash_path = os.path.join(log_dir, "Sunrise_Cleaner_crash_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".log")
    with open(crash_path, "w", encoding="utf-8") as f:
        f.write(content)
    return crash_path


def open_folder(path: str) -> None:
    try:
        if hasattr(os, "startfile"):
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            show_fatal_error(APP_NAME, path)
    except Exception:
        show_fatal_error(APP_NAME, path)


def open_web_url(url: str) -> bool:
    low = (url or "").strip().lower()
    if not low.startswith("https://"):
        show_fatal_error(APP_NAME, "보안 정책상 HTTPS 업데이트 링크만 열 수 있습니다.")
        return False
    try:
        return bool(webbrowser.open(url))
    except Exception:
        show_fatal_error(APP_NAME, url)
        return False


def reveal_in_explorer(path: str) -> bool:
    """Reveal a file in Windows Explorer without invoking a command shell or elevation."""
    target = os.path.abspath(str(path or ""))
    if not target:
        return False
    try:
        if os.name == "nt":
            import subprocess
            if os.path.isdir(target):
                subprocess.Popen(["explorer.exe", target], shell=False, close_fds=True)
            else:
                subprocess.Popen(["explorer.exe", "/select,", target], shell=False, close_fds=True)
            return True
        if os.path.isdir(target):
            open_folder(target)
            return True
    except Exception:
        return False
    return False


def open_path_with_default_app(path: str) -> bool:
    """Open an existing file/folder with the current user's default Windows association."""
    target = os.path.abspath(str(path or ""))
    if not target or not os.path.exists(target):
        return False
    try:
        if hasattr(os, "startfile"):
            os.startfile(target)  # type: ignore[attr-defined]
            return True
    except Exception:
        return False
    return False
