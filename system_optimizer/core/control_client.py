from __future__ import annotations

import configparser
import json
import os
import re
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from system_optimizer.config import APP_DISPLAY_NAME, APP_VERSION
from system_optimizer.utils.paths import get_app_state_dir

CONTROL_ID = "sunrise_cleaner"
CONTROL_URL = "https://raw.githubusercontent.com/Peter-msk/Sunrise_Control/main/control.txt"
CONTROL_SCHEMA_VERSION = 1
CONTROL_TIMEOUT_SECONDS = 4
CONTROL_MAX_BYTES = 128 * 1024
CONTROL_DEFAULT_CACHE_TTL_SECONDS = 21600
CONTROL_FALLBACK_OPERATION = "allow"
CONTROL_FALLBACK_UPDATE = "allow"
CONTROL_ALLOWED_OPERATIONS = frozenset({"allow", "maintenance", "block"})
CONTROL_ALLOWED_UPDATES = frozenset({"allow", "block", "required"})
_CONTROL_SECTION = f"product.{CONTROL_ID}"
_CONTROL_CACHE_NAME = "control_cache.json"
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


@dataclass(frozen=True)
class ControlDecision:
    source: str
    operation: str
    update: str
    minimum_version: str
    update_required_now: bool
    message: str
    control_revision: int
    cache_ttl_seconds: int


class ControlError(RuntimeError):
    pass


def _semver_tuple(value: str) -> tuple[int, int, int]:
    normalized = str(value or "").strip().lstrip("vV")
    if not _SEMVER_RE.fullmatch(normalized):
        raise ControlError(f"invalid semantic version: {value!r}")
    major, minor, patch = normalized.split(".")
    return int(major), int(minor), int(patch)


def _normalize_minimum_version(value: str) -> str:
    normalized = str(value or "").strip().lstrip("vV")
    if not normalized:
        return ""
    _semver_tuple(normalized)
    return normalized


def _safe_int(value: str, *, name: str, minimum: int = 0) -> int:
    try:
        parsed = int(str(value).strip())
    except Exception as exc:
        raise ControlError(f"invalid integer for {name}") from exc
    if parsed < minimum:
        raise ControlError(f"invalid integer for {name}")
    return parsed


def _validate_policy(operation: str, update: str) -> tuple[str, str]:
    op = str(operation or "").strip().lower()
    up = str(update or "").strip().lower()
    if op not in CONTROL_ALLOWED_OPERATIONS:
        raise ControlError(f"unsupported operation: {op or '<blank>'}")
    if up not in CONTROL_ALLOWED_UPDATES:
        raise ControlError(f"unsupported update policy: {up or '<blank>'}")
    return op, up


def parse_control_text(text: str, *, current_version: str = APP_VERSION) -> ControlDecision:
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str.lower
    try:
        parser.read_string(str(text or ""))
    except configparser.Error as exc:
        raise ControlError("malformed control.txt") from exc

    if "global" not in parser:
        raise ControlError("missing [global] section")
    global_section = parser["global"]
    schema = _safe_int(global_section.get("schema_version", ""), name="schema_version", minimum=1)
    if schema != CONTROL_SCHEMA_VERSION:
        raise ControlError(f"unsupported control schema: {schema}")

    revision = _safe_int(global_section.get("control_revision", "0"), name="control_revision", minimum=0)
    ttl = _safe_int(
        global_section.get("cache_ttl_seconds", str(CONTROL_DEFAULT_CACHE_TTL_SECONDS)),
        name="cache_ttl_seconds",
        minimum=1,
    )
    # Keep a damaged central value from creating an effectively unbounded cache.
    ttl = min(ttl, 7 * 24 * 60 * 60)

    default_operation, default_update = _validate_policy(
        global_section.get("default_operation", ""),
        global_section.get("default_update", ""),
    )

    section = parser[_CONTROL_SECTION] if _CONTROL_SECTION in parser else None
    operation = section.get("operation", default_operation) if section else default_operation
    update = section.get("update", default_update) if section else default_update
    operation, update = _validate_policy(operation, update)
    minimum_version = _normalize_minimum_version(section.get("minimum_version", "") if section else "")
    message = str(section.get("message", "") if section else "").strip()
    if len(message) > 4096:
        raise ControlError("control message is too long")

    required_now = False
    if update == "required" and minimum_version:
        required_now = _semver_tuple(current_version) < _semver_tuple(minimum_version)

    return ControlDecision(
        source="remote",
        operation=operation,
        update=update,
        minimum_version=minimum_version,
        update_required_now=required_now,
        message=message,
        control_revision=revision,
        cache_ttl_seconds=ttl,
    )


def _control_cache_path() -> Path:
    return Path(get_app_state_dir()) / _CONTROL_CACHE_NAME


def _write_valid_cache(decision: ControlDecision) -> None:
    path = _control_cache_path()
    payload = {
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fetched_at_epoch": time.time(),
        "schema_version": CONTROL_SCHEMA_VERSION,
        "control_revision": decision.control_revision,
        "control_id": CONTROL_ID,
        "operation": decision.operation,
        "update": decision.update,
        "minimum_version": decision.minimum_version,
        "message": decision.message,
        "cache_ttl_seconds": decision.cache_ttl_seconds,
    }
    temporary = path.with_suffix(".json.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _load_valid_cache(*, current_version: str = APP_VERSION) -> ControlDecision | None:
    path = _control_cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        if int(data.get("schema_version", 0)) != CONTROL_SCHEMA_VERSION:
            return None
        if str(data.get("control_id", "")) != CONTROL_ID:
            return None
        ttl = _safe_int(data.get("cache_ttl_seconds", 0), name="cache_ttl_seconds", minimum=1)
        fetched = float(data.get("fetched_at_epoch", 0.0))
        if fetched <= 0 or time.time() - fetched > ttl:
            return None
        operation, update = _validate_policy(data.get("operation", ""), data.get("update", ""))
        minimum = _normalize_minimum_version(data.get("minimum_version", ""))
        required_now = bool(update == "required" and minimum and _semver_tuple(current_version) < _semver_tuple(minimum))
        return ControlDecision(
            source="cache",
            operation=operation,
            update=update,
            minimum_version=minimum,
            update_required_now=required_now,
            message=str(data.get("message", "") or "").strip(),
            control_revision=int(data.get("control_revision", 0) or 0),
            cache_ttl_seconds=ttl,
        )
    except (ControlError, TypeError, ValueError):
        return None


def _fallback_decision(*, current_version: str = APP_VERSION) -> ControlDecision:
    operation, update = _validate_policy(CONTROL_FALLBACK_OPERATION, CONTROL_FALLBACK_UPDATE)
    return ControlDecision(
        source="fallback",
        operation=operation,
        update=update,
        minimum_version="",
        update_required_now=False,
        message="",
        control_revision=0,
        cache_ttl_seconds=CONTROL_DEFAULT_CACHE_TTL_SECONDS,
    )


def _fetch_remote_text() -> str:
    parsed = urlparse(CONTROL_URL)
    if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "raw.githubusercontent.com":
        raise ControlError("Control URL must be HTTPS raw.githubusercontent.com")
    request = urllib.request.Request(
        CONTROL_URL,
        headers={
            "User-Agent": f"{APP_DISPLAY_NAME}/{APP_VERSION} ({CONTROL_ID})",
            "Accept": "text/plain,text/*,*/*",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=CONTROL_TIMEOUT_SECONDS) as response:
        final = urlparse(str(response.geturl() or ""))
        expected = urlparse(CONTROL_URL)
        if (
            final.scheme.lower() != "https"
            or final.netloc.lower() != expected.netloc.lower()
            or final.path != expected.path
        ):
            raise ControlError("Control redirect final location is not allowed")
        raw = response.read(CONTROL_MAX_BYTES + 1)
    if len(raw) > CONTROL_MAX_BYTES:
        raise ControlError("control.txt exceeds the maximum allowed size")
    return raw.decode("utf-8-sig", errors="strict")


def resolve_control(*, current_version: str = APP_VERSION) -> ControlDecision:
    try:
        decision = parse_control_text(_fetch_remote_text(), current_version=current_version)
        _write_valid_cache(decision)
        return decision
    except Exception:
        cached = _load_valid_cache(current_version=current_version)
        if cached is not None:
            return cached
        return _fallback_decision(current_version=current_version)


def decision_summary(decision: ControlDecision) -> dict[str, object]:
    """Redacted diagnostic shape for logs/tests; never includes the remote URL."""
    return asdict(decision)
