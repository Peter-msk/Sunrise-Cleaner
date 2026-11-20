from __future__ import annotations

import ctypes
import os


def is_windows() -> bool:
    return os.name == "nt"


def is_admin() -> bool:
    if not is_windows():
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def describe_run_mode() -> str:
    if not is_windows():
        return "지원되지 않는 OS"
    return "Windows 관리자 권한" if is_admin() else "Windows 표준 사용자 권한"


def show_fatal_error(title: str, message: str) -> None:
    try:
        root = tk.Tk()
        root.withdraw()
        mb.showerror(title, message)
        root.destroy()
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    except Exception:
        pass
