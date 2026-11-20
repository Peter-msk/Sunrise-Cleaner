from __future__ import annotations

import ctypes
import locale
import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from system_optimizer.config import DISK_HEALTH_CHECK_TIMEOUT_SECONDS
from system_optimizer.core.windows_query import run_quiet, system32_tool

DiskHealthProgressCB = Callable[[float, str], None]


@dataclass(frozen=True)
class DiskHealthResult:
    drive: str
    file_system: str
    status: str
    summary: str
    exit_code: Optional[int] = None
    elapsed_seconds: float = 0.0
    detail: str = ""
    dirty_bit: Optional[bool] = None


@dataclass(frozen=True)
class PhysicalDiskHealthResult:
    status: str
    summary: str
    detail: str = ""
    elapsed_seconds: float = 0.0


def normalize_drive(value: str) -> str:
    text = str(value or "C:").strip().replace("/", "\\")
    match = re.match(r"^([A-Za-z])(?::|\\|$)", text)
    return (match.group(1).upper() + ":") if match else "C:"


def list_fixed_drives() -> tuple[str, ...]:
    if os.name != "nt":
        return ()
    drives: list[str] = []
    try:
        bitmask = int(ctypes.windll.kernel32.GetLogicalDrives())
        for index in range(26):
            if bitmask & (1 << index):
                letter = chr(ord("A") + index) + ":"
                try:
                    if int(ctypes.windll.kernel32.GetDriveTypeW(letter + "\\")) == 3:
                        drives.append(letter)
                except Exception:
                    continue
    except Exception:
        return ()
    return tuple(drives)


def order_selected_drives(selected: tuple[str, ...], system_drive: str) -> tuple[str, ...]:
    system = normalize_drive(system_drive)
    normalized = tuple(normalize_drive(item) for item in selected if str(item).strip())
    if not normalized:
        return (system,)
    ordered = ([system] if system in normalized else []) + [drive for drive in normalized if drive != system]
    return tuple(dict.fromkeys(ordered))


def get_volume_file_system(drive: str) -> str:
    if os.name != "nt":
        return ""
    root = normalize_drive(drive) + "\\"
    volume_name = ctypes.create_unicode_buffer(261)
    fs_name = ctypes.create_unicode_buffer(261)
    serial = ctypes.c_uint32()
    max_component = ctypes.c_uint32()
    flags = ctypes.c_uint32()
    try:
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            root,
            volume_name,
            len(volume_name),
            ctypes.byref(serial),
            ctypes.byref(max_component),
            ctypes.byref(flags),
            fs_name,
            len(fs_name),
        )
        return fs_name.value.strip().upper() if ok else ""
    except Exception:
        return ""


def _system32_tool(name: str) -> str:
    """Compatibility wrapper for existing tests and release gates."""
    return system32_tool(name)


def _run_quiet(command: list[str], timeout: float) -> tuple[int, str]:
    """Compatibility wrapper around the shared Windows read-only command runner."""
    return run_quiet(command, timeout)


def query_dirty_bit(drive: str) -> Optional[bool]:
    if os.name != "nt":
        return None
    try:
        code, output = _run_quiet([_system32_tool("fsutil.exe"), "dirty", "query", normalize_drive(drive)], timeout=10)
    except Exception:
        return None
    low = output.lower()
    if code != 0 and "dirty" not in low and "더티" not in low:
        return None
    if "not dirty" in low or "않" in low:
        return False
    if "is dirty" in low or "더티 상태입니다" in low or "dirty 상태" in low:
        return True
    return None


def _parse_wmic_disk_output(output: str) -> tuple[list[str], bool]:
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw in (output or "").splitlines():
        line = raw.strip()
        if not line:
            if current:
                records.append(current)
                current = {}
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        current[key.strip().lower()] = value.strip()
    if current:
        records.append(current)
    lines: list[str] = []
    attention = False
    for record in records:
        model = record.get("model", "알 수 없는 디스크")
        media = record.get("mediatype", "") or "유형 미상"
        status = record.get("status", "") or "Unknown"
        lines.append(f"{model} | {media} | {status}")
        if status.strip().lower() not in {"ok", "healthy", "정상"}:
            attention = True
    return lines, attention


def query_physical_disk_health(
    cancel_token: threading.Event,
    progress_cb: Optional[DiskHealthProgressCB] = None,
    timeout_seconds: float = 25.0,
) -> PhysicalDiskHealthResult:
    """Best-effort hardware status through WMIC; never uses PowerShell.

    WMIC is unavailable on some recent Windows installations. In that case the
    filesystem checks still run and this section is reported as unavailable.
    """
    if os.name != "nt":
        return PhysicalDiskHealthResult("unsupported", "Windows에서만 물리 디스크 상태를 조회할 수 있습니다.")
    command = [
        _system32_tool("wbem\\wmic.exe"),
        "path",
        "Win32_DiskDrive",
        "get",
        "Model,MediaType,Status",
        "/format:list",
    ]
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding=locale.getpreferredencoding(False) or "utf-8",
            errors="replace",
            shell=False,
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
        )
    except Exception as exc:
        return PhysicalDiskHealthResult("unavailable", f"물리 디스크 상태 조회 도구를 실행할 수 없습니다: {exc}")

    while True:
        elapsed = time.monotonic() - started
        if progress_cb:
            progress_cb(elapsed, "물리 디스크 상태 조회 중(WMIC)")
        if cancel_token.is_set():
            try:
                process.terminate()
            except Exception:
                pass
            return PhysicalDiskHealthResult("cancelled", "사용자 요청으로 물리 디스크 상태 조회를 중단했습니다.", elapsed_seconds=elapsed)
        if elapsed >= timeout_seconds:
            try:
                process.kill()
            except Exception:
                pass
            return PhysicalDiskHealthResult("timeout", "물리 디스크 상태 조회 제한 시간을 초과했습니다.", elapsed_seconds=elapsed)
        try:
            stdout, _ = process.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            continue

    elapsed = time.monotonic() - started
    output = stdout or ""
    if int(process.returncode or 0) != 0:
        return PhysicalDiskHealthResult(
            "unavailable",
            "WMIC가 없거나 디스크 상태 제공자가 응답하지 않았습니다. 파일시스템 점검은 계속됩니다.",
            detail=output.strip(),
            elapsed_seconds=elapsed,
        )
    lines, attention = _parse_wmic_disk_output(output)
    if not lines:
        return PhysicalDiskHealthResult(
            "unavailable",
            "물리 디스크 상태를 해석할 수 없습니다. 파일시스템 점검은 계속됩니다.",
            detail=output.strip(),
            elapsed_seconds=elapsed,
        )
    status = "attention" if attention else "healthy"
    summary = "물리 디스크 상태에 확인이 필요한 항목이 있습니다." if attention else "물리 디스크 상태가 정상으로 보고되었습니다."
    return PhysicalDiskHealthResult(status, summary, detail="\n".join(lines), elapsed_seconds=elapsed)


_CHKDSK_EXIT_MEANING = {
    0: "오류 없음",
    1: "오류 발견(수정됨)",
    2: "디스크 정리 수행",
    3: "오류 발견(미수정)",
}


def _classify_chkdsk_output(return_code: int, output: str) -> tuple[str, str]:
    low = (output or "").lower()
    if return_code in {5, 740} or any(token in low for token in ("access is denied", "access denied", "requires elevation", "액세스가 거부", "권한이 없습니다", "winerror 5", "winerror 740")):
        return "permission_denied", "현재 프로그램 권한으로 Windows가 CHKDSK를 거부했습니다. 관리자 권한을 요청하지 않았습니다."
    healthy_tokens = (
        "windows has scanned the file system and found no problems",
        "windows has checked the file system and found no problems",
        "문제를 발견하지 못했습니다",
        "문제가 없습니다",
    )
    issue_tokens = ("found problems", "found errors", "corrupt", "손상", "오류를 발견", "복구가 필요")
    meaning = _CHKDSK_EXIT_MEANING.get(return_code, "알 수 없는 코드")
    if return_code == 0:
        if any(token in low for token in issue_tokens) and not any(token in low for token in healthy_tokens):
            return "attention", "종료 코드는 정상이지만 출력에 점검 필요 징후가 있습니다. 상세 결과를 확인하세요."
        return "healthy", "파일시스템 오류가 발견되지 않았습니다."
    return "attention", f"CHKDSK 종료 코드 {return_code}({meaning}). 파일시스템 점검 또는 복구가 필요할 수 있습니다."


def _run_prompt_aware_chkdsk(
    drive: str,
    cancel_token: threading.Event,
    *,
    allow_restart_schedule: bool,
    progress_cb: Optional[DiskHealthProgressCB] = None,
    popen_factory=None,
) -> DiskHealthResult:
    """Run CHKDSK /F as the current user and answer only known safe prompts.

    Reboot scheduling is accepted only after the UI's explicit confirmation.
    A request to force-dismount a volume is always declined. No process is
    relaunched with elevated rights.
    """
    target = normalize_drive(drive)
    fs_name = get_volume_file_system(target)
    command = [_system32_tool("chkdsk.exe"), target, "/F"]
    started = time.monotonic()
    factory = popen_factory or subprocess.Popen
    try:
        process = factory(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding=locale.getpreferredencoding(False) or "utf-8",
            errors="replace",
            shell=False,
            bufsize=0,
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
        )
    except Exception as exc:
        message = str(exc)
        status, summary = _classify_chkdsk_output(getattr(exc, "winerror", -1) or -1, message)
        if status != "permission_denied":
            status, summary = "failed", f"CHKDSK /F 실행 실패: {message}"
        return DiskHealthResult(target, fs_name, status, summary, detail=message)

    output_queue: queue.Queue[str | None] = queue.Queue()

    def read_output() -> None:
        try:
            stream = process.stdout
            if stream is not None:
                while True:
                    char = stream.read(1)
                    if not char:
                        break
                    output_queue.put(char)
        finally:
            output_queue.put(None)

    reader = threading.Thread(target=read_output, name="SunriseChkdskOutput", daemon=True)
    reader.start()
    chunks: list[str] = []
    reader_done = False
    answered_schedule = False
    answered_unknown = False
    accepted_schedule = False
    saw_schedule_prompt = False
    saw_dismount_prompt = False
    saw_unknown_prompt = False
    while True:
        elapsed = time.monotonic() - started
        if progress_cb:
            progress_cb(elapsed, f"{target} CHKDSK /F 복구 검사 중")
        if cancel_token.is_set() or elapsed >= float(DISK_HEALTH_CHECK_TIMEOUT_SECONDS):
            try:
                process.terminate()
                process.wait(timeout=3)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
            status = "cancelled" if cancel_token.is_set() else "timeout"
            summary = "사용자 요청으로 CHKDSK /F를 중단했습니다." if status == "cancelled" else "CHKDSK /F 실행 제한 시간을 초과했습니다."
            return DiskHealthResult(target, fs_name, status, summary, elapsed_seconds=elapsed, detail="".join(chunks)[-4000:])

        try:
            char = output_queue.get(timeout=0.2)
            if char is None:
                reader_done = True
            else:
                chunks.append(char)
                tail = "".join(chunks[-1200:]).casefold()
                schedule_prompt = any(token in tail for token in (
                    "schedule this volume to be checked the next time the system restarts",
                    "schedule this volume to be checked",
                    "next time the system restarts",
                    "다음에 시스템을 다시 시작할 때 이 볼륨",
                    "다음 시스템을 다시 시작할 때 이 볼륨",
                    "다음 재시작 시 이 볼륨",
                    "다시 시작할 때 검사",
                    "다음 시스템 재시작",
                    "다음 재부팅 시 검사",
                    "다음 재부팅 때 검사",
                ))
                dismount_prompt = any(token in tail for token in (
                    "force a dismount", "강제로 분리", "볼륨을 분리하시겠습니까",
                ))
                prompt_ready = "(y/n)" in tail or "(y/n)?" in tail or "(예/아니요)" in tail
                if not answered_schedule and schedule_prompt and prompt_ready:
                    saw_schedule_prompt = True
                    answer = "Y" if allow_restart_schedule else "N"
                    try:
                        process.stdin.write(answer + "\r\n")
                        process.stdin.flush()
                        accepted_schedule = bool(allow_restart_schedule)
                    except Exception:
                        pass
                    answered_schedule = True
                elif dismount_prompt and prompt_ready and not saw_dismount_prompt:
                    saw_dismount_prompt = True
                    try:
                        process.stdin.write("N\r\n")
                        process.stdin.flush()
                    except Exception:
                        pass
                elif prompt_ready and not schedule_prompt and not dismount_prompt and not answered_unknown:
                    # Unknown interactive prompts are always declined.
                    saw_unknown_prompt = True
                    try:
                        process.stdin.write("N\r\n")
                        process.stdin.flush()
                    except Exception:
                        pass
                    answered_unknown = True
        except queue.Empty:
            pass

        try:
            return_code = process.poll()
        except Exception:
            return_code = None
        if return_code is not None and reader_done and output_queue.empty():
            break

    elapsed = time.monotonic() - started
    output = "".join(chunks)
    if saw_dismount_prompt:
        status, summary = "confirmation_required", "Windows가 볼륨 강제 분리를 요구했지만 이를 거부해 복구하지 않았습니다. 다른 앱을 닫은 뒤 다시 시도하세요."
    elif saw_schedule_prompt and not allow_restart_schedule:
        status, summary = "confirmation_required", "재부팅 검사 예약은 승인되지 않아 진행하지 않았습니다. CHKDSK /F 결과에서 추가 조치를 확인하세요."
    elif saw_schedule_prompt and accepted_schedule and return_code == 0:
        status, summary = "scheduled", f"{target} 파일 시스템 검사를 다음 Windows 재시작 때 실행하도록 예약했습니다."
    elif saw_schedule_prompt and allow_restart_schedule:
        status, summary = "confirmation_required", "Windows의 재시작 검사 예약 승인을 전달하지 못했습니다. 검사 예약 여부를 확인하세요."
    elif saw_unknown_prompt:
        status, summary = "confirmation_required", "CHKDSK가 확인 질문을 표시했으나 안전을 위해 자동으로 승인하지 않았습니다. 상세 결과를 확인하세요."
    else:
        status, summary = _classify_chkdsk_output(int(return_code or 0), output)
        if status == "healthy" and int(return_code or 0) in {0, 1, 2}:
            status, summary = "completed", f"{target} CHKDSK /F가 완료됐습니다."
        elif int(return_code or 0) in {1, 2} and status == "attention":
            status, summary = "completed", f"{target} CHKDSK /F가 완료됐습니다. 세부 결과를 확인하세요."
        elif status == "attention":
            status, summary = "failed", f"{target} CHKDSK /F 종료 코드 {return_code}: {summary}"
    return DiskHealthResult(target, fs_name, status, summary, int(return_code or 0), elapsed, output[-4000:])


def run_disk_repair(
    drive: str,
    cancel_token: threading.Event,
    *,
    allow_restart_schedule: bool = False,
    progress_cb: Optional[DiskHealthProgressCB] = None,
) -> DiskHealthResult:
    """Attempt CHKDSK /F under the current Windows token without elevation."""
    target = normalize_drive(drive)
    if os.name != "nt":
        return DiskHealthResult(target, "", "unsupported", "CHKDSK 복구는 Windows에서만 실행할 수 있습니다.")
    return _run_prompt_aware_chkdsk(
        target,
        cancel_token,
        allow_restart_schedule=bool(allow_restart_schedule),
        progress_cb=progress_cb,
    )


def run_disk_health_check(
    drive: str,
    cancel_token: threading.Event,
    progress_cb: Optional[DiskHealthProgressCB] = None,
) -> DiskHealthResult:
    target = normalize_drive(drive)
    if os.name != "nt":
        return DiskHealthResult(target, "", "unsupported", "Windows에서만 디스크 상태 점검을 실행할 수 있습니다.")
    fs_name = get_volume_file_system(target)

    quick_lines: list[str] = []
    if progress_cb:
        progress_cb(0.0, f"{target} 더티 비트 확인")
    dirty = query_dirty_bit(target)
    if dirty is True:
        quick_lines.append(f"[빠른 점검] {target} 볼륨 더티 비트 설정됨")
    elif dirty is False:
        quick_lines.append(f"[빠른 점검] {target} 볼륨 더티 비트 없음")
    else:
        quick_lines.append(f"[빠른 점검] {target} 볼륨 더티 비트 확인 불가")

    command = [_system32_tool("chkdsk.exe"), target]
    mode_text = "읽기 전용 검사"
    if fs_name == "NTFS":
        command.append("/scan")
        mode_text = "NTFS 온라인 읽기 전용 검사(/scan)"
    # Fail closed if a future edit accidentally introduces repair switches.
    forbidden = {"/f", "/r", "/x"}
    if forbidden & {part.lower() for part in command}:
        return DiskHealthResult(target, fs_name, "failed", "안전정책 위반 복구 옵션이 감지되어 실행을 차단했습니다.")

    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding=locale.getpreferredencoding(False) or "utf-8",
            errors="replace",
            shell=False,
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
        )
    except Exception as exc:
        message = str(exc)
        low = message.casefold()
        denied = getattr(exc, "winerror", None) in {5, 740} or any(token in low for token in ("access is denied", "requires elevation", "액세스가 거부"))
        status = "permission_denied" if denied else "failed"
        summary = "현재 프로그램 권한으로 Windows가 CHKDSK 실행을 거부했습니다. 관리자 권한을 요청하지 않았습니다." if denied else f"CHKDSK 실행 실패: {exc}"
        return DiskHealthResult(target, fs_name, status, summary)

    while True:
        elapsed = time.monotonic() - started
        if progress_cb:
            progress_cb(elapsed, f"{target} {mode_text} 진행 중")
        if cancel_token.is_set():
            try:
                process.terminate()
                process.wait(timeout=3)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
            return DiskHealthResult(target, fs_name, "cancelled", "사용자 요청으로 디스크 점검을 중단했습니다.", elapsed_seconds=elapsed)
        if elapsed >= float(DISK_HEALTH_CHECK_TIMEOUT_SECONDS):
            try:
                process.terminate()
                process.wait(timeout=3)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
            return DiskHealthResult(target, fs_name, "timeout", "디스크 점검 제한 시간을 초과하여 중단했습니다.", elapsed_seconds=elapsed)
        try:
            stdout, _ = process.communicate(timeout=0.5)
            output = stdout or ""
            break
        except subprocess.TimeoutExpired:
            continue

    elapsed = time.monotonic() - started
    status, summary = _classify_chkdsk_output(int(process.returncode or 0), output)
    if status == "healthy" and dirty is True:
        status, summary = "attention", "CHKDSK는 정상이지만 더티 비트가 설정되어 있습니다. 재부팅 후 예약 검사 결과를 확인하세요."
    lines = [line.rstrip() for line in output.splitlines() if line.strip()]
    detail = "\n".join(quick_lines + [""] + lines[-40:])
    return DiskHealthResult(
        target,
        fs_name,
        status,
        summary,
        exit_code=int(process.returncode or 0),
        elapsed_seconds=elapsed,
        detail=detail,
        dirty_bit=dirty,
    )
