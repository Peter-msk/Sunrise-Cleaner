from __future__ import annotations

"""One-time migration from legacy product-only AppData roots to Sunrise Group."""

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from system_optimizer.config import APP_VERSION
from system_optimizer.utils.group_paths import (
    legacy_local_product_root,
    legacy_roaming_product_root,
    local_product_data_root,
    roaming_product_data_root,
)

MIGRATION_SCHEMA = 1
MIGRATION_MARKER = "group_path_migration_v1.json"


def _files_equal(left: Path, right: Path) -> bool:
    try:
        if left.stat().st_size != right.stat().st_size:
            return False
        with left.open("rb") as a, right.open("rb") as b:
            while True:
                chunk_a = a.read(1024 * 1024)
                chunk_b = b.read(1024 * 1024)
                if chunk_a != chunk_b:
                    return False
                if not chunk_a:
                    return True
    except OSError:
        return False


def _remove_empty_tree(path: Path) -> None:
    if not path.exists():
        return
    for root, dirs, files in os.walk(path, topdown=False):
        current = Path(root)
        if files:
            continue
        for directory in dirs:
            try:
                (current / directory).rmdir()
            except OSError:
                pass
        try:
            current.rmdir()
        except OSError:
            pass


def _merge_legacy_tree(source: Path, destination: Path) -> tuple[int, int]:
    """Move non-conflicting legacy entries, preserving any conflicting source file."""
    if not source.exists() or source.resolve(strict=False) == destination.resolve(strict=False):
        return 0, 0

    destination.mkdir(parents=True, exist_ok=True)
    moved = 0
    conflicts = 0
    for item in sorted(source.rglob("*"), key=lambda candidate: (len(candidate.parts), str(candidate))):
        if not item.is_file():
            continue
        relative = item.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            try:
                if _files_equal(target, item):
                    item.unlink()
                    moved += 1
                else:
                    conflicts += 1
            except OSError:
                conflicts += 1
            continue
        try:
            shutil.move(str(item), str(target))
            moved += 1
        except OSError:
            conflicts += 1
    _remove_empty_tree(source)
    return moved, conflicts


def _migrate_root(source: Path, destination: Path) -> tuple[int, int, str]:
    if not source.exists() or source.resolve(strict=False) == destination.resolve(strict=False):
        destination.mkdir(parents=True, exist_ok=True)
        return 0, 0, "none"

    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        try:
            source.replace(destination)
            return 1, 0, "atomic_move"
        except OSError:
            pass

    moved, conflicts = _merge_legacy_tree(source, destination)
    return moved, conflicts, "merge"


def migrate_legacy_user_data() -> dict[str, object]:
    """Migrate legacy AppData into the group namespace without data loss.

    The canonical LocalAppData tree owns the marker so repeated starts are
    idempotent.  Conflicting legacy files are deliberately left in place.
    """
    local_destination = local_product_data_root()
    marker = local_destination / "state" / MIGRATION_MARKER
    if marker.is_file():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and int(payload.get("schema", 0)) == MIGRATION_SCHEMA:
                return payload
        except (OSError, ValueError, TypeError):
            pass

    local_moved, local_conflicts, local_mode = _migrate_root(legacy_local_product_root(), local_destination)
    roaming_moved, roaming_conflicts, roaming_mode = _migrate_root(legacy_roaming_product_root(), roaming_product_data_root())

    payload: dict[str, object] = {
        "schema": MIGRATION_SCHEMA,
        "app_version": APP_VERSION,
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "local_mode": local_mode,
        "local_moved": local_moved,
        "local_conflicts": local_conflicts,
        "roaming_mode": roaming_mode,
        "roaming_moved": roaming_moved,
        "roaming_conflicts": roaming_conflicts,
    }
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, marker)
    return payload
