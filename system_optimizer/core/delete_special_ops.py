from __future__ import annotations

import ctypes
from dataclasses import dataclass
import os
import re
import subprocess
import threading
import time
from typing import Callable, Optional

from system_optimizer.config import SPECIAL_OPERATION_HEARTBEAT_SECONDS
from system_optimizer.utils.filesystem import format_size

DeleteCB = Callable[[int, int, str], None]


# SHEmptyRecycleBin flags.  We deliberately suppress the native confirmation,
# progress UI and completion sound because Sunrise Cleaner already owns the
# explicit approval/progress/result surfaces.
_SHERB_NOCONFIRMATION = 0x00000001
_SHERB_NOPROGRESSUI = 0x00000002
_SHERB_NOSOUND = 0x00000004
_RECYCLE_FLAGS = _SHERB_NOCONFIRMATION | _SHERB_NOPROGRESSUI | _SHERB_NOSOUND


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("i64Size", ctypes.c_longlong),
        ("i64NumItems", ctypes.c_longlong),
    ]


@dataclass(frozen=True)
class RecycleBinInfo:
    drive: str
    root: str
    size_bytes: int = 0
    item_count: int = 0

    @property
    def empty(self) -> bool:
        return self.item_count <= 0 and self.size_bytes <= 0


def normalize_recycle_drive(value: str | None = None) -> str:
    """Return a safe drive designator (``C:``) for recycle-bin API calls.

    Passing ``NULL`` to SHEmptyRecycleBin would empty *all* drives.  Sunrise
    Cleaner never does that: an absent/invalid drive falls back to the system
    drive so the operation remains explicitly scoped.
    """
    raw = str(value or os.environ.get("SystemDrive") or "C:").strip().replace("/", "\\")
    match = re.match(r"^([A-Za-z])(?::|\\|$)", raw)
    return (match.group(1).upper() + ":") if match else (str(os.environ.get("SystemDrive") or "C:")[:1].upper() + ":")


def recycle_drive_root(value: str | None = None) -> str:
    return normalize_recycle_drive(value) + "\\"


def query_recycle_bin(value: str | None = None) -> tuple[bool, RecycleBinInfo, str]:
    """Read one drive's current-user recycle-bin item count and size.

    The query is non-destructive and is used both to avoid unnecessary empty
    calls and to show a meaningful size in the candidate UI.
    """
    drive = normalize_recycle_drive(value)
    root = recycle_drive_root(drive)
    empty_info = RecycleBinInfo(drive=drive, root=root)
    if os.name != "nt":
        return False, empty_info, "Windows 전용 휴지통 조회 기능입니다."
    try:
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        rc = ctypes.windll.shell32.SHQueryRecycleBinW(root, ctypes.byref(info))
        if int(rc) != 0:
            return False, empty_info, f"{drive} 휴지통 조회 실패: Windows API 코드 {rc}"
        result = RecycleBinInfo(
            drive=drive,
            root=root,
            size_bytes=max(0, int(info.i64Size)),
            item_count=max(0, int(info.i64NumItems)),
        )
        return True, result, f"{drive} 휴지통 {result.item_count:,}개 / {format_size(result.size_bytes)}"
    except Exception as exc:
        return False, empty_info, f"{drive} 휴지통 조회 실패: {exc}"


def empty_recycle_bin(value: str | None = None) -> tuple[bool, str]:
    """Empty only the explicitly resolved drive's recycle bin.

    This is the Windows Shell recycle-bin operation, not an Eraser/SDelete
    secure-overwrite pass.  Crucially, ``pszRootPath`` is never NULL so a
    C:-drive candidate cannot unexpectedly empty D:/E:/external-drive bins.
    """
    if os.name != "nt":
        return False, "Windows 전용 휴지통 정리 기능입니다."

    drive = normalize_recycle_drive(value)
    root = recycle_drive_root(drive)
    query_ok, before, query_message = query_recycle_bin(drive)
    if query_ok and before.empty:
        return True, f"{drive} 휴지통이 이미 비어 있어 작업을 건너뜀"

    try:
        rc = ctypes.windll.shell32.SHEmptyRecycleBinW(None, root, _RECYCLE_FLAGS)
        if int(rc) != 0:
            return False, f"{drive} 휴지통 비우기 실패: Windows API 코드 {rc}"

        if query_ok:
            after_ok, after, _after_message = query_recycle_bin(drive)
            if after_ok:
                removed_items = max(0, before.item_count - after.item_count)
                removed_bytes = max(0, before.size_bytes - after.size_bytes)
                return True, (
                    f"{drive} 휴지통 비우기 완료 · "
                    f"{removed_items:,}개 / {format_size(removed_bytes)} 처리"
                )
            return True, (
                f"{drive} 휴지통 비우기 완료 · "
                f"실행 전 {before.item_count:,}개 / {format_size(before.size_bytes)}"
            )
        return True, f"{drive} 휴지통 비우기 완료 · 사전 용량 조회 제한 ({query_message})"
    except Exception as exc:
        return False, f"{drive} 휴지통 비우기 실패: {exc}"


def flush_dns_cache() -> tuple[bool, str]:
    if os.name != "nt":
        return False, "Windows 전용 DNS 캐시 정리 기능입니다."
    try:
        completed = subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=10,
            check=False,
            shell=False,
        )
        text = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        if completed.returncode == 0:
            return True, "DNS 캐시 비우기 완료"
        return False, f"DNS 캐시 비우기 실패: {text or completed.returncode}"
    except Exception as exc:
        return False, f"DNS 캐시 비우기 실패: {exc}"


def run_special_operation_with_heartbeat(
    label: str,
    operation: Callable[[], tuple[bool, str]],
    *,
    item_index: int,
    item_total: int,
    progress_cb: Optional[DeleteCB] = None,
    cancel_token: Optional[threading.Event] = None,
) -> tuple[bool, str]:
    """Run a blocking Windows operation while keeping the UI responsive."""
    result: list[tuple[bool, str]] = []
    failure: list[BaseException] = []
    finished = threading.Event()

    def runner() -> None:
        try:
            result.append(operation())
        except BaseException as exc:  # defensive boundary around Windows APIs
            failure.append(exc)
        finally:
            finished.set()

    started = time.monotonic()
    thread = threading.Thread(target=runner, name=f"SunriseSpecial-{label}", daemon=True)
    thread.start()
    last_emit = -1.0
    while not finished.wait(timeout=0.20):
        elapsed = time.monotonic() - started
        if progress_cb and (
            last_emit < 0.0
            or elapsed - last_emit >= max(0.25, float(SPECIAL_OPERATION_HEARTBEAT_SECONDS))
        ):
            suffix = (
                " / 중지 요청 확인됨 - 현재 Windows 작업 완료 후 중단"
                if cancel_token and cancel_token.is_set()
                else ""
            )
            progress_cb(item_index, item_total, f"{label} 처리 중 · {elapsed:.1f}초{suffix}")
            last_emit = elapsed

    elapsed = time.monotonic() - started
    if progress_cb:
        progress_cb(item_index, item_total, f"{label} 처리 완료 · {elapsed:.1f}초")
    if failure:
        return False, f"{label} 처리 중 예외: {failure[0]}"
    if not result:
        return False, f"{label} 처리 결과를 확인할 수 없습니다."
    return result[0]
