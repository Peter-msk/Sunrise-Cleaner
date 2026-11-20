from __future__ import annotations

import ctypes
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse

from system_optimizer.config import (
    APP_DISPLAY_NAME,
    APP_EXE_NAME,
    APP_VERSION,
    LEGACY_RELEASE_EXE_NAME,
    OFFICIAL_RELEASE_EXE_NAME,
    PRODUCT_ID,
    SELF_UPDATE_BACKUP_SUFFIX,
    SELF_UPDATE_BACKUP_CLEANUP_DELAY_SECONDS,
    SELF_UPDATE_COPY_SUFFIX,
    SELF_UPDATE_DOWNLOAD_CHUNK_SIZE,
    SELF_UPDATE_ENABLED,
    SELF_UPDATE_HELPER_EXE_NAME,
    SELF_UPDATE_MAX_EXE_BYTES,
    SELF_UPDATE_PROCESS_EXIT_TIMEOUT_SECONDS,
    SELF_UPDATE_REQUIRE_SHA256,
    SELF_UPDATE_STALE_FILE_MAX_AGE_SECONDS,
    SELF_UPDATE_TEMP_SUFFIX,
    UPDATE_ALLOWED_DOWNLOAD_NETLOCS,
    UPDATE_ALLOWED_DOWNLOAD_PATH_PREFIXES,
    UPDATE_ALLOWED_DOWNLOAD_REDIRECT_NETLOCS,
    UPDATE_ALLOWED_SCHEMES,
    UPDATE_CHECK_TIMEOUT_SECONDS,
)
from system_optimizer.core.update import UpdateInfo
from system_optimizer.utils.filesystem import safe_exists
from system_optimizer.utils.paths import get_app_log_dir, get_app_update_dir


APPLY_UPDATE_ARG = "--sunrise-apply-update"
TARGET_ARG = "--target"
OLD_PID_ARG = "--old-pid"
RESTART_ARG = "--restart-after-update"
CLEAN_TEMP_ARG = "--sunrise-clean-temp"

UPDATE_LOG_NAME = "update.log"
HELPER_LOG_NAME = "update_helper.log"


@dataclass
class SelfUpdateDownloadResult:
    ok: bool
    target_path: str = ""
    temp_path: str = ""
    latest_version: str = APP_VERSION
    download_url: str = ""
    sha256: str = ""
    bytes_downloaded: int = 0
    message: str = ""


def is_frozen_executable() -> bool:
    return bool(getattr(sys, "frozen", False)) and os.path.isfile(sys.executable)


def current_executable_path() -> str:
    if is_frozen_executable():
        return os.path.abspath(sys.executable)
    return os.path.abspath(sys.argv[0])


def _value_after(argv: list[str], flag: str, default: str = "") -> str:
    try:
        idx = argv.index(flag)
        return str(argv[idx + 1])
    except Exception:
        return default


def _log_value(value: object) -> str:
    if isinstance(value, BaseException):
        value = f"{type(value).__name__}: {value}"
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return "-"
    if any(ch.isspace() for ch in text):
        return repr(text)
    return text


def _append_log(filename: str, level: str, event: str, **fields: object) -> str:
    path = os.path.join(get_app_log_dir(), filename)
    try:
        parts = [
            f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]",
            f"[{level.upper()}]",
            event,
        ]
        parts.extend(f"{key}={_log_value(value)}" for key, value in fields.items())
        with open(path, "a", encoding="utf-8", newline="\n") as stream:
            stream.write(" ".join(parts).rstrip() + "\n")
    except Exception:
        pass
    return path




def record_update_decision(*, approved: bool, phase: str, latest_version: str = "") -> str:
    event = "USER_APPROVED" if approved else "USER_CANCELLED"
    return _append_log(
        UPDATE_LOG_NAME,
        "INFO",
        event,
        phase=phase,
        current=APP_VERSION,
        latest=latest_version or "-",
    )

def get_update_log_path() -> str:
    return os.path.join(get_app_log_dir(), UPDATE_LOG_NAME)


def get_helper_log_path() -> str:
    return os.path.join(get_app_log_dir(), HELPER_LOG_NAME)


def _is_allowed_download_url(url: str, *, redirected: bool = False) -> bool:
    parsed = urlparse(url or "")
    if parsed.scheme.lower() not in UPDATE_ALLOWED_SCHEMES:
        return False
    host = parsed.netloc.lower()
    path = parsed.path or "/"
    if not redirected:
        if host not in {item.lower() for item in UPDATE_ALLOWED_DOWNLOAD_NETLOCS}:
            return False
        if not any(path.startswith(prefix) for prefix in UPDATE_ALLOWED_DOWNLOAD_PATH_PREFIXES):
            return False
        return os.path.basename(path).lower() in {
            OFFICIAL_RELEASE_EXE_NAME.lower(),
            LEGACY_RELEASE_EXE_NAME.lower(),
        }
    if host == "github.com":
        return any(path.startswith(prefix) for prefix in UPDATE_ALLOWED_DOWNLOAD_PATH_PREFIXES) and os.path.basename(path).lower() in {
            OFFICIAL_RELEASE_EXE_NAME.lower(),
            LEGACY_RELEASE_EXE_NAME.lower(),
        }
    return host in {item.lower() for item in UPDATE_ALLOWED_DOWNLOAD_REDIRECT_NETLOCS}


def _get_expected_sha256(info: UpdateInfo) -> str:
    return str((info.manifest or {}).get("sha256", "") or "").strip().lower()


def _get_expected_size(info: UpdateInfo) -> int:
    try:
        return max(0, int((info.manifest or {}).get("file_size_bytes", 0) or 0))
    except Exception:
        return 0


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _looks_like_windows_executable(path: str) -> bool:
    try:
        with open(path, "rb") as stream:
            return stream.read(2) == b"MZ"
    except Exception:
        return False


def _safe_remove(path: str) -> bool:
    try:
        if path and safe_exists(path):
            os.remove(path)
        return not safe_exists(path)
    except Exception:
        return False


def _safe_temp_update_path(target_path: str, latest_version: str) -> str:
    folder = get_app_update_dir()
    stem = os.path.splitext(os.path.basename(target_path))[0] or APP_EXE_NAME
    safe_version = str(latest_version or "new").replace("/", "_").replace("\\", "_").replace(":", "_")
    return os.path.join(folder, f"{stem}_v{safe_version}{SELF_UPDATE_TEMP_SUFFIX}")


def cleanup_stale_update_artifacts(max_age_seconds: int = SELF_UPDATE_STALE_FILE_MAX_AGE_SECONDS) -> int:
    removed = 0
    now = time.time()
    folders = {get_app_update_dir()}
    try:
        folders.add(os.path.dirname(current_executable_path()))
    except Exception:
        pass
    current = os.path.abspath(current_executable_path()).lower()
    patterns = (
        f"{APP_EXE_NAME}_v*{SELF_UPDATE_TEMP_SUFFIX}",
        f"{os.path.splitext(LEGACY_RELEASE_EXE_NAME)[0]}_v*{SELF_UPDATE_TEMP_SUFFIX}",
        f"*{SELF_UPDATE_TEMP_SUFFIX}",
        f"*{SELF_UPDATE_COPY_SUFFIX}",
        SELF_UPDATE_HELPER_EXE_NAME,
    )
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        for pattern in patterns:
            for path in glob.glob(os.path.join(folder, pattern)):
                try:
                    real = os.path.abspath(path)
                    if real.lower() == current:
                        continue
                    if max_age_seconds > 0 and now - os.path.getmtime(real) < max_age_seconds:
                        continue
                    if _safe_remove(real):
                        removed += 1
                except Exception:
                    pass
    if removed:
        _append_log(UPDATE_LOG_NAME, "INFO", "STALE_ARTIFACTS_REMOVED", count=removed)
    return removed


def download_update_executable(info: UpdateInfo) -> SelfUpdateDownloadResult:
    if not SELF_UPDATE_ENABLED:
        return SelfUpdateDownloadResult(ok=False, message="자체 업데이트 기능이 비활성화되어 있습니다.")
    if not is_frozen_executable():
        return SelfUpdateDownloadResult(ok=False, message="배포용 실행파일에서만 자동 교체 업데이트를 수행할 수 있습니다.")

    download_url = str(info.download_url or "").strip()
    expected_sha256 = _get_expected_sha256(info)
    expected_size = _get_expected_size(info)
    target_path = current_executable_path()
    backup_path = target_path + SELF_UPDATE_BACKUP_SUFFIX
    temp_path = _safe_temp_update_path(target_path, info.latest_version)

    supported_names = {OFFICIAL_RELEASE_EXE_NAME.lower(), LEGACY_RELEASE_EXE_NAME.lower()}
    if os.path.basename(target_path).lower() not in supported_names:
        message = f"현재 실행파일명이 공식/구형 호환 계약과 다릅니다: {os.path.basename(target_path)}"
        _append_log(UPDATE_LOG_NAME, "ERROR", "CURRENT_EXE_NAME_MISMATCH", expected=OFFICIAL_RELEASE_EXE_NAME, legacy=LEGACY_RELEASE_EXE_NAME, actual=os.path.basename(target_path))
        return SelfUpdateDownloadResult(ok=False, message=message)
    if not _is_allowed_download_url(download_url):
        _append_log(UPDATE_LOG_NAME, "ERROR", "DOWNLOAD_URL_REJECTED", url=download_url)
        return SelfUpdateDownloadResult(ok=False, message="업데이트 파일 주소가 공식 GitHub 배포 경로와 일치하지 않습니다.")
    if SELF_UPDATE_REQUIRE_SHA256 and len(expected_sha256) != 64:
        _append_log(UPDATE_LOG_NAME, "ERROR", "SHA256_MISSING", expected=expected_sha256)
        return SelfUpdateDownloadResult(ok=False, message="업데이트 파일 SHA-256 정보가 없어 다운로드를 중단했습니다.")
    if expected_size > SELF_UPDATE_MAX_EXE_BYTES:
        _append_log(UPDATE_LOG_NAME, "ERROR", "EXPECTED_SIZE_INVALID", expected_size=expected_size)
        return SelfUpdateDownloadResult(ok=False, message="업데이트 파일 크기가 허용 범위를 초과했습니다.")

    _safe_remove(temp_path)
    _append_log(
        UPDATE_LOG_NAME,
        "INFO",
        "UPDATE_DOWNLOAD_START",
        current=APP_VERSION,
        latest=info.latest_version,
        url=download_url,
        expected_size=expected_size,
        expected_sha256=expected_sha256,
        temp_path=temp_path,
        current_exe=target_path,
        backup_path=backup_path,
    )

    request = urllib.request.Request(
        download_url,
        headers={
            "User-Agent": f"{APP_DISPLAY_NAME}/{APP_VERSION} ({PRODUCT_ID})",
            "Accept": "application/octet-stream,*/*",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    bytes_downloaded = 0
    response_status = 0
    content_length = 0
    final_url = download_url
    try:
        with urllib.request.urlopen(request, timeout=UPDATE_CHECK_TIMEOUT_SECONDS) as response:
            response_status = int(getattr(response, "status", 0) or response.getcode() or 0)
            final_url = str(response.geturl() or "")
            if not _is_allowed_download_url(final_url, redirected=True):
                raise ValueError("리디렉션된 다운로드 주소가 공식 허용목록과 일치하지 않습니다.")
            content_length = int(response.headers.get("Content-Length", "0") or 0)
            if content_length > SELF_UPDATE_MAX_EXE_BYTES:
                raise ValueError("다운로드 파일이 허용 크기를 초과했습니다.")
            with open(temp_path, "wb") as output:
                while True:
                    chunk = response.read(SELF_UPDATE_DOWNLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    bytes_downloaded += len(chunk)
                    if bytes_downloaded > SELF_UPDATE_MAX_EXE_BYTES:
                        raise ValueError("다운로드 파일이 허용 크기를 초과했습니다.")
                    output.write(chunk)
    except Exception as exc:
        _safe_remove(temp_path)
        _append_log(UPDATE_LOG_NAME, "ERROR", "DOWNLOAD_FAILED", url=download_url, http_status=response_status, error=exc)
        return SelfUpdateDownloadResult(ok=False, message=f"새 실행파일 다운로드 실패: {exc}")

    _append_log(
        UPDATE_LOG_NAME,
        "INFO",
        "DOWNLOAD_COMPLETE",
        http_status=response_status,
        final_url=final_url,
        content_length=content_length,
        bytes=bytes_downloaded,
        temp_path=temp_path,
    )

    if response_status and not 200 <= response_status < 300:
        _safe_remove(temp_path)
        _append_log(UPDATE_LOG_NAME, "ERROR", "HTTP_STATUS_INVALID", http_status=response_status)
        return SelfUpdateDownloadResult(ok=False, message=f"업데이트 서버 응답이 올바르지 않습니다: HTTP {response_status}")
    if content_length and bytes_downloaded != content_length:
        _safe_remove(temp_path)
        _append_log(UPDATE_LOG_NAME, "ERROR", "CONTENT_LENGTH_MISMATCH", expected=content_length, actual=bytes_downloaded)
        return SelfUpdateDownloadResult(ok=False, message="다운로드된 실제 크기가 HTTP Content-Length와 일치하지 않습니다.")
    if expected_size > 0 and bytes_downloaded != expected_size:
        _safe_remove(temp_path)
        _append_log(UPDATE_LOG_NAME, "ERROR", "FILE_SIZE_MISMATCH", expected=expected_size, actual=bytes_downloaded)
        return SelfUpdateDownloadResult(ok=False, message="다운로드 파일 크기가 예상값과 일치하지 않습니다.")
    if not _looks_like_windows_executable(temp_path):
        _safe_remove(temp_path)
        _append_log(UPDATE_LOG_NAME, "ERROR", "MZ_HEADER_MISSING", path=temp_path)
        return SelfUpdateDownloadResult(ok=False, message="다운로드된 파일이 Windows EXE 형식이 아닙니다.")

    actual_sha256 = _sha256_file(temp_path)
    if actual_sha256 != expected_sha256:
        _safe_remove(temp_path)
        _append_log(UPDATE_LOG_NAME, "ERROR", "SHA256_MISMATCH", expected=expected_sha256, actual=actual_sha256)
        return SelfUpdateDownloadResult(ok=False, message="업데이트 파일 SHA-256 검증에 실패했습니다.")

    _append_log(UPDATE_LOG_NAME, "INFO", "SHA256_OK", expected=expected_sha256, actual=actual_sha256)
    _append_log(UPDATE_LOG_NAME, "INFO", "DOWNLOAD_VALIDATED", stage="DOWNLOADED", bytes=bytes_downloaded, mz=True)
    return SelfUpdateDownloadResult(
        ok=True,
        target_path=target_path,
        temp_path=temp_path,
        latest_version=str(info.latest_version or APP_VERSION),
        download_url=download_url,
        sha256=actual_sha256,
        bytes_downloaded=bytes_downloaded,
        message="파일 크기·SHA-256·Windows EXE 기본 검증이 완료되었습니다.",
    )


def launch_self_update_helper(result: SelfUpdateDownloadResult, restart: bool = True) -> bool:
    if not result.ok or not result.temp_path or not result.target_path:
        return False
    helper_path = os.path.join(get_app_update_dir(), SELF_UPDATE_HELPER_EXE_NAME)
    try:
        if os.path.abspath(result.temp_path).lower() != os.path.abspath(helper_path).lower():
            _safe_remove(helper_path)
            os.replace(result.temp_path, helper_path)
            result.temp_path = helper_path
    except Exception as exc:
        _append_log(
            UPDATE_LOG_NAME,
            "ERROR",
            "HELPER_STAGE_FAILED",
            helper_path=helper_path,
            source_path=result.temp_path,
            error=exc,
        )
        return False
    args = [
        helper_path,
        APPLY_UPDATE_ARG,
        TARGET_ARG,
        result.target_path,
        OLD_PID_ARG,
        str(os.getpid()),
    ]
    if restart:
        args.append(RESTART_ARG)
    try:
        process = subprocess.Popen(args, close_fds=False)
        _append_log(UPDATE_LOG_NAME, "INFO", "HELPER_STARTED", pid=process.pid, helper_path=helper_path)
        return True
    except Exception as exc:
        _append_log(UPDATE_LOG_NAME, "ERROR", "HELPER_START_FAILED", helper_path=helper_path, error=exc)
        return False


def _wait_for_process_exit(pid: int, timeout_seconds: int, pulse=None) -> bool:
    if pid <= 0:
        time.sleep(1.0)
        return True
    if os.name == "nt":
        try:
            synchronize = 0x00100000
            handle = ctypes.windll.kernel32.OpenProcess(synchronize, False, int(pid))
            if handle:
                try:
                    deadline = time.time() + timeout_seconds
                    while time.time() < deadline:
                        rc = ctypes.windll.kernel32.WaitForSingleObject(handle, 100)
                        if rc == 0:
                            return True
                        if pulse:
                            pulse()
                    return False
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except Exception:
            return True
        if pulse:
            pulse()
        time.sleep(0.1)
    return False


def _restore_backup(target_path: str, backup_path: str) -> tuple[bool, str]:
    try:
        if safe_exists(target_path):
            os.remove(target_path)
        if not safe_exists(backup_path):
            return False, "이전 실행파일 백업을 찾을 수 없습니다."
        os.replace(backup_path, target_path)
        return True, "이전 버전 복구 완료"
    except Exception as exc:
        return False, f"이전 버전 복구 실패: {exc}"


class _HelperProgress:
    def __init__(self) -> None:
        self.root = None
        self.label = None
        self.detail = None
        self.progress = None
        try:
            import tkinter as tk
            from tkinter import ttk

            root = tk.Tk()
            root.title(f"{APP_DISPLAY_NAME} 업데이트")
            root.geometry("500x215")
            root.resizable(False, False)
            root.attributes("-topmost", True)
            frame = ttk.Frame(root, padding=20)
            frame.pack(fill="both", expand=True)
            self.label = ttk.Label(frame, text="업데이트 준비 중", font=("Malgun Gothic", 12, "bold"))
            self.label.pack(anchor="w", pady=(0, 12))
            self.progress = ttk.Progressbar(frame, maximum=100, value=10, mode="determinate")
            self.progress.pack(fill="x")
            self.detail = ttk.Label(frame, text="잠시만 기다려 주세요.", wraplength=450, justify="left")
            self.detail.pack(anchor="w", pady=(12, 0))
            self.root = root
            self.pulse()
        except Exception:
            self.root = None

    def pulse(self) -> None:
        try:
            if self.root is not None:
                self.root.update_idletasks()
                self.root.update()
        except Exception:
            self.root = None

    def set(self, text: str, percent: int, detail: str = "") -> None:
        try:
            if self.label is not None:
                self.label.configure(text=text)
            if self.progress is not None:
                self.progress.configure(value=max(0, min(100, int(percent))))
            if self.detail is not None and detail:
                self.detail.configure(text=detail)
            self.pulse()
        except Exception:
            pass

    def success(self) -> None:
        self.set("업데이트 완료", 100, "새 버전이 실행되었습니다.")
        try:
            if self.root is not None:
                self.root.after(1200, self.root.destroy)
                self.root.mainloop()
        except Exception:
            pass

    def failure(self, detail: str) -> None:
        self.set(
            "업데이트에 실패했습니다.",
            100,
            "기존 버전은 유지 또는 복구되었습니다.\n상세 원인: 업데이트 로그 열기",
        )
        if self.root is None:
            return
        try:
            import tkinter as tk
            from tkinter import ttk

            button_frame = ttk.Frame(self.root)
            button_frame.pack(side="bottom", pady=(0, 15))

            def open_log() -> None:
                path = get_helper_log_path()
                try:
                    if hasattr(os, "startfile"):
                        os.startfile(path)  # type: ignore[attr-defined]
                except Exception:
                    pass

            ttk.Button(button_frame, text="업데이트 로그 열기", command=open_log).pack(side="left", padx=5)
            ttk.Button(button_frame, text="닫기", command=self.root.destroy).pack(side="left", padx=5)
            if self.detail is not None:
                self.detail.configure(text=f"기존 버전은 유지 또는 복구되었습니다.\n{detail}")
            self.root.mainloop()
        except Exception:
            try:
                self.root.destroy()
            except Exception:
                pass


def _apply_update(target_path: str, restart: bool, progress: _HelperProgress) -> tuple[bool, str]:
    source_path = current_executable_path()
    target_path = os.path.abspath(target_path)
    backup_path = target_path + SELF_UPDATE_BACKUP_SUFFIX
    staging_target = target_path + SELF_UPDATE_COPY_SUFFIX

    if not safe_exists(source_path) or os.path.abspath(source_path).lower() == target_path.lower():
        return False, "업데이트 후보 또는 대상 경로가 올바르지 않습니다."
    if os.path.basename(target_path).lower() not in {
        OFFICIAL_RELEASE_EXE_NAME.lower(),
        LEGACY_RELEASE_EXE_NAME.lower(),
    }:
        return False, f"공식/구형 호환 실행파일명이 아닙니다: {os.path.basename(target_path)}"

    progress.set("기존 버전 백업 중", 50, "교체 실패에 대비해 기존 실행파일을 임시 백업하고 있습니다.")
    _append_log(HELPER_LOG_NAME, "INFO", "BACKUP_START", target=target_path, backup=backup_path)
    try:
        _safe_remove(staging_target)
        _safe_remove(backup_path)
        if safe_exists(target_path):
            os.replace(target_path, backup_path)
        if not safe_exists(backup_path):
            raise RuntimeError("기존 실행파일 백업이 생성되지 않았습니다.")
        _append_log(HELPER_LOG_NAME, "INFO", "BACKUP_CREATED", backup=backup_path)

        progress.set("새 버전 적용 중", 70, "새 실행파일을 공식 이름으로 교체하고 있습니다.")
        shutil.copy2(source_path, staging_target)
        os.replace(staging_target, target_path)
        _append_log(HELPER_LOG_NAME, "INFO", "REPLACE_COMPLETE", stage="REPLACED", target=target_path)
    except Exception as exc:
        restored, restore_message = _restore_backup(target_path, backup_path)
        _append_log(HELPER_LOG_NAME, "ERROR", "REPLACE_FAILED", error=exc, rollback=restore_message)
        return False, f"실행파일 교체 실패: {exc}; {restore_message}"

    if not restart:
        return True, "업데이트 교체 완료"

    progress.set("새 버전 실행 중", 90, "새 버전 프로세스를 시작하고 있습니다.")
    args = [
        target_path,
        CLEAN_TEMP_ARG,
        source_path,
    ]
    try:
        process = subprocess.Popen(args, close_fds=False)
        _append_log(HELPER_LOG_NAME, "INFO", "NEW_PROCESS_STARTED", pid=process.pid, target=target_path)
    except Exception as exc:
        restored, restore_message = _restore_backup(target_path, backup_path)
        _append_log(HELPER_LOG_NAME, "ERROR", "NEW_PROCESS_START_FAILED", error=exc, rollback=restore_message)
        return False, f"새 버전 프로세스 생성 실패: {exc}; {restore_message}"

    _append_log(
        HELPER_LOG_NAME,
        "INFO",
        "UPDATE_COMPLETE",
        stage="RELAUNCHED",
        pid=process.pid,
        backup=backup_path,
        cleanup="delegated_to_new_ui",
    )
    return True, "새 버전 프로세스 생성 완료; 새 UI 정상 시작 후 이전 백업 자동삭제"


def run_self_update_mode(argv: list[str]) -> Optional[int]:
    if APPLY_UPDATE_ARG not in argv:
        return None
    target_path = _value_after(argv, TARGET_ARG)
    old_pid_raw = _value_after(argv, OLD_PID_ARG, "0")
    restart = RESTART_ARG in argv
    try:
        old_pid = int(old_pid_raw)
    except Exception:
        old_pid = 0

    progress = _HelperProgress()
    progress.set("업데이트 준비 중", 10, "업데이트 파일 교체를 준비하고 있습니다.")
    _append_log(HELPER_LOG_NAME, "INFO", "HELPER_START", source=current_executable_path(), target=target_path, old_pid=old_pid)
    if not target_path:
        message = "업데이트 대상 경로가 없습니다."
        _append_log(HELPER_LOG_NAME, "ERROR", "TARGET_MISSING")
        progress.failure(message)
        return 2

    progress.set("기존 프로그램 종료 중", 30, "기존 프로그램이 종료되기를 기다리고 있습니다.")
    if not _wait_for_process_exit(old_pid, SELF_UPDATE_PROCESS_EXIT_TIMEOUT_SECONDS, progress.pulse):
        message = "기존 프로그램이 제한시간 안에 종료되지 않았습니다."
        _append_log(HELPER_LOG_NAME, "ERROR", "OLD_PROCESS_TIMEOUT", old_pid=old_pid)
        progress.failure(message)
        return 3
    _append_log(HELPER_LOG_NAME, "INFO", "OLD_PROCESS_EXITED", old_pid=old_pid)

    try:
        ok, message = _apply_update(target_path, restart, progress)
    except Exception as exc:
        ok, message = False, f"업데이트 helper 오류: {exc}"
        _append_log(HELPER_LOG_NAME, "ERROR", "UNHANDLED_ERROR", error=exc)

    if ok:
        progress.success()
        return 0
    progress.failure(message)
    return 1


def _cleanup_successful_update_artifacts_once(temp_path: str, backup_path: str) -> tuple[bool, bool]:
    """Remove helper and rollback backup after the new UI has initialized.

    The backup exists only for replacement/process-start rollback. Once the new
    executable has created and pumped its main window, it must not remain beside
    the official EXE as a user-visible residue.
    """
    temp_ok = True if not temp_path else _safe_remove(temp_path)
    backup_ok = True if not backup_path else _safe_remove(backup_path)
    return temp_ok, backup_ok


def cleanup_temp_update_arg(argv: list[str]) -> None:
    """Schedule post-start cleanup after the caller has initialized the UI.

    This function is intentionally invoked only after ``ModernApp`` has been
    constructed and one UI event cycle has completed. It also runs on ordinary
    starts so an antivirus/file-lock delayed ``.previous.exe`` is retried on the
    next successful launch.
    """
    temp_path = _value_after(argv, CLEAN_TEMP_ARG)
    try:
        backup_path = current_executable_path() + SELF_UPDATE_BACKUP_SUFFIX
    except Exception:
        backup_path = ""
    if not temp_path and not (backup_path and safe_exists(backup_path)):
        return

    def worker() -> None:
        if SELF_UPDATE_BACKUP_CLEANUP_DELAY_SECONDS > 0:
            time.sleep(float(SELF_UPDATE_BACKUP_CLEANUP_DELAY_SECONDS))
        temp_logged = not bool(temp_path)
        backup_logged = not bool(backup_path) or not safe_exists(backup_path)
        for _ in range(120):
            temp_ok, backup_ok = _cleanup_successful_update_artifacts_once(temp_path, backup_path)
            if temp_ok and not temp_logged:
                _append_log(UPDATE_LOG_NAME, "INFO", "TEMP_HELPER_REMOVED", path=temp_path)
                temp_logged = True
            if backup_ok and not backup_logged:
                _append_log(UPDATE_LOG_NAME, "INFO", "BACKUP_REMOVED_AFTER_UI_START", path=backup_path)
                backup_logged = True
            if temp_ok and backup_ok:
                return
            time.sleep(0.5)
        _append_log(
            UPDATE_LOG_NAME,
            "WARNING",
            "POST_START_CLEANUP_DEFERRED",
            temp_path=temp_path or "-",
            backup_path=backup_path or "-",
        )

    threading.Thread(target=worker, name="SunriseUpdatePostStartCleanup", daemon=True).start()
