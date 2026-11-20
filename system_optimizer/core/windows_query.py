from __future__ import annotations

import locale
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

ProgressCB = Callable[[float, str], None]


@dataclass(frozen=True)
class CommandResult:
    return_code: int
    output: str
    elapsed_seconds: float
    status: str = "completed"


def system32_tool(name: str) -> str:
    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT") or r"C:\Windows"
    candidate = os.path.join(windir, "System32", name)
    return candidate if os.path.exists(candidate) else name


def run_quiet(command: list[str], timeout: float) -> tuple[int, str]:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding=locale.getpreferredencoding(False) or "utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        shell=False,
        creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
    )
    output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
    return int(completed.returncode or 0), output


def run_cancellable(
    command: list[str],
    cancel_token: threading.Event,
    *,
    timeout_seconds: float,
    label: str,
    progress_cb: Optional[ProgressCB] = None,
    stdin: int | None = None,
) -> CommandResult:
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=stdin,
            text=True,
            encoding=locale.getpreferredencoding(False) or "utf-8",
            errors="replace",
            shell=False,
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
        )
    except Exception as exc:
        return CommandResult(-1, str(exc), 0.0, "failed")

    while True:
        elapsed = time.monotonic() - started
        if progress_cb:
            progress_cb(elapsed, label)
        if cancel_token.is_set():
            try:
                process.terminate()
                process.wait(timeout=2)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
            return CommandResult(-1, "사용자 요청으로 중단되었습니다.", elapsed, "cancelled")
        if elapsed >= timeout_seconds:
            try:
                process.terminate()
                process.wait(timeout=2)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
            return CommandResult(-1, "명령 실행 제한 시간을 초과했습니다.", elapsed, "timeout")
        try:
            stdout, _ = process.communicate(timeout=0.4)
            return CommandResult(
                int(process.returncode or 0),
                (stdout or "").strip(),
                time.monotonic() - started,
                "completed",
            )
        except subprocess.TimeoutExpired:
            continue


def parse_wmic_list(output: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw in (output or "").replace("\ufeff", "").splitlines():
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
    return records
