from __future__ import annotations

"""Read-only before/after drive-capacity measurements.

The module intentionally measures volume metadata only.  It does not walk the
filesystem and it does not infer that every free-space change was caused by
Sunrise Cleaner; Windows, antivirus and other processes can change a volume
between the two snapshots.
"""

import os
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

from system_optimizer.core.disk_health import normalize_drive, order_selected_drives
from system_optimizer.utils.filesystem import format_size


@dataclass(frozen=True)
class DriveSpaceSnapshot:
    drive: str
    total_bytes: int
    free_bytes: int
    used_bytes: int
    captured_utc: str
    status: str = "ok"
    detail: str = ""


@dataclass(frozen=True)
class DriveSpaceDelta:
    drive: str
    before: DriveSpaceSnapshot | None
    after: DriveSpaceSnapshot | None
    free_delta_bytes: int
    used_delta_bytes: int
    status: str
    summary: str


@dataclass(frozen=True)
class SpaceDeltaResult:
    before: tuple[DriveSpaceSnapshot, ...]
    after: tuple[DriveSpaceSnapshot, ...]
    deltas: tuple[DriveSpaceDelta, ...]
    elapsed_seconds: float
    final_state: str
    summary_lines: tuple[str, ...]


def _root_for_drive(drive: str, root_overrides: Mapping[str, str] | None = None) -> str:
    normalized = normalize_drive(drive)
    if root_overrides:
        for key, value in root_overrides.items():
            if normalize_drive(str(key)) == normalized or str(key).strip() == drive:
                return os.path.abspath(os.fspath(value))
    return normalized + "\\" if os.name == "nt" else os.getcwd()


def capture_drive_space(
    selected_drives: tuple[str, ...] | list[str] | None = None,
    *,
    root_overrides: Mapping[str, str] | None = None,
) -> tuple[DriveSpaceSnapshot, ...]:
    system_drive = normalize_drive(os.environ.get("SystemDrive", "C:"))
    raw = tuple(str(item) for item in (selected_drives or ()) if str(item).strip())
    drives = order_selected_drives(raw, system_drive)
    captured = datetime.now(timezone.utc).isoformat()
    snapshots: list[DriveSpaceSnapshot] = []
    for drive in drives:
        root = _root_for_drive(drive, root_overrides)
        try:
            usage = shutil.disk_usage(root)
            total = max(0, int(usage.total))
            free = min(total, max(0, int(usage.free))) if total else 0
            snapshots.append(
                DriveSpaceSnapshot(
                    drive=normalize_drive(drive),
                    total_bytes=total,
                    free_bytes=free,
                    used_bytes=max(0, total - free),
                    captured_utc=captured,
                    status="ok" if total > 0 else "unknown",
                    detail="드라이브 사용량 메타데이터 조회",
                )
            )
        except (OSError, ValueError) as exc:
            snapshots.append(
                DriveSpaceSnapshot(
                    drive=normalize_drive(drive),
                    total_bytes=0,
                    free_bytes=0,
                    used_bytes=0,
                    captured_utc=captured,
                    status="error",
                    detail=f"사용량 조회 실패: {exc}",
                )
            )
    return tuple(snapshots)


def compare_drive_space(
    before: tuple[DriveSpaceSnapshot, ...] | list[DriveSpaceSnapshot],
    after: tuple[DriveSpaceSnapshot, ...] | list[DriveSpaceSnapshot],
    *,
    elapsed_seconds: float = 0.0,
) -> SpaceDeltaResult:
    before_tuple = tuple(before or ())
    after_tuple = tuple(after or ())
    before_map = {normalize_drive(item.drive): item for item in before_tuple}
    after_map = {normalize_drive(item.drive): item for item in after_tuple}
    order = list(dict.fromkeys([*before_map.keys(), *after_map.keys()]))
    deltas: list[DriveSpaceDelta] = []
    lines = [
        "💽 [전후 드라이브 공간 변화] 드라이브 메타데이터 비교",
        "  - 정리 전·후의 여유 공간을 비교한 값이며, 다른 프로세스의 변화가 포함될 수 있습니다.",
    ]
    has_error = False
    for drive in order:
        old = before_map.get(drive)
        new = after_map.get(drive)
        if old is None or new is None or old.status != "ok" or new.status != "ok":
            has_error = True
            detail = (new or old).detail if (new or old) else "스냅샷 없음"
            delta = DriveSpaceDelta(drive, old, new, 0, 0, "unknown", detail)
            deltas.append(delta)
            lines.append(f"  - {drive}: 확인 제한 / {detail}")
            continue
        free_delta = int(new.free_bytes - old.free_bytes)
        used_delta = int(new.used_bytes - old.used_bytes)
        if free_delta > 0:
            summary = f"여유 공간 {format_size(free_delta)} 증가"
        elif free_delta < 0:
            summary = f"여유 공간 {format_size(abs(free_delta))} 감소·환경 변화 포함"
        else:
            summary = "여유 공간 변화 없음"
        deltas.append(DriveSpaceDelta(drive, old, new, free_delta, used_delta, "ok", summary))
        sign = "+" if free_delta > 0 else "-" if free_delta < 0 else "±"
        lines.append(f"  - {drive}: {sign}{format_size(abs(free_delta))} / {summary}")
    if not deltas:
        lines.append("  - 비교할 드라이브 스냅샷이 없습니다.")
        has_error = True
    lines.append("")
    return SpaceDeltaResult(
        before=before_tuple,
        after=after_tuple,
        deltas=tuple(deltas),
        elapsed_seconds=max(0.0, float(elapsed_seconds)),
        final_state="warn" if has_error else "done",
        summary_lines=tuple(lines),
    )


def measure_space_delta(
    selected_drives: tuple[str, ...] | list[str] | None,
    *,
    before: tuple[DriveSpaceSnapshot, ...] | list[DriveSpaceSnapshot] | None = None,
    root_overrides: Mapping[str, str] | None = None,
) -> SpaceDeltaResult:
    started = time.monotonic()
    before_snapshot = tuple(before or capture_drive_space(selected_drives, root_overrides=root_overrides))
    after_snapshot = capture_drive_space(selected_drives, root_overrides=root_overrides)
    result = compare_drive_space(before_snapshot, after_snapshot, elapsed_seconds=time.monotonic() - started)
    return result


def recovered_bytes(result: SpaceDeltaResult | None) -> int:
    if result is None:
        return 0
    return sum(max(0, int(item.free_delta_bytes)) for item in result.deltas)
