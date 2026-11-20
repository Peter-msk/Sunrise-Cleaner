from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Mapping

from system_optimizer.utils.filesystem import format_size


_PALETTE = (
    "#54A7E8",
    "#67C4C2",
    "#8A91E8",
    "#F0B35A",
    "#67B889",
    "#D982A4",
    "#6F9FB7",
    "#A39ACF",
    "#AAB5C1",
)
_CATEGORY_COLORS = {
    "디스크 이미지": "#8A91E8",
    "압축 파일": "#F0B35A",
    "동영상": "#54A7E8",
    "오디오": "#D982A4",
    "이미지": "#67C4C2",
    "문서": "#67B889",
    "실행 파일": "#6F9FB7",
    "설치 파일": "#A39ACF",
    "기타": "#AAB5C1",
}
_SHORT_LABELS = {
    "디스크 이미지": "디스크",
    "압축 파일": "압축",
    "동영상": "동영상",
    "오디오": "오디오",
    "이미지": "이미지",
    "문서": "문서",
    "실행 파일": "실행",
    "설치 파일": "설치",
    "기타": "기타",
}

_CATEGORY_BADGES = {
    "디스크 이미지": "디",
    "압축 파일": "압",
    "동영상": "동",
    "오디오": "음",
    "이미지": "이",
    "문서": "문",
    "실행 파일": "실",
    "설치 파일": "설",
    "기타": "기",
}


def short_category_label(label: str) -> str:
    """Return the label shared by the treemap and its always-visible legend."""
    text = str(label or "기타")
    return _SHORT_LABELS.get(text, text[:5])


def short_category_badge(label: str) -> str:
    """Return a compact one-character marker for small but visible treemap tiles."""
    text = str(label or "기타")
    return _CATEGORY_BADGES.get(text, short_category_label(text)[:1] or "·")


def category_color(label: str, values: Mapping[str, int]) -> str:
    """Resolve one category color consistently for tiles and legend swatches."""
    ordered = sorted(
        (str(name) for name, size in values.items() if int(size) > 0),
        key=lambda name: (-int(values[name]), name.casefold()),
    )
    index = ordered.index(str(label)) if str(label) in ordered else 0
    return _CATEGORY_COLORS.get(str(label), _PALETTE[index % len(_PALETTE)])


@dataclass(frozen=True)
class TreemapRect:
    label: str
    size_bytes: int
    x: float
    y: float
    width: float
    height: float


def _worst_aspect(areas: list[float], short_side: float) -> float:
    if not areas or short_side <= 0:
        return float("inf")
    total = sum(areas)
    minimum = min(areas)
    maximum = max(areas)
    side_squared = short_side * short_side
    return max(side_squared * maximum / (total * total), (total * total) / (side_squared * minimum))


def layout_treemap(values: Mapping[str, int], width: float, height: float) -> tuple[TreemapRect, ...]:
    """Squarify positive byte counts into responsive, area-proportional tiles."""
    width = max(0.0, float(width))
    height = max(0.0, float(height))
    entries = [
        (str(label), max(0, int(size)))
        for label, size in values.items()
        if str(label).strip() and int(size) > 0
    ]
    entries.sort(key=lambda item: (-item[1], item[0].casefold()))
    total = sum(size for _label, size in entries)
    if width <= 0 or height <= 0 or total <= 0:
        return ()

    remaining = [(label, size, width * height * size / total) for label, size in entries]
    x, y, remaining_width, remaining_height = 0.0, 0.0, width, height
    result: list[TreemapRect] = []
    while remaining and remaining_width > 0.01 and remaining_height > 0.01:
        short_side = min(remaining_width, remaining_height)
        row: list[tuple[str, int, float]] = []
        while remaining:
            candidate = remaining[0]
            current_areas = [item[2] for item in row]
            next_areas = current_areas + [candidate[2]]
            if not row or _worst_aspect(next_areas, short_side) <= _worst_aspect(current_areas, short_side):
                row.append(remaining.pop(0))
            else:
                break

        row_area = sum(item[2] for item in row)
        if remaining_width >= remaining_height:
            # The remaining height is the short side, so allocate a vertical
            # strip and split its height across this row. This is the key
            # squarify step that avoids turning every category into a thin
            # full-width horizontal band.
            strip_width = min(remaining_width, row_area / remaining_height)
            cursor_y = y
            for index, (label, size, area) in enumerate(row):
                tile_height = remaining_height - (cursor_y - y) if index == len(row) - 1 else area / max(strip_width, 0.01)
                result.append(TreemapRect(label, size, x, cursor_y, strip_width, tile_height))
                cursor_y += tile_height
            x += strip_width
            remaining_width = max(0.0, remaining_width - strip_width)
        else:
            strip_height = min(remaining_height, row_area / remaining_width)
            cursor_x = x
            for index, (label, size, area) in enumerate(row):
                tile_width = remaining_width - (cursor_x - x) if index == len(row) - 1 else area / max(strip_height, 0.01)
                result.append(TreemapRect(label, size, cursor_x, y, tile_width, strip_height))
                cursor_x += tile_width
            y += strip_height
            remaining_height = max(0.0, remaining_height - strip_height)
    return tuple(result)


class DriveFileTreemap(tk.Canvas):
    """Lightweight canvas treemap for the selected drive's scanned file types."""

    def __init__(self, master: tk.Misc, *, empty_text: str, **kwargs) -> None:
        super().__init__(
            master,
            bg="#F7FBFF",
            bd=0,
            highlightthickness=0,
            relief="flat",
            **kwargs,
        )
        self._empty_text = str(empty_text)
        self._values: dict[str, int] = {}
        self._file_count = 0
        self._scanned_bytes = 0
        self._has_result = False
        self._draw_after_id: str | None = None
        self._render_key: tuple[object, ...] | None = None
        self._render_count = 0
        self._detail_var: tk.StringVar | None = None
        self.bind("<Configure>", self._queue_draw, add="+")

    @property
    def render_count(self) -> int:
        return self._render_count

    def bind_detail(self, variable: tk.StringVar) -> None:
        self._detail_var = variable

    def clear(self, message: str | None = None) -> None:
        next_message = self._empty_text if message is None else str(message)
        if not self._values and self._file_count == 0 and self._scanned_bytes == 0 and not self._has_result and next_message == self._empty_text:
            return
        self._values = {}
        self._file_count = 0
        self._scanned_bytes = 0
        self._has_result = False
        self._empty_text = next_message
        self._render_key = None
        self._queue_draw()

    def set_result(self, summary: object | None) -> None:
        if summary is None:
            self.clear()
            return
        source = getattr(summary, "bytes_by_type", ()) or ()
        if isinstance(source, Mapping):
            values = source
        else:
            values = dict(source)
        next_values = {
            str(label): max(0, int(size))
            for label, size in values.items()
            if str(label).strip() and int(size) > 0
        }
        next_file_count = max(0, int(getattr(summary, "file_count", 0) or 0))
        scanned_value = int(getattr(summary, "scanned_bytes", 0) or 0)
        next_scanned_bytes = max(0, scanned_value if scanned_value > 0 else sum(next_values.values()))
        if self._has_result and next_values == self._values and next_file_count == self._file_count and next_scanned_bytes == self._scanned_bytes:
            return
        self._values = next_values
        self._file_count = next_file_count
        self._scanned_bytes = next_scanned_bytes
        self._has_result = True
        self._empty_text = "분석된 파일 유형 정보가 없습니다."
        self._render_key = None
        self._queue_draw()

    def request_redraw(self) -> None:
        """Queue one redraw after layout changes settle, retaining cached data."""
        self._queue_draw()

    def _queue_draw(self, _event=None) -> None:
        if self._draw_after_id is not None:
            try:
                self.after_cancel(self._draw_after_id)
            except tk.TclError:
                pass
        try:
            self._draw_after_id = self.after_idle(self._draw)
        except tk.TclError:
            self._draw_after_id = None

    def _draw(self) -> None:
        self._draw_after_id = None
        width = max(1, int(self.winfo_width()))
        height = max(1, int(self.winfo_height()))
        key = (width, height, tuple(sorted(self._values.items())), self._file_count, self._has_result)
        if key == self._render_key:
            return
        self._render_key = key
        self._render_count += 1
        self.delete("all")

        values = {label: size for label, size in self._values.items() if size > 0}
        if not values:
            message = "분석된 파일이 없습니다." if self._has_result else self._empty_text
            self.create_text(
                width / 2,
                height / 2,
                text=message,
                fill="#64758A",
                font=("Malgun Gothic", 9),
                justify="center",
                width=max(120, width - 18),
            )
            if self._detail_var is not None:
                self._detail_var.set("분석된 파일 유형 크기 · -" if self._has_result else "파일 유형 분석 전")
            return

        padding = 3.0
        tiles = layout_treemap(values, max(1.0, width - padding * 2), max(1.0, height - padding * 2))
        for index, tile in enumerate(tiles):
            color = category_color(tile.label, values)
            left = padding + tile.x + 1
            top = padding + tile.y + 1
            right = padding + tile.x + tile.width - 1
            bottom = padding + tile.y + tile.height - 1
            if right <= left or bottom <= top:
                continue
            tag = f"tile_{index}"
            self.create_rectangle(left, top, right, bottom, fill=color, outline="#FFFFFF", width=1, tags=(tag,))
            tile_w = max(0.0, right - left)
            tile_h = max(0.0, bottom - top)
            if tile_w >= 42 and tile_h >= 20:
                short_label = short_category_label(tile.label)
                text = f"{short_label}\n{format_size(tile.size_bytes)}" if tile_w >= 78 and tile_h >= 36 else short_label
                font_size = 8 if tile_w < 86 or tile_h < 38 else 9
                self.create_text(
                    (left + right) / 2,
                    (top + bottom) / 2,
                    text=text,
                    fill="#16324A",
                    font=("Malgun Gothic", font_size, "bold"),
                    justify="center",
                    width=max(20, int(tile_w - 6)),
                    tags=(tag, "tile_label"),
                )
            elif tile_w >= 17 and tile_h >= 13:
                # Small categories used to become blank colored boxes.  Keep a
                # compact category badge visible without forcing a label that
                # would overflow the area-proportional tile.
                self.create_text(
                    (left + right) / 2,
                    (top + bottom) / 2,
                    text=short_category_badge(tile.label),
                    fill="#16324A",
                    font=("Malgun Gothic", 7, "bold"),
                    justify="center",
                    tags=(tag, "tile_badge"),
                )
            elif tile_w >= 6 and tile_h >= 6:
                radius = max(1.5, min(3.0, tile_w / 4.0, tile_h / 4.0))
                cx = (left + right) / 2
                cy = (top + bottom) / 2
                self.create_oval(
                    cx - radius, cy - radius, cx + radius, cy + radius,
                    fill="#FFFFFF", outline="#16324A", width=1,
                    tags=(tag, "tile_badge_dot"),
                )
            self.tag_bind(tag, "<Enter>", lambda _event, name=tile.label, size=tile.size_bytes: self._show_detail(name, size))
            self.tag_bind(tag, "<Leave>", lambda _event: self._show_summary())
        self._show_summary()

    def _show_detail(self, label: str, size_bytes: int) -> None:
        if self._detail_var is not None:
            total = sum(max(0, int(value)) for value in self._values.values())
            share = (size_bytes / total * 100.0) if total else 0.0
            self._detail_var.set(f"{label} · {format_size(size_bytes)} · {share:.1f}%")

    def _show_summary(self) -> None:
        if self._detail_var is not None:
            self._detail_var.set(f"파일 {self._file_count:,}개 · 전체 스캔 {format_size(self._scanned_bytes)}")

    def destroy(self) -> None:
        if self._draw_after_id is not None:
            try:
                self.after_cancel(self._draw_after_id)
            except tk.TclError:
                pass
            self._draw_after_id = None
        super().destroy()
