from __future__ import annotations

import os
import subprocess
import time
from typing import Callable, Optional, Tuple

from system_optimizer.config import (
    SERVICE_CONTROL_TIMEOUT_SECONDS,
    SERVICE_POLL_SECONDS,
    SERVICE_WAIT_SECONDS,
)

ServiceProgressCB = Callable[[str, float, str], None]


def is_windows() -> bool:
    return os.name == "nt"


def _run_sc(*args: str) -> Tuple[bool, str]:
    if not is_windows():
        return False, "Windows 전용 서비스 제어 기능입니다."
    try:
        completed = subprocess.run(
            ["sc", *args],
            capture_output=True,
            text=True,
            timeout=max(1.0, float(SERVICE_CONTROL_TIMEOUT_SECONDS)),
            check=False,
            shell=False,
        )
        text = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        return completed.returncode == 0, text
    except Exception as exc:
        return False, str(exc)


def query_service_state(service_name: str) -> Optional[str]:
    ok, text = _run_sc("query", service_name)
    if not ok:
        return None
    upper = text.upper()
    if "RUNNING" in upper:
        return "RUNNING"
    if "STOPPED" in upper:
        return "STOPPED"
    if "STOP_PENDING" in upper:
        return "STOP_PENDING"
    if "START_PENDING" in upper:
        return "START_PENDING"
    return "UNKNOWN"


def _wait_for_state(
    service_name: str,
    target: str,
    timeout_seconds: float = SERVICE_WAIT_SECONDS,
    progress_cb: Optional[ServiceProgressCB] = None,
) -> bool:
    started = time.monotonic()
    deadline = started + max(0.5, float(timeout_seconds))
    last_state = "UNKNOWN"
    while time.monotonic() < deadline:
        state = query_service_state(service_name)
        last_state = state or "QUERY_FAILED"
        elapsed = time.monotonic() - started
        if progress_cb:
            progress_cb(service_name, elapsed, last_state)
        if state == target:
            return True
        time.sleep(max(0.1, float(SERVICE_POLL_SECONDS)))
    state = query_service_state(service_name)
    if progress_cb:
        progress_cb(service_name, time.monotonic() - started, state or last_state)
    return state == target


def stop_service_if_running(
    service_name: str,
    progress_cb: Optional[ServiceProgressCB] = None,
) -> Tuple[bool, bool, str]:
    """Return (ok, should_restart, message) with visible wait heartbeat."""
    started = time.monotonic()
    if progress_cb:
        progress_cb(service_name, 0.0, "QUERY")
    state = query_service_state(service_name)
    if state is None:
        return False, False, f"서비스 상태 확인 실패: {service_name}"
    if state == "STOPPED":
        return True, False, f"서비스가 이미 중지 상태입니다: {service_name}"
    ok, text = _run_sc("stop", service_name)
    if not ok and "1062" not in text:
        return False, False, f"서비스 중지 실패: {service_name} / {text}"
    if _wait_for_state(service_name, "STOPPED", progress_cb=progress_cb):
        return True, state == "RUNNING", f"서비스 중지 완료: {service_name} ({time.monotonic() - started:.1f}초)"
    return False, False, f"서비스 중지 대기 시간 초과: {service_name} ({time.monotonic() - started:.1f}초)"


def start_service(
    service_name: str,
    progress_cb: Optional[ServiceProgressCB] = None,
) -> Tuple[bool, str]:
    started = time.monotonic()
    if progress_cb:
        progress_cb(service_name, 0.0, "QUERY")
    state = query_service_state(service_name)
    if state == "RUNNING":
        return True, f"서비스가 이미 실행 중입니다: {service_name}"
    ok, text = _run_sc("start", service_name)
    if not ok and "1056" not in text:
        return False, f"서비스 시작 실패: {service_name} / {text}"
    if _wait_for_state(service_name, "RUNNING", progress_cb=progress_cb):
        return True, f"서비스 시작 완료: {service_name} ({time.monotonic() - started:.1f}초)"
    return False, f"서비스 시작 대기 시간 초과: {service_name} ({time.monotonic() - started:.1f}초)"
