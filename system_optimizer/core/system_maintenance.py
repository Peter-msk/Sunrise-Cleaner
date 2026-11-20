from __future__ import annotations

import base64
import ctypes
import os
import queue
import threading
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional
from urllib.parse import urlsplit
from ctypes import wintypes

from system_optimizer.config import (
    WINDOWS_UPDATE_CACHE_MIN_AGE_SECONDS,
    WINDOWS_UPDATE_DOWNLOAD_CACHE_REL,
    WINDOWS_UPDATE_SERVICES,
)
from system_optimizer.core.scanner import directory_size_fast
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import is_reparse_or_symlink, safe_exists, safe_realpath

_PRINT_QUEUE_SCAN_TIMEOUT_SECONDS = 25.0
_PRINT_QUEUE_SCAN_LOCK = threading.Lock()


def _windir() -> Optional[str]:
    value = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    if value and safe_exists(value):
        return value
    return None


def _too_new(path: str, min_age_seconds: int) -> bool:
    try:
        return (time.time() - os.path.getmtime(path)) < min_age_seconds
    except Exception:
        return False


def _candidate_size(path: str, cancel_token: threading.Event, max_depth: int = 3) -> int:
    try:
        if os.path.isdir(path):
            return directory_size_fast(path, cancel_token, max_depth=max_depth)
        return os.path.getsize(path)
    except Exception:
        return 0


@dataclass(frozen=True)
class PrintQueueScanResult:
    candidates: tuple[CleanupCandidate, ...]
    status: str
    summary: str
    detail: str = ""


class _SystemTime(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint16) for name in (
        "wYear", "wMonth", "wDayOfWeek", "wDay", "wHour", "wMinute", "wSecond", "wMilliseconds",
    )]


class _PrinterInfo4W(ctypes.Structure):
    _fields_ = [("pPrinterName", ctypes.c_void_p), ("pServerName", ctypes.c_void_p), ("Attributes", ctypes.c_uint32)]


class _JobInfo2W(ctypes.Structure):
    _fields_ = [
        ("JobId", ctypes.c_uint32),
        ("pPrinterName", ctypes.c_void_p),
        ("pMachineName", ctypes.c_void_p),
        ("pUserName", ctypes.c_void_p),
        ("pDocument", ctypes.c_void_p),
        ("pNotifyName", ctypes.c_void_p),
        ("pDatatype", ctypes.c_void_p),
        ("pPrintProcessor", ctypes.c_void_p),
        ("pParameters", ctypes.c_void_p),
        ("pDriverName", ctypes.c_void_p),
        ("pDevMode", ctypes.c_void_p),
        ("pStatus", ctypes.c_void_p),
        ("pSecurityDescriptor", ctypes.c_void_p),
        ("Status", ctypes.c_uint32),
        ("Priority", ctypes.c_uint32),
        ("Position", ctypes.c_uint32),
        ("StartTime", ctypes.c_uint32),
        ("UntilTime", ctypes.c_uint32),
        ("TotalPages", ctypes.c_uint32),
        ("Size", ctypes.c_uint32),
        ("Submitted", _SystemTime),
        ("Time", ctypes.c_uint32),
        ("PagesPrinted", ctypes.c_uint32),
    ]


class _PrintSpoolerError(OSError):
    def __init__(self, code: int, operation: str) -> None:
        self.winerror = int(code)
        self.operation = operation
        try:
            detail = ctypes.FormatError(int(code)).strip()
        except Exception:
            detail = f"Windows 오류 {code}"
        super().__init__(f"{operation}: {detail} (WinError {code})")


def _print_api():
    if os.name != "nt":
        raise OSError("Windows Print Spooler API는 Windows에서만 사용할 수 있습니다.")
    return ctypes.WinDLL("winspool.drv", use_last_error=True)


def _read_native_string(pointer: int | None) -> str:
    if not pointer:
        return ""
    try:
        return ctypes.wstring_at(pointer)
    except (ValueError, OSError):
        return ""


def _current_windows_user_name() -> str:
    """Return DOMAIN\\user for exact print-job owner checks; fail closed."""
    if os.name != "nt":
        return ""
    secur32 = ctypes.WinDLL("secur32.dll", use_last_error=True)
    get_name = secur32.GetUserNameExW
    get_name.argtypes = [ctypes.c_int, wintypes.LPWSTR, ctypes.POINTER(ctypes.c_uint32)]
    get_name.restype = wintypes.BOOL
    length = ctypes.c_uint32(0)
    get_name(2, None, ctypes.byref(length))  # NameSamCompatible
    if length.value < 2 or length.value > 1024:
        return ""
    buffer = ctypes.create_unicode_buffer(length.value)
    if not get_name(2, buffer, ctypes.byref(length)):
        return ""
    return buffer.value.strip()


def _enumerate_printer_names() -> list[str]:
    api = _print_api()
    enum_printers = api.EnumPrintersW
    enum_printers.argtypes = [ctypes.c_uint32, wintypes.LPWSTR, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
    enum_printers.restype = wintypes.BOOL
    needed = ctypes.c_uint32(0)
    returned = ctypes.c_uint32(0)
    flags = 0x00000002 | 0x00000004  # PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
    ok = enum_printers(flags, None, 4, None, 0, ctypes.byref(needed), ctypes.byref(returned))
    if ok and returned.value == 0:
        return []
    if needed.value <= 0:
        code = int(ctypes.get_last_error())
        if code in {0, 122}:
            return []
        raise _PrintSpoolerError(code, "프린터 목록 조회")
    if needed.value > 16 * 1024 * 1024:
        raise OSError("프린터 목록 응답이 허용 크기를 초과했습니다.")
    buffer = ctypes.create_string_buffer(needed.value)
    if not enum_printers(flags, None, 4, buffer, needed.value, ctypes.byref(needed), ctypes.byref(returned)):
        raise _PrintSpoolerError(int(ctypes.get_last_error()), "프린터 목록 조회")
    records = ctypes.cast(buffer, ctypes.POINTER(_PrinterInfo4W * returned.value)).contents
    names = [_read_native_string(row.pPrinterName) for row in records]
    return list(dict.fromkeys(name for name in names if name))


def _open_printer(printer_name: str):
    api = _print_api()
    open_printer = api.OpenPrinterW
    open_printer.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    open_printer.restype = wintypes.BOOL
    handle = wintypes.HANDLE()
    if not open_printer(printer_name, ctypes.byref(handle), None):
        raise _PrintSpoolerError(int(ctypes.get_last_error()), f"프린터 열기({printer_name})")
    return api, handle


def _enum_jobs_for_printer(printer_name: str) -> list[dict[str, object]]:
    api, handle = _open_printer(printer_name)
    try:
        enum_jobs = api.EnumJobsW
        enum_jobs.argtypes = [wintypes.HANDLE, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
        enum_jobs.restype = wintypes.BOOL
        needed = ctypes.c_uint32(0)
        returned = ctypes.c_uint32(0)
        ok = enum_jobs(handle, 0, 0xFFFFFFFF, 2, None, 0, ctypes.byref(needed), ctypes.byref(returned))
        if ok and returned.value == 0:
            return []
        if needed.value <= 0:
            code = int(ctypes.get_last_error())
            if code == 0:
                return []
            raise _PrintSpoolerError(code, f"인쇄 작업 조회({printer_name})")
        if needed.value > 32 * 1024 * 1024:
            raise OSError(f"{printer_name} 인쇄 대기열 응답이 허용 크기를 초과했습니다.")
        buffer = ctypes.create_string_buffer(needed.value)
        if not enum_jobs(handle, 0, 0xFFFFFFFF, 2, buffer, needed.value, ctypes.byref(needed), ctypes.byref(returned)):
            raise _PrintSpoolerError(int(ctypes.get_last_error()), f"인쇄 작업 조회({printer_name})")
        records = ctypes.cast(buffer, ctypes.POINTER(_JobInfo2W * returned.value)).contents
        return [
            {
                "PrinterName": _read_native_string(row.pPrinterName) or printer_name,
                "Id": int(row.JobId),
                "UserName": _read_native_string(row.pUserName),
                "DocumentName": _read_native_string(row.pDocument),
                "Size": int(row.Size),
            }
            for row in records
        ]
    finally:
        close_printer = api.ClosePrinter
        close_printer.argtypes = [wintypes.HANDLE]
        close_printer.restype = wintypes.BOOL
        close_printer(handle)


def _delete_print_job(printer_name: str, job_id: int) -> None:
    api, handle = _open_printer(printer_name)
    try:
        set_job = api.SetJobW
        set_job.argtypes = [wintypes.HANDLE, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        set_job.restype = wintypes.BOOL
        # JOB_CONTROL_DELETE removes this single job. Never use printer purge.
        if not set_job(handle, int(job_id), 0, None, 5):
            raise _PrintSpoolerError(int(ctypes.get_last_error()), f"인쇄 작업 삭제(#{job_id})")
    finally:
        close_printer = api.ClosePrinter
        close_printer.argtypes = [wintypes.HANDLE]
        close_printer.restype = wintypes.BOOL
        close_printer(handle)


def _printer_token(printer_name: str) -> str:
    return base64.urlsafe_b64encode(printer_name.encode("utf-8")).decode("ascii").rstrip("=")


def decode_current_user_print_job(candidate: CleanupCandidate) -> tuple[str, int] | None:
    """Validate the opaque identifier used for one current-user print job."""
    try:
        parsed = urlsplit(str(candidate.path))
        parts = [part for part in parsed.path.split("/") if part]
        if parsed.scheme != "sunrise-print-job" or parsed.netloc != "job" or len(parts) != 2:
            return None
        job_id = int(parts[0])
        token = parts[1]
        printer_name = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
        if job_id < 1 or not printer_name or len(printer_name) > 256 or "\x00" in printer_name:
            return None
        if printer_name != str(candidate.source or ""):
            return None
        return printer_name, job_id
    except (ValueError, UnicodeError, TypeError):
        return None


def _scan_current_user_print_jobs(cancel_token: threading.Event) -> PrintQueueScanResult:
    """List only current-user print jobs through Win32; do not touch services/files."""
    if os.name != "nt":
        return PrintQueueScanResult((), "unsupported", "인쇄 대기열 작업은 Windows에서만 조회할 수 있습니다.")
    if cancel_token.is_set():
        return PrintQueueScanResult((), "cancelled", "인쇄 대기열 조회가 취소되었습니다.")

    current_user = _current_windows_user_name()
    if not current_user:
        return PrintQueueScanResult((), "failed", "현재 Windows 사용자 이름을 안전하게 확인하지 못했습니다.")
    candidates: list[CleanupCandidate] = []
    errors: list[str] = []
    try:
        printer_names = _enumerate_printer_names()
    except _PrintSpoolerError as exc:
        code = int(getattr(exc, "winerror", 0) or 0)
        status = "permission_denied" if code in {5, 740} else "failed"
        return PrintQueueScanResult((), status, "프린터 목록을 조회하지 못했습니다.", str(exc))
    for printer_name in printer_names:
        if cancel_token.is_set():
            return PrintQueueScanResult(tuple(candidates), "cancelled", "인쇄 대기열 조회가 취소되었습니다.")
        try:
            jobs = _enum_jobs_for_printer(printer_name)
        except _PrintSpoolerError as exc:
            errors.append(str(exc))
            continue
        except OSError as exc:
            errors.append(str(exc))
            continue
        for row in jobs:
            if not str(row.get("UserName", "")).strip().casefold() == current_user.casefold():
                continue
            try:
                job_id = int(row.get("Id", 0) or 0)
                size = max(0, int(row.get("Size", 0) or 0))
            except (TypeError, ValueError):
                continue
            if job_id < 1:
                continue
            display_document = str(row.get("DocumentName", "인쇄 문서")).replace("\r", " ").replace("\n", " ")[:100]
            candidates.append(CleanupCandidate(
                category="내 인쇄 대기열 작업",
                path=f"sunrise-print-job://job/{job_id}/{_printer_token(printer_name)}",
                size=size,
                reason=f"현재 사용자 소유 인쇄 작업 #{job_id}",
                source=printer_name,
                selected_by_default=False,
                deletion_scope="print_job_user",
                warning="선택한 현재 사용자 인쇄 작업만 취소합니다. 다른 사용자 작업·스풀 파일·프린터 설정은 변경하지 않습니다.",
                size_scan_status="known",
                display_path=f"{printer_name} · 작업 #{job_id} · {display_document}",
            ))

    status = "permission_denied" if any("WinError 5" in error or "WinError 740" in error for error in errors) else "failed" if errors else "completed"
    detail = "\n".join(errors[:12])
    return PrintQueueScanResult(
        tuple(candidates),
        status,
        f"현재 사용자 인쇄 작업 {len(candidates)}개를 찾았습니다. 선택한 작업만 실행 단계에서 삭제합니다." if not errors else f"현재 사용자 인쇄 작업 {len(candidates)}개를 찾았고 일부 프린터 큐 조회에 실패했습니다.",
        detail,
    )


def scan_current_user_print_jobs(cancel_token: threading.Event) -> PrintQueueScanResult:
    """Bound the optional spooler scan so unreachable printers cannot stall workflow."""
    if not _PRINT_QUEUE_SCAN_LOCK.acquire(blocking=False):
        return PrintQueueScanResult((), "timeout", "앞선 인쇄 대기열 조회가 아직 응답하지 않아 새 조회를 시작하지 않았습니다.")
    result_queue: queue.Queue[PrintQueueScanResult | None] = queue.Queue(maxsize=1)

    def collect() -> None:
        try:
            result_queue.put(_scan_current_user_print_jobs(cancel_token))
        except Exception as exc:
            result_queue.put(PrintQueueScanResult((), "failed", "인쇄 대기열을 조회하지 못했습니다.", str(exc)))
        finally:
            _PRINT_QUEUE_SCAN_LOCK.release()

    threading.Thread(target=collect, name="SunrisePrintQueueScan", daemon=True).start()
    deadline = time.monotonic() + _PRINT_QUEUE_SCAN_TIMEOUT_SECONDS
    while True:
        if cancel_token.is_set():
            return PrintQueueScanResult((), "cancelled", "인쇄 대기열 조회가 취소되었습니다.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return PrintQueueScanResult((), "timeout", "프린터 응답 제한 시간(25초)을 초과했습니다. 다른 프린터 연결을 확인하세요.")
        try:
            result = result_queue.get(timeout=min(0.2, remaining))
        except queue.Empty:
            continue
        if result is None:
            return PrintQueueScanResult((), "failed", "인쇄 대기열 조회가 예상치 않게 종료되었습니다.")
        return result


def remove_current_user_print_job(candidate: CleanupCandidate) -> tuple[str, str, str]:
    """Cancel one selected job through the current token, with owner revalidation."""
    target = decode_current_user_print_job(candidate)
    if os.name != "nt" or target is None:
        return "blocked", "인쇄 작업 식별자가 유효하지 않아 실행하지 않았습니다.", ""
    printer_name, job_id = target
    current_user = _current_windows_user_name()
    if not current_user:
        return "blocked", "현재 Windows 사용자 이름을 확인하지 못해 인쇄 작업을 취소하지 않았습니다.", ""
    try:
        matching = [
            row for row in _enum_jobs_for_printer(printer_name)
            if int(row.get("Id", 0) or 0) == job_id
        ]
    except _PrintSpoolerError as exc:
        code = int(getattr(exc, "winerror", 0) or 0)
        status = "permission_denied" if code in {5, 740} else "failed"
        return status, "현재 Windows 권한으로 인쇄 작업을 확인하지 못했습니다.", str(exc)
    row = matching[0] if matching else None
    if row is None:
        return "failed", f"선택한 인쇄 작업 #{job_id}이 더 이상 대기열에 없습니다.", ""
    owner = str(row.get("UserName", "")).strip()
    if owner.casefold() != current_user.casefold():
        return "blocked", "현재 사용자 소유 작업이 아니어서 취소하지 않았습니다.", ""
    try:
        _delete_print_job(printer_name, job_id)
        return "deleted", f"현재 사용자 인쇄 작업 #{job_id}을 삭제했습니다.", ""
    except _PrintSpoolerError as exc:
        code = int(getattr(exc, "winerror", 0) or 0)
        status = "permission_denied" if code in {5, 740} else "failed"
        return status, "현재 Windows 권한으로 인쇄 작업을 삭제하지 못했습니다.", str(exc)


def _add_candidate_once(candidates: Dict[str, CleanupCandidate], candidate: CleanupCandidate) -> None:
    key = safe_realpath(candidate.path)
    old = candidates.get(key)
    if old is None:
        candidates[key] = candidate
    else:
        old.size = max(old.size, candidate.size)
        old.warning = old.warning or candidate.warning


def build_print_queue_candidates(cancel_token: threading.Event) -> List[CleanupCandidate]:
    """Compatibility wrapper returning only current-user print job candidates."""
    return list(scan_current_user_print_jobs(cancel_token).candidates)


def build_windows_update_residue_candidates(cancel_token: threading.Event) -> List[CleanupCandidate]:
    """Collect conservative Windows Update download-cache leftovers.

    Scope is limited to C:\\Windows\\SoftwareDistribution\\Download children.
    The SoftwareDistribution folder itself, DataStore, WinSxS, Windows.old, and
    rollback folders are intentionally excluded.
    """
    windir = _windir()
    if not windir:
        return []
    download_root = os.path.join(windir, WINDOWS_UPDATE_DOWNLOAD_CACHE_REL)
    if not safe_exists(download_root) or is_reparse_or_symlink(download_root):
        return []

    candidates: Dict[str, CleanupCandidate] = {}
    try:
        with os.scandir(download_root) as it:
            for entry in it:
                if cancel_token.is_set():
                    break
                try:
                    if is_reparse_or_symlink(entry.path):
                        continue
                    if _too_new(entry.path, WINDOWS_UPDATE_CACHE_MIN_AGE_SECONDS):
                        continue
                    _add_candidate_once(candidates, CleanupCandidate(
                        category="Windows 업데이트 다운로드 캐시",
                        path=entry.path,
                        size=_candidate_size(entry.path, cancel_token),
                        reason="업데이트 후 남은 오래된 다운로드 캐시 후보",
                        source=download_root,
                        selected_by_default=False,
                        allow_under_protected=True,
                        deletion_scope="service_safe",
                        requires_services=tuple(WINDOWS_UPDATE_SERVICES),
                        warning="Windows Update/BITS 서비스를 일시 중지했다가 재시작합니다. 진행 중인 업데이트가 있으면 선택하지 마세요.",
                    ))
                except Exception:
                    continue
    except Exception:
        return []
    result = list(candidates.values())
    result.sort(key=lambda x: x.size, reverse=True)
    return result
