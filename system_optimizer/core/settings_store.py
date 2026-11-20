from __future__ import annotations

"""Small, versioned, secret-free user settings store."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from system_optimizer.config import APP_VERSION
from system_optimizer.utils.paths import get_app_state_dir


SETTINGS_SCHEMA_VERSION = 1
SUPPORTED_LANGUAGES = ("ko", "en")
SUPPORTED_FONT_SCALES = ("100%", "125%", "150%")
SUPPORTED_OPTIONS = {
    "auto", "space_recovery", "programs", "disk", "disk_health", "disk_fragmentation",
    "security_scan", "performance_test", "system_diagnostics", "file_analysis", "selectable",
    "print_queue", "update_residue",
}
DEFAULT_SETTINGS: dict[str, Any] = {
    "language": "ko",
    "notifications": True,
    "font_scale": "100%",
    "profile": "사용자 지정",
    "schedule": {
        "enabled": False,
        "frequency": "weekly",
        "time": "09:00",
        "days": ["MON"],
        "notify_on_completion": True,
        "review_only": True,
    },
}


def settings_path() -> Path:
    return Path(get_app_state_dir()) / "settings.json"


def _copy_defaults() -> dict[str, Any]:
    return json.loads(json.dumps(DEFAULT_SETTINGS, ensure_ascii=False))


def _normalise(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    value = _copy_defaults()
    if not isinstance(raw, Mapping):
        return value
    raw_language = str(raw.get("language", value["language"]))
    language = {"한국어": "ko", "English": "en"}.get(raw_language, raw_language)
    if language in SUPPORTED_LANGUAGES:
        value["language"] = language
    value["notifications"] = bool(raw.get("notifications", value["notifications"]))
    font_scale = str(raw.get("font_scale", value["font_scale"]))
    if font_scale in SUPPORTED_FONT_SCALES:
        value["font_scale"] = font_scale
    profile = str(raw.get("profile", value["profile"]))
    if profile:
        value["profile"] = profile[:80]
    drives = raw.get("selected_drives")
    if isinstance(drives, (list, tuple)):
        value["selected_drives"] = [str(item)[:8] for item in drives if str(item).strip()][:26]
    options = raw.get("options")
    if isinstance(options, Mapping):
        value["options"] = {
            str(key)[:40]: bool(item)
            for key, item in options.items()
            if str(key) in SUPPORTED_OPTIONS and isinstance(item, (bool, int))
        }
    schedule = raw.get("schedule")
    if isinstance(schedule, Mapping):
        safe_schedule = value["schedule"]
        safe_schedule["enabled"] = bool(schedule.get("enabled", safe_schedule["enabled"]))
        frequency = str(schedule.get("frequency", safe_schedule["frequency"]))
        if frequency in {"daily", "weekly"}:
            safe_schedule["frequency"] = frequency
        time_text = str(schedule.get("time", safe_schedule["time"]))
        if len(time_text) == 5 and time_text[2] == ":" and time_text.replace(":", "").isdigit():
            hour, minute = (int(part) for part in time_text.split(":"))
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                safe_schedule["time"] = time_text
        days = schedule.get("days", safe_schedule["days"])
        if isinstance(days, (list, tuple)):
            safe_schedule["days"] = [str(day).upper() for day in days if str(day).upper() in {"MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"}][:7] or ["MON"]
        safe_schedule["notify_on_completion"] = bool(schedule.get("notify_on_completion", safe_schedule["notify_on_completion"]))
        # Scheduled work always opens a review-only app session. This flag is
        # retained for transparent reporting rather than user-overridable.
        safe_schedule["review_only"] = True
    return value


def load_settings() -> dict[str, Any]:
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
        return _normalise(raw.get("settings") if isinstance(raw, Mapping) else raw)
    except (OSError, ValueError, TypeError):
        return _copy_defaults()


def save_settings(values: Mapping[str, Any]) -> Path:
    target = settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "app_version": APP_VERSION,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "settings": _normalise(values),
    }
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return target


def export_settings(path: str | os.PathLike[str], values: Mapping[str, Any] | None = None) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "app_version": APP_VERSION,
        "exported_utc": datetime.now(timezone.utc).isoformat(),
        "settings": _normalise(values if values is not None else load_settings()),
        "privacy": "사용자 이름·장치 식별자·파일 내용·자격 증명은 포함하지 않음",
    }
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return target


def settings_for_app(app: Any) -> dict[str, Any]:
    options = {}
    for name in (
        "auto", "space_recovery", "programs", "disk", "disk_health", "disk_fragmentation",
        "security_scan", "performance_test", "system_diagnostics", "file_analysis", "selectable",
        "print_queue", "update_residue",
    ):
        variable = getattr(app, f"opt_{name}", None)
        if variable is not None:
            try:
                options[name] = bool(variable.get())
            except Exception:
                pass
    # v3.6.0 drive selection is deliberately session-only.
    drives: list[str] = []
    current = load_settings()
    try:
        from system_optimizer.core.schedule import load_schedule
        scheduled = load_schedule()
        current["schedule"] = {
            "enabled": scheduled.enabled,
            "frequency": scheduled.frequency,
            "time": scheduled.time,
            "days": list(scheduled.days),
            "notify_on_completion": scheduled.notify_on_completion,
            "review_only": True,
        }
    except Exception:
        pass
    current.update(
        {
            "language": str(getattr(app, "language_var", None).get()) if getattr(app, "language_var", None) is not None else current["language"],
            "notifications": bool(getattr(app, "notifications_var", None).get()) if getattr(app, "notifications_var", None) is not None else current["notifications"],
            "font_scale": str(getattr(app, "font_scale_var", None).get()) if getattr(app, "font_scale_var", None) is not None else current["font_scale"],
            "profile": str(getattr(app, "profile_var", None).get()) if getattr(app, "profile_var", None) is not None else current["profile"],
            "selected_drives": drives,
            "options": options,
        }
    )
    return _normalise(current)
