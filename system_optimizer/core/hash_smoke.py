"""Bounded, read-only analysis fixture for explicit packaged startup verification."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from system_optimizer.core import native_hash_helper as native
from system_optimizer.core.file_analysis import analyze_file_roots


def verify_hash_backend(expected: str) -> None:
    if expected not in {"rust", "python"}:
        raise ValueError(f"Unknown expected hash backend: {expected}")
    found = native._helper_path()
    if bool(found) != (expected == "rust"):
        raise RuntimeError(f"Packaged hash backend mismatch: expected={expected}, helper_present={bool(found)}")
    # Only self-created fixtures, never user directories; a distinct same-size
    # file has the same partial hash but must not be grouped after full hashing.
    chunk = 128 * 1024
    payload = b"a" * chunk + b"b" * chunk + b"c" * chunk
    other = b"a" * chunk + b"d" * chunk + b"c" * chunk
    digest = hashlib.sha256(payload).hexdigest()
    with tempfile.TemporaryDirectory(prefix="sunrise_hash_smoke_") as directory:
        root = Path(directory)
        members = [root / "한글 A.bin", root / "B.bin"]
        distinct = root / "distinct.bin"
        for path in members:
            path.write_bytes(payload)
        distinct.write_bytes(other)
        if expected == "rust":
            result = native.run_native_duplicate_hash(
                {len(payload): [SimpleNamespace(path=str(p)) for p in (*members, distinct)]},
                cancel_token=threading.Event(), progress_cb=None,
                started=time.monotonic(), max_seconds=12, max_duplicate_groups=8,
            )
            if result is None or result.truncated or result.cancelled or (result.hashed_partial, result.hashed_full) != (3, 3):
                raise RuntimeError("Packaged Rust execution failed or fell back")
            if len(result.groups) != 1 or result.groups[0].sha256 != digest or result.groups[0].size_each != len(payload) or set(result.groups[0].paths) != {str(p) for p in members}:
                raise RuntimeError("Packaged Rust SHA256/group mismatch")
        result = analyze_file_roots([directory], threading.Event(), duplicate_min_bytes=0,
                                    max_seconds=12, max_duplicate_groups=8,
                                    include_large=False, include_old_large=False)
        if result.hash_backend != expected:
            raise RuntimeError(f"Integrated file-analysis backend mismatch: expected={expected}, actual={result.hash_backend}")
        if (result.scanned_files != 3 or result.truncated or result.cancelled or
            len(result.duplicate_groups) != 1 or result.duplicate_groups[0].sha256 != digest or
            result.duplicate_groups[0].size_each != len(payload) or
            set(result.duplicate_groups[0].paths) != {str(p) for p in members}):
            raise RuntimeError("Packaged file-analysis result mismatch")


def _proof(expected: str, *, frozen: bool) -> dict:
    from system_optimizer.config import APP_VERSION, SOURCE_REVISION, RUST_PORT_CHECKPOINT
    return {"schema": 1, "version": APP_VERSION, "source_revision": SOURCE_REVISION,
            "checkpoint": RUST_PORT_CHECKPOINT, "backend": expected,
            "frozen": frozen, "result": "PASS"}


def write_hash_smoke_report(path: Path, expected: str) -> None:
    # Exclusive creation prevents accidental overwrite of an existing report.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(_proof(expected, frozen=bool(getattr(sys, "frozen", False))), stream, ensure_ascii=False)


def verify_hash_smoke_report(path: Path, expected: str, *, frozen: bool = True) -> None:
    try:
        actual = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Hash backend smoke proof missing or invalid: {path}") from exc
    if actual != _proof(expected, frozen=frozen):
        raise RuntimeError(f"Hash backend smoke proof mismatch: {path}")
