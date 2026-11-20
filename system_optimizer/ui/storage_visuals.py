from __future__ import annotations

"""Read-only drive-capacity visualisation for the production UI.

The chart deliberately stays in the UI layer. It consumes the immutable
diagnostic/space-recovery results already produced by the core and never
recalculates disk usage by walking the filesystem. The ring has a small
shadow/highlight for visual depth, but remains a flat proportionally accurate
donut so that a user can compare drives without a perspective illusion.
"""

from dataclasses import dataclass
import tkinter as tk
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:  # pragma: no cover - optional visual enhancement fallback
    Image = ImageDraw = ImageTk = None

from system_optimizer.config import (
    COLORS,
    STORAGE_SPACE_CRITICAL_PERCENT,
    STORAGE_SPACE_OBSERVE_PERCENT,
    STORAGE_SPACE_WARNING_PERCENT,
)
from importlib import import_module as _import_module
from system_optimizer.ui.localization import normalize_language, tr
from system_optimizer.utils.filesystem import format_size


STATUS_LABELS = {
    "healthy": "양호",
    "observe": "관찰",
    "warning": "주의",
    "critical": "위험",
    "unknown": "확인 제한",
}

STATUS_COLORS = {
    "healthy": COLORS["success"],
    "observe": COLORS["accent"],
    "warning": COLORS["accent_dark"],
    "critical": COLORS["warning"],
    "unknown": COLORS["idle"],
}
STATUS_LABELS_EN = {
    "healthy": "Healthy",
    "observe": "Observe",
    "warning": "Warning",
    "critical": "Critical",
    "unknown": "Unavailable",
}

# Capacity ratio colors intentionally stay independent from health status.
# The reference design uses blue for used space and green for free space;
# warning/critical state remains visible as a separate status label.
CAPACITY_USED_COLOR = "#188FE5"
CAPACITY_USED_DARK = "#0D5FA7"
CAPACITY_USED_HIGHLIGHT = "#61C4F4"
CAPACITY_FREE_COLOR = "#55D81B"
CAPACITY_FREE_DARK = "#2C9010"
CAPACITY_FREE_HIGHLIGHT = "#9AF05E"
CAPACITY_RING_SHADOW = "#AFC0CF"


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    value = str(color or "").strip().lstrip("#")
    if len(value) != 6:
        return (0, 0, 0)
    try:
        return tuple(int(value[i:i+2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (0, 0, 0)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb)


def _mix(color_a: str, color_b: str, ratio: float) -> str:
    ratio = _clamp(_float(ratio), 0.0, 1.0)
    a = _hex_to_rgb(color_a)
    b = _hex_to_rgb(color_b)
    return _rgb_to_hex(tuple(round(a[i] + (b[i] - a[i]) * ratio) for i in range(3)))



def build_capacity_donut_photo(
    master: tk.Misc,
    *,
    used_percent: float,
    width: int = 180,
    height: int = 112,
    surface_color: str | None = None,
    supersample: int = 5,
):
    """Return a high-quality 3D donut PhotoImage for reusable drive cards.

    Pillow renders at a larger resolution and downsamples with LANCZOS so the
    small desktop card remains smooth at 100/125/150% DPI. ``None`` signals the
    caller to use its vector fallback when Pillow is unavailable.
    """
    if Image is None or ImageDraw is None or ImageTk is None:
        return None
    scale = max(3, min(8, int(supersample)))
    width = max(80, int(width))
    height = max(52, int(height))
    img = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx = width * scale // 2
    cy = int(height * scale * 0.40)
    outer_rx = int(width * scale * 0.40)
    outer_ry = int(height * scale * 0.29)
    inner_rx = int(outer_rx * 0.46)
    inner_ry = int(outer_ry * 0.42)
    depth = max(12, int(height * scale * 0.13))
    surface = surface_color or COLORS["surface"]

    top_box = [cx - outer_rx, cy - outer_ry, cx + outer_rx, cy + outer_ry]
    base_box = [top_box[0], top_box[1] + depth, top_box[2], top_box[3] + depth]
    inner_top = [cx - inner_rx, cy - inner_ry, cx + inner_rx, cy + inner_ry]
    inner_base = [inner_top[0], inner_top[1] + depth, inner_top[2], inner_top[3] + depth]

    used_angle = max(0.0, min(359.4, float(used_percent) * 3.6))
    start_angle = -90.0
    shadow_fill = (*_hex_to_rgb(CAPACITY_RING_SHADOW), 62)
    draw.ellipse(
        [top_box[0] + 8, base_box[1] + 12, top_box[2] - 8, base_box[3] + 7],
        fill=shadow_fill,
    )

    free_side = _mix(CAPACITY_FREE_DARK, "#103814", 0.14)
    used_side = _mix(CAPACITY_USED_DARK, "#0A3E6F", 0.16)
    draw.pieslice(base_box, start=0, end=360, fill=free_side, outline=free_side)
    if used_angle > 0:
        draw.pieslice(base_box, start=start_angle, end=start_angle + used_angle, fill=used_side, outline=used_side)
    draw.ellipse(inner_base, fill=(*_hex_to_rgb(surface), 255), outline=(*_hex_to_rgb(surface), 255))

    draw.pieslice(top_box, start=0, end=360, fill=CAPACITY_FREE_COLOR, outline=CAPACITY_FREE_COLOR)
    if used_angle > 0:
        draw.pieslice(top_box, start=start_angle, end=start_angle + used_angle, fill=CAPACITY_USED_COLOR, outline=CAPACITY_USED_COLOR)
    draw.ellipse(inner_top, fill=(*_hex_to_rgb(surface), 255), outline=(*_hex_to_rgb(surface), 255))

    line_w = max(3, scale)
    draw.arc(
        [top_box[0] + 7, top_box[1] + 7, top_box[2] - 7, top_box[3] - 7],
        start=186,
        end=314,
        fill=_mix(CAPACITY_USED_HIGHLIGHT, "#FFFFFF", 0.28),
        width=line_w,
    )
    free_start = start_angle + used_angle + 8
    free_end = free_start + max(18, int((360.0 - used_angle) * 0.30))
    draw.arc(
        [top_box[0] + 10, top_box[1] + 9, top_box[2] - 10, top_box[3] - 10],
        start=free_start,
        end=free_end,
        fill=_mix(CAPACITY_FREE_HIGHLIGHT, "#FFFFFF", 0.18),
        width=line_w,
    )
    rim_color = _mix(surface, CAPACITY_USED_DARK, 0.20)
    draw.arc(inner_top, start=0, end=360, fill=rim_color, width=max(2, scale - 1))

    small = img.resize((width, height), resample=Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(small, master=master)

def build_capacity_flat_donut_photo(
    master: tk.Misc,
    *,
    used_percent: float,
    width: int = 164,
    height: int = 116,
    surface_color: str | None = None,
    supersample: int = 5,
):
    """Return the flat dashboard donut used by CLEANER-v3.7.0-CURRENT.

    The legacy drive-analysis cards intentionally keep the shallow 3D donut.
    The main dashboard uses a circular two-colour ring to match the approved
    Current UI Target and to avoid perspective distortion in the detail pane.
    """
    if Image is None or ImageDraw is None or ImageTk is None:
        return None
    scale = max(3, min(8, int(supersample)))
    width = max(88, int(width))
    height = max(72, int(height))
    canvas_w, canvas_h = width * scale, height * scale
    img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    diameter = min(width, height) - 10
    ring = max(10, int(diameter * 0.18))
    left = (width - diameter) // 2
    top = (height - diameter) // 2
    bbox = [sc * scale for sc in (left, top, left + diameter, top + diameter)]
    line_w = ring * scale
    surface = surface_color or COLORS["surface"]
    used_angle = _clamp(_float(used_percent), 0.0, 100.0) * 3.6

    # A very light outline keeps the ring crisp on white cards without the
    # pseudo-3D extrusion used by legacy capacity cards.
    outline_box = [v - scale for v in bbox]
    draw.ellipse(outline_box, outline=(*_hex_to_rgb("#D9E6F1"), 255), width=max(1, scale))
    draw.arc(bbox, start=-90, end=270, fill=CAPACITY_FREE_COLOR, width=line_w)
    if used_angle > 0.0:
        draw.arc(bbox, start=-90, end=-90 + used_angle, fill=CAPACITY_USED_COLOR, width=line_w)

    inner_d = max(8, diameter - ring * 2)
    inner_left = (width - inner_d) // 2
    inner_top = (height - inner_d) // 2
    inner_box = [v * scale for v in (inner_left, inner_top, inner_left + inner_d, inner_top + inner_d)]
    draw.ellipse(inner_box, fill=(*_hex_to_rgb(surface), 255))

    small = img.resize((width, height), resample=Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(small, master=master)


def _status_label(status: str, language: Any = "ko") -> str:
    labels = STATUS_LABELS_EN if normalize_language(language) == "en" else STATUS_LABELS
    return labels.get(status, labels["unknown"])


def _status_color(status: str) -> str:
    # Resolve colors at draw time so a high-contrast toggle immediately
    # updates the ring and status text.
    return {
        "healthy": COLORS["success"],
        "observe": COLORS["accent"],
        "warning": COLORS["accent_dark"],
        "critical": COLORS["warning"],
        "unknown": COLORS["idle"],
    }.get(status, COLORS["idle"])


@dataclass(frozen=True)
class DriveCapacityView:
    """Small, display-ready capacity record shared by chart and tooltip."""

    drive: str
    total_bytes: int
    free_bytes: int
    used_bytes: int
    used_percent: float
    free_percent: float
    reclaimable_bytes: int = 0
    status: str = "unknown"
    file_system: str = ""
    system_volume: bool = False
    scan_status: str = ""
    free_delta_bytes: int = 0


def _integer(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _drive_key(value: Any) -> str:
    return str(value or "").strip().rstrip("\\/").upper()


def _derived_status(total_bytes: int, free_bytes: int) -> str:
    if total_bytes <= 0:
        return "unknown"
    free_percent = free_bytes / total_bytes * 100.0
    if free_percent <= STORAGE_SPACE_CRITICAL_PERCENT:
        return "critical"
    if free_percent <= STORAGE_SPACE_WARNING_PERCENT:
        return "warning"
    if free_percent <= STORAGE_SPACE_OBSERVE_PERCENT:
        return "observe"
    return "healthy"


def _normal_status(value: Any, total_bytes: int, free_bytes: int) -> str:
    status = str(value or "").strip().lower()
    aliases = {"normal": "healthy", "done": "healthy", "ok": "healthy"}
    status = aliases.get(status, status)
    return status if status in STATUS_LABELS else _derived_status(total_bytes, free_bytes)


def capacity_ring_values(used_percent: float) -> tuple[float, float]:
    """Return a clamped ratio and arc extent for deterministic chart tests."""
    percent = _clamp(_float(used_percent), 0.0, 100.0)
    ratio = percent / 100.0
    # A tiny gap keeps a full ring visually distinct from the background ring.
    extent = -359.9 if ratio >= 0.9995 else -(ratio * 360.0)
    return ratio, extent


def build_capacity_views(
    diagnostics: Any = None,
    space_recovery: Any = None,
    space_delta: Any = None,
) -> tuple[DriveCapacityView, ...]:
    """Merge volume diagnostics and reclaimable-space reports by drive.

    Diagnostics supplies the system-volume marker and filesystem name. The
    space-recovery report contributes the reclaimable estimate. If only one
    feature was selected, its available report still renders a useful card.
    """
    records: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def ensure(drive: Any) -> dict[str, Any] | None:
        key = _drive_key(drive)
        if not key:
            return None
        if key not in records:
            records[key] = {
                "drive": key,
                "total_bytes": 0,
                "free_bytes": 0,
                "reclaimable_bytes": 0,
                "status": "unknown",
                "file_system": "",
                "system_volume": False,
                "scan_status": "",
                "free_delta_bytes": 0,
            }
            order.append(key)
        return records[key]

    for volume in tuple(getattr(diagnostics, "volumes", ()) or ()):
        total = _integer(getattr(volume, "total_bytes", 0))
        free = _integer(getattr(volume, "free_bytes", 0))
        if total:
            free = min(total, free)
        record = ensure(getattr(volume, "drive", ""))
        if record is None:
            continue
        record.update(
            {
                "total_bytes": total,
                "free_bytes": free,
                "status": _normal_status(getattr(volume, "space_status", ""), total, free),
                "file_system": str(getattr(volume, "file_system", "") or ""),
                "system_volume": bool(getattr(volume, "system_volume", False)),
                "scan_status": "진단 완료",
            }
        )

    for report in tuple(getattr(space_recovery, "reports", ()) or ()):
        total = _integer(getattr(report, "total_bytes", 0))
        free = _integer(getattr(report, "free_bytes", 0))
        if total:
            free = min(total, free)
        record = ensure(getattr(report, "drive", ""))
        if record is None:
            continue
        if record["total_bytes"] <= 0 and total > 0:
            record["total_bytes"] = total
            record["free_bytes"] = free
        record["reclaimable_bytes"] = max(record["reclaimable_bytes"], _integer(getattr(report, "reclaimable_bytes", 0)))
        if record["status"] == "unknown":
            record["status"] = _normal_status(getattr(report, "space_status", ""), total, free)
        record["scan_status"] = str(getattr(report, "scan_status", "") or record["scan_status"])

    for delta in tuple(getattr(space_delta, "deltas", ()) or ()):
        record = ensure(getattr(delta, "drive", ""))
        if record is not None:
            record["free_delta_bytes"] = int(getattr(delta, "free_delta_bytes", 0) or 0)

    views: list[DriveCapacityView] = []
    for key in order:
        record = records[key]
        total = _integer(record["total_bytes"])
        free = min(total, _integer(record["free_bytes"])) if total else 0
        used = max(0, total - free)
        free_percent = free / total * 100.0 if total else 0.0
        used_percent = 100.0 - free_percent if total else 0.0
        status = _normal_status(record["status"], total, free)
        views.append(
            DriveCapacityView(
                drive=key,
                total_bytes=total,
                free_bytes=free,
                used_bytes=used,
                used_percent=_clamp(used_percent, 0.0, 100.0),
                free_percent=_clamp(free_percent, 0.0, 100.0),
                reclaimable_bytes=_integer(record["reclaimable_bytes"]),
                status=status,
                file_system=str(record["file_system"] or ""),
                system_volume=bool(record["system_volume"]),
                scan_status=str(record["scan_status"] or ""),
                free_delta_bytes=int(record["free_delta_bytes"] or 0),
            )
        )
    return tuple(views)


def _view_tooltip(view: DriveCapacityView, language: Any = "ko") -> str:
    total = format_size(view.total_bytes) if view.total_bytes else tr("unknown_capacity", language)
    free = format_size(view.free_bytes) if view.total_bytes else tr("unknown_capacity", language)
    used = format_size(view.used_bytes) if view.total_bytes else tr("unknown_capacity", language)
    reclaimable = format_size(view.reclaimable_bytes)
    system = f" / {tr('system_volume', language)}" if view.system_volume else ""
    filesystem = f" / {view.file_system}" if view.file_system else ""
    delta = tr("no_change", language)
    if view.free_delta_bytes > 0:
        delta = f"+{format_size(view.free_delta_bytes)}"
    elif view.free_delta_bytes < 0:
        delta = f"-{format_size(abs(view.free_delta_bytes))}"
    return (
        f"{view.drive}{system}{filesystem}\n"
        f"{tr('total', language)} {total} · {tr('used', language)} {used} ({view.used_percent:.1f}%)\n"
        f"{tr('free', language)} {free} ({view.free_percent:.1f}%)\n"
        f"{tr('reclaimable', language)} {reclaimable} · {tr('status', language)} {_status_label(view.status, language)}\n"
        f"{tr('before_after', language)} {delta}"
    )





def update_capacity_dashboard(
    app: Any,
    diagnostics: Any = None,
    space_recovery: Any = None,
    space_delta: Any = None,
) -> None:
    dashboard = getattr(app, "capacity_dashboard", None)
    if dashboard is not None:
        dashboard.set_results(diagnostics, space_recovery, space_delta)


def __getattr__(name: str):
    if name == "DriveCapacityDashboard":
        module = _import_module("system_optimizer.ui.drive_capacity_dashboard")
        return module.DriveCapacityDashboard
    raise AttributeError(name)
