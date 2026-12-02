from __future__ import annotations

import ctypes
import platform
import threading
import time
from ctypes import Structure, c_wchar, sizeof
from ctypes import wintypes


NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001
IDI_INFORMATION = 32516
WM_APP = 0x8000


class NOTIFYICONDATAW(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", c_wchar * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
    ]


def _truncate(value: str, limit: int) -> str:
    value = str(value or "")
    return value if len(value) < limit else value[: max(0, limit - 1)]


def show_windows_notification(title: str, message: str, hwnd: int | None = None, timeout_seconds: int = 10) -> bool:
    """
    외부 패키지, PowerShell, Registry 쓰기 없이 Windows Shell 알림을 표시한다.
    Windows가 아니거나 Shell 알림 실패 시 False를 반환한다.
    """
    if platform.system().lower() != "windows":
        return False
    try:
        shell32 = ctypes.windll.shell32
        user32 = ctypes.windll.user32
        h_wnd = wintypes.HWND(hwnd or user32.GetForegroundWindow())
        h_icon = user32.LoadIconW(None, IDI_INFORMATION)
        data = NOTIFYICONDATAW()
        data.cbSize = sizeof(NOTIFYICONDATAW)
        data.hWnd = h_wnd
        data.uID = 25504
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_INFO
        data.uCallbackMessage = WM_APP + 255
        data.hIcon = h_icon
        data.szTip = _truncate(title, 128)
        data.szInfo = _truncate(message, 256)
        data.uTimeoutOrVersion = max(1, timeout_seconds) * 1000
        data.szInfoTitle = _truncate(title, 64)
        data.dwInfoFlags = NIIF_INFO

        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data))
        ok = bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data)))

        def _cleanup() -> None:
            time.sleep(max(2, timeout_seconds))
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
            except Exception:
                pass

        threading.Thread(target=_cleanup, name="SunriseNotificationCleanup", daemon=True).start()
        return ok
    except Exception:
        return False
