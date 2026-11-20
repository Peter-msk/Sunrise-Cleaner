from __future__ import annotations

"""Explicit Windows scheduled-review registration.

The registered task opens Sunrise Cleaner in review-only mode. It never
silently deletes files, changes services or performs repair operations.
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from system_optimizer.config import SCHEDULE_TASK_NAME
from system_optimizer.utils.paths import get_app_state_dir


SCHEDULE_SCHEMA_VERSION = 1
DAY_CODES = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


@dataclass(frozen=True)
class ScheduleConfig:
    enabled: bool = False
    frequency: str = "weekly"
    time: str = "09:00"
    days: tuple[str, ...] = ("MON",)
    notify_on_completion: bool = True
    review_only: bool = True


@dataclass(frozen=True)
class ScheduleOperationResult:
    ok: bool
    status: str
    message: str


def schedule_path() -> Path:
    return Path(get_app_state_dir()) / "schedule.json"


def _normalise(config: ScheduleConfig) -> ScheduleConfig:
    frequency = config.frequency if config.frequency in {"daily", "weekly"} else "weekly"
    text = str(config.time)
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
        text = "09:00"
    days = tuple(dict.fromkeys(day for day in (str(value).upper() for value in config.days) if day in DAY_CODES)) or ("MON",)
    return ScheduleConfig(bool(config.enabled), frequency, text, days[:7], bool(config.notify_on_completion), True)


def load_schedule() -> ScheduleConfig:
    try:
        import json
        raw = json.loads(schedule_path().read_text(encoding="utf-8"))
        return _normalise(ScheduleConfig(
            enabled=bool(raw.get("enabled", False)),
            frequency=str(raw.get("frequency", "weekly")),
            time=str(raw.get("time", "09:00")),
            days=tuple(raw.get("days", ("MON",))),
            notify_on_completion=bool(raw.get("notify_on_completion", True)),
            review_only=True,
        ))
    except (OSError, ValueError, TypeError):
        return ScheduleConfig()


def save_schedule(config: ScheduleConfig) -> Path:
    import json
    safe = _normalise(config)
    path = schedule_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({
        "schema_version": SCHEDULE_SCHEMA_VERSION,
        "enabled": safe.enabled,
        "frequency": safe.frequency,
        "time": safe.time,
        "days": list(safe.days),
        "notify_on_completion": safe.notify_on_completion,
        "review_only": True,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
    return path


def _task_command(executable_path: str | None) -> str:
    executable = os.path.abspath(executable_path or sys.executable)
    is_frozen_executable = getattr(sys, "frozen", False) or (
        executable.lower().endswith((".exe", ".com"))
        and os.path.basename(executable).lower() != "python.exe"
    )
    if is_frozen_executable:
        return f'"{executable}" --sunrise-scheduled-review'
    # Source-mode registration must include main.py; registering python.exe
    # alone would make Task Scheduler ignore the application entrypoint.
    script = os.path.abspath(sys.argv[0])
    return f'"{executable}" "{script}" --sunrise-scheduled-review'


def register_windows_schedule(config: ScheduleConfig, *, executable_path: str | None = None) -> ScheduleOperationResult:
    safe = _normalise(config)
    if os.name != "nt":
        return ScheduleOperationResult(False, "unsupported", "Windows 작업 스케줄러는 Windows에서만 등록할 수 있습니다.")
    if not safe.enabled:
        return ScheduleOperationResult(False, "disabled", "예약 실행을 켜지 않았습니다.")
    frequency = "DAILY" if safe.frequency == "daily" else "WEEKLY"
    command = [
        "schtasks.exe", "/Create", "/TN", SCHEDULE_TASK_NAME,
        "/TR", _task_command(executable_path),
        "/SC", frequency, "/ST", safe.time, "/F",
    ]
    if frequency == "WEEKLY":
        command.extend(["/D", ",".join(safe.days)])
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False, shell=False, timeout=20)
        if completed.returncode != 0:
            return ScheduleOperationResult(False, "failed", (completed.stdout or completed.stderr or "작업 스케줄러 등록 실패").strip()[-1000:])
        save_schedule(safe)
        return ScheduleOperationResult(True, "registered", "Windows 작업 스케줄러에 검토 알림을 등록했습니다.")
    except (OSError, subprocess.SubprocessError) as exc:
        return ScheduleOperationResult(False, "failed", f"작업 스케줄러 등록 실패: {exc}")


def unregister_windows_schedule() -> ScheduleOperationResult:
    if os.name != "nt":
        return ScheduleOperationResult(False, "unsupported", "Windows에서만 예약 작업을 해제할 수 있습니다.")
    try:
        completed = subprocess.run(
            ["schtasks.exe", "/Delete", "/TN", SCHEDULE_TASK_NAME, "/F"],
            capture_output=True, text=True, check=False, shell=False, timeout=20,
        )
        if completed.returncode != 0:
            return ScheduleOperationResult(False, "failed", (completed.stdout or completed.stderr or "예약 작업 해제 실패").strip()[-1000:])
        save_schedule(ScheduleConfig())
        return ScheduleOperationResult(True, "unregistered", "Windows 작업 스케줄러 예약을 해제했습니다.")
    except (OSError, subprocess.SubprocessError) as exc:
        return ScheduleOperationResult(False, "failed", f"예약 작업 해제 실패: {exc}")


def schedule_summary(config: ScheduleConfig | None = None) -> str:
    value = _normalise(config or load_schedule())
    if not value.enabled:
        return "예약 검토: 꺼짐"
    cadence = "매일" if value.frequency == "daily" else f"매주 {','.join(value.days)}"
    return f"예약 검토: {cadence} {value.time} · 사용자 승인 전용"
