from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from system_optimizer.config import STORAGE_HISTORY_MAX_SNAPSHOTS
from system_optimizer.core.storage_models import DiskEventSummary, HealthTrend, PhysicalStorageInfo, VolumeStorageInfo
from system_optimizer.utils.paths import get_app_state_dir

_HISTORY_SCHEMA = 1


def history_path() -> Path:
    return Path(get_app_state_dir()) / "storage_health_history_v1.json"


def _load() -> list[dict[str, Any]]:
    path = history_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema") != _HISTORY_SCHEMA:
            return []
        items = payload.get("snapshots", [])
        return items if isinstance(items, list) else []
    except Exception:
        return []


def _metric_snapshot(
    volumes: tuple[VolumeStorageInfo, ...],
    disks: tuple[PhysicalStorageInfo, ...],
    events: DiskEventSummary,
    grade: str,
) -> dict[str, Any]:
    disk_items: dict[str, dict[str, Any]] = {}
    for disk in disks:
        counter = disk.reliability
        disk_items[disk.stable_id or f"disk-{disk.disk_number}"] = {
            "disk_number": disk.disk_number,
            "model": disk.model,
            "health": disk.health_status,
            "temperature": counter.temperature if counter else None,
            "wear": counter.wear if counter else None,
            "read_uncorrected": counter.read_errors_uncorrected if counter else None,
            "write_uncorrected": counter.write_errors_uncorrected if counter else None,
        }
    volume_items = {
        volume.drive: {
            "free_percent": round((volume.free_bytes / volume.total_bytes * 100.0), 2) if volume.total_bytes else None,
            "free_bytes": volume.free_bytes,
            "space_status": volume.space_status,
        }
        for volume in volumes
    }
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "grade": grade,
        "disks": disk_items,
        "volumes": volume_items,
        "events": {
            "total": events.total_count,
            "errors": events.error_count,
            "warnings": events.warning_count,
            "repeated": events.repeated_count,
        },
    }


def compare_with_previous(
    volumes: tuple[VolumeStorageInfo, ...],
    disks: tuple[PhysicalStorageInfo, ...],
    events: DiskEventSummary,
) -> HealthTrend:
    history = _load()
    if not history:
        return HealthTrend("baseline", "첫 진단 결과를 기준값으로 저장합니다.", ())
    previous = history[-1]
    lines: list[str] = []
    status = "stable"
    previous_disks = previous.get("disks", {}) if isinstance(previous.get("disks"), dict) else {}
    for disk in disks:
        key = disk.stable_id or f"disk-{disk.disk_number}"
        old = previous_disks.get(key)
        if not isinstance(old, dict) or disk.reliability is None:
            continue
        current = disk.reliability
        old_wear = old.get("wear")
        if isinstance(old_wear, int) and current.wear is not None and current.wear - old_wear >= 5:
            status = "warning"
            lines.append(f"{disk.friendly_name}: 마모 지표가 {old_wear}%→{current.wear}%로 증가")
        old_read = old.get("read_uncorrected")
        old_write = old.get("write_uncorrected")
        current_uncorrected = int(current.read_errors_uncorrected or 0) + int(current.write_errors_uncorrected or 0)
        old_uncorrected = int(old_read or 0) + int(old_write or 0)
        if current_uncorrected > old_uncorrected:
            status = "warning"
            lines.append(f"{disk.friendly_name}: 수정되지 않은 오류가 {old_uncorrected}→{current_uncorrected}로 증가")

    previous_volumes = previous.get("volumes", {}) if isinstance(previous.get("volumes"), dict) else {}
    for volume in volumes:
        old = previous_volumes.get(volume.drive)
        if not isinstance(old, dict) or not volume.total_bytes:
            continue
        old_free = old.get("free_percent")
        current_free = volume.free_bytes / volume.total_bytes * 100.0
        if isinstance(old_free, (int, float)) and old_free - current_free >= 10.0:
            if status != "warning":
                status = "observe"
            lines.append(f"{volume.drive}: 여유 공간이 {old_free:.1f}%→{current_free:.1f}%로 감소")

    previous_events = previous.get("events", {}) if isinstance(previous.get("events"), dict) else {}
    old_errors = int(previous_events.get("errors", 0) or 0)
    if events.error_count >= old_errors + 3:
        status = "warning"
        lines.append(f"저장장치 오류 이벤트가 이전 {old_errors}건에서 {events.error_count}건으로 증가")

    if not lines:
        return HealthTrend("stable", "이전 검사 대비 뚜렷한 악화가 없습니다.", ())
    summary = "이전 검사보다 악화된 지표가 있습니다." if status == "warning" else "일부 지표 변화를 관찰해야 합니다."
    return HealthTrend(status, summary, tuple(lines))


def save_snapshot(
    volumes: tuple[VolumeStorageInfo, ...],
    disks: tuple[PhysicalStorageInfo, ...],
    events: DiskEventSummary,
    grade: str,
) -> None:
    history = _load()
    history.append(_metric_snapshot(volumes, disks, events, grade))
    history = history[-max(2, int(STORAGE_HISTORY_MAX_SNAPSHOTS)):]
    path = history_path()
    temp = path.with_suffix(path.suffix + ".tmp")
    payload = {"schema": _HISTORY_SCHEMA, "snapshots": history}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except Exception:
            pass
