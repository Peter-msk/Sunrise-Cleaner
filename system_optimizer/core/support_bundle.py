from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from system_optimizer.config import APP_DISPLAY_NAME, APP_VERSION, PRODUCT_ID, SOURCE_REVISION
from system_optimizer.core.capability_registry import collect_capabilities
from system_optimizer.utils.paths import get_app_log_dir
from system_optimizer.utils.platform import describe_run_mode

_SENSITIVE_KEYS = {"username", "computername", "userprofile", "home", "hostname"}
_USER_PATH_PATTERN = re.compile(r"(?i)([A-Z]:\\Users\\)[^\\\r\n]+(?:\\.*?)(?=(?:\s+\|\s+|\s+-\s+|$))")
_ABSOLUTE_PATH_PATTERN = re.compile(r"(?i)(?<![A-Za-z0-9_])(?:[A-Z]:\\|\\\\)[^\r\n|]+?(?=(?:\s+\|\s+|\s+-\s+|$))")


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:16]


def _redact_text(text: str) -> str:
    # Support bundles are shareable diagnostics. Keep event/reason text, but
    # strip user-document paths and absolute local paths from copied logs.
    # Redact the whole path, not only the account name; otherwise document
    # names such as Documents\proposal.docx would still be exposed.
    value = _USER_PATH_PATTERN.sub(r"\1<USER>\<REDACTED_PATH>", str(text or ""))
    value = _ABSOLUTE_PATH_PATTERN.sub("<LOCAL_PATH>", value)
    for key in _SENSITIVE_KEYS:
        raw = os.environ.get(key.upper()) or os.environ.get(key)
        if raw:
            value = value.replace(raw, f"<{key.upper()}>")
    return value


def _recent_log_files(limit: int = 5) -> Iterable[Path]:
    root = Path(get_app_log_dir())
    if not root.exists():
        return ()
    files = [path for path in root.glob("*") if path.is_file() and path.suffix.lower() in {".log", ".txt", ".json"}]
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return tuple(files[: max(0, limit)])


def create_support_bundle(
    output_path: str | os.PathLike[str],
    *,
    extra_payload: dict[str, object] | None = None,
) -> Path:
    """Create a local, redacted support ZIP without document names or serials."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    created = datetime.now(timezone.utc).isoformat()
    capabilities = [item.__dict__ for item in collect_capabilities()]
    payload = {
        "app": APP_DISPLAY_NAME,
        "version": APP_VERSION,
        "product_id": PRODUCT_ID,
        "source_revision": SOURCE_REVISION,
        "created_utc": created,
        "python": platform.python_version(),
        "python_arch": platform.architecture()[0],
        "platform": platform.platform(),
        "run_mode": describe_run_mode(),
        "machine_fingerprint": _sha256_text(platform.node() or "unknown"),
        "capabilities": capabilities,
        "privacy": {
            "user_name": "excluded",
            "computer_name": "hashed",
            "document_names": "excluded",
            "disk_serial": "excluded",
        },
    }
    if extra_payload:
        # Callers provide already-redacted, metadata-only values. Do not add
        # arbitrary file contents or quarantine payloads to a support bundle.
        payload["v350_metadata"] = {
            str(key): value
            for key, value in extra_payload.items()
            if str(key) in {"quarantine_count", "quarantine_bytes", "schedule", "language"}
        }
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.unlink(missing_ok=True)
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr("support_summary.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        for index, path in enumerate(_recent_log_files(), start=1):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")[-300_000:]
            except Exception:
                continue
            archive.writestr(f"logs/log_{index:02d}.txt", _redact_text(text))
    os.replace(temp, target)
    return target
