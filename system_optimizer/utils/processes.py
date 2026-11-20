from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from typing import Set

from system_optimizer.config import PROCESS_SNAPSHOT_CACHE_SECONDS, PROCESS_SNAPSHOT_TIMEOUT_SECONDS
from system_optimizer.utils.platform import is_windows

GENERIC_PROCESS_TOKENS = {
    "exe", "dll", "tmp", "temp", "log", "cache", "data", "local", "appdata",
    "users", "windows", "microsoft", "service", "worker", "default", "profile",
}

_CACHE_LOCK = threading.Lock()
_CACHE_TOKENS: Set[str] = set()
_CACHE_AT = 0.0


def _tokens_from_image_name(image_name: str) -> Set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(image_name or "").lower())
        if len(token) >= 3 and token not in GENERIC_PROCESS_TOKENS
    }


def _toolhelp_process_tokens() -> Set[str]:
    """Enumerate process image names with Toolhelp32 instead of spawning tasklist.

    On Windows this avoids the visible multi-second pause that can occur before
    the first deletion candidate when tasklist initializes WMI/console output.
    """
    if os.name != "nt":
        return set()

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    MAX_PATH = 260

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * MAX_PATH),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_snapshot = kernel32.CreateToolhelp32Snapshot
    create_snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    create_snapshot.restype = wintypes.HANDLE
    process_first = kernel32.Process32FirstW
    process_first.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    process_first.restype = wintypes.BOOL
    process_next = kernel32.Process32NextW
    process_next.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    process_next.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    snapshot = create_snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot in (None, 0, INVALID_HANDLE_VALUE):
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")

    tokens: Set[str] = set()
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not process_first(snapshot, ctypes.byref(entry)):
            raise OSError(ctypes.get_last_error(), "Process32FirstW failed")
        while True:
            tokens.update(_tokens_from_image_name(entry.szExeFile))
            if not process_next(snapshot, ctypes.byref(entry)):
                break
    finally:
        close_handle(snapshot)
    return tokens


def _tasklist_process_tokens() -> Set[str]:
    tokens: Set[str] = set()
    result = subprocess.run(
        ["tasklist", "/fo", "csv", "/nh"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        timeout=max(1.0, float(PROCESS_SNAPSHOT_TIMEOUT_SECONDS)),
        check=False,
        shell=False,
    )
    for line in result.stdout.splitlines():
        line = line.strip().strip('"')
        if not line:
            continue
        image_name = line.split('\",\"')[0].strip('"')
        tokens.update(_tokens_from_image_name(image_name))
    return tokens


def get_running_process_tokens(*, force_refresh: bool = False) -> Set[str]:
    """Return meaningful process-name tokens using a short-lived safe cache."""
    global _CACHE_AT, _CACHE_TOKENS
    if not is_windows():
        return set()

    now = time.monotonic()
    with _CACHE_LOCK:
        if not force_refresh and _CACHE_TOKENS and now - _CACHE_AT <= max(0.0, float(PROCESS_SNAPSHOT_CACHE_SECONDS)):
            return set(_CACHE_TOKENS)

    tokens: Set[str] = set()
    try:
        tokens = _toolhelp_process_tokens()
    except Exception:
        try:
            tokens = _tasklist_process_tokens()
        except Exception:
            tokens = set()

    with _CACHE_LOCK:
        if tokens:
            _CACHE_TOKENS = set(tokens)
            _CACHE_AT = time.monotonic()
            return set(tokens)
        # A transient enumeration failure should not discard the last known safe
        # snapshot; stale tokens are conservative because they only cause skips.
        return set(_CACHE_TOKENS)


def name_to_tokens(value: str) -> Set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", value.lower())
        if len(token) >= 3 and token not in GENERIC_PROCESS_TOKENS
    }
