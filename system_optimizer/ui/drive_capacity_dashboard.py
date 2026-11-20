from __future__ import annotations

import tkinter as tk
from typing import Any

from system_optimizer.config import COLORS
from system_optimizer.ui.current_ui_contract import (
    CAPACITY_CARD_GAP,
    CAPACITY_CARD_WIDTH,
    CAPACITY_CONTROL_CARD_WIDTH,
    CAPACITY_CONTROL_CHART_HEIGHT,
    CAPACITY_CONTROL_RING_DIAMETER,
    CAPACITY_CONTROL_RING_WIDTH,
    CAPACITY_CHART_EMPTY_HEIGHT,
    CAPACITY_CHART_HEIGHT,
    CAPACITY_RING_DIAMETER,
    CAPACITY_RING_WIDTH,
)
from system_optimizer.ui.tooltips import Tooltip
from system_optimizer.ui.localization import normalize_language, tr
from system_optimizer.utils.filesystem import format_size
from system_optimizer.ui.storage_visuals import (
    DriveCapacityView,
    CAPACITY_FREE_COLOR, CAPACITY_FREE_DARK, CAPACITY_FREE_HIGHLIGHT,
    CAPACITY_RING_SHADOW, CAPACITY_USED_COLOR, CAPACITY_USED_DARK, CAPACITY_USED_HIGHLIGHT,
    _status_color, _status_label, _view_tooltip, build_capacity_donut_photo,
    build_capacity_views, capacity_ring_values,
)


class DriveCapacityDashboard(tk.Frame):
    """Multi-drive donut dashboard used by the summary or control panel.

    ``compact=True`` is the production control-panel presentation.  It keeps
    the same immutable views and accessibility summary, but deliberately
    avoids a horizontal scrollbar: the sidebar is a quick-status surface, so
    it shows the system/primary drive and exposes all additional drives in the
    tooltip/report instead of adding a cramped control strip.
    """

    def __init__(self, parent: tk.Widget, *, compact: bool = False) -> None:
        super().__init__(parent, bg=COLORS["surface"], bd=0, highlightthickness=0)
        self.compact = bool(compact)
        self._card_width = CAPACITY_CONTROL_CARD_WIDTH if self.compact else CAPACITY_CARD_WIDTH
        self._chart_height = CAPACITY_CONTROL_CHART_HEIGHT if self.compact else CAPACITY_CHART_HEIGHT
        self._ring_diameter = CAPACITY_CONTROL_RING_DIAMETER if self.compact else CAPACITY_RING_DIAMETER
        self._ring_width = CAPACITY_CONTROL_RING_WIDTH if self.compact else CAPACITY_RING_WIDTH
        self._views: tuple[DriveCapacityView, ...] = ()
        self._hover_index: int | None = None
        self._redraw_after_id: str | None = None
        self._last_render_key = None
        self._language_var = None
        self._language_trace_id = None
        self._image_refs: list[Any] = []

        header = tk.Frame(self, bg=COLORS["surface"], bd=0, highlightthickness=0)
        header.pack(fill="x", pady=(0, 1 if self.compact else 3))
        self._title_label = tk.Label(
            header,
            text=tr("capacity_title"),
            bg=COLORS["surface"],
            fg=COLORS["header"],
            font=("Malgun Gothic", 8 if self.compact else 9, "bold"),
            anchor="w",
        )
        self._title_label.pack(side="left")
        self._subtitle_label = tk.Label(
            header,
            text=tr("capacity_subtitle"),
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Malgun Gothic", 8),
            anchor="e",
        )
        if not self.compact:
            self._subtitle_label.pack(side="right")

        chart_frame = tk.Frame(self, bg=COLORS["surface"], bd=0, highlightthickness=0)
        chart_frame.pack(fill="x", expand=False)
        chart_frame.grid_columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            chart_frame,
            height=CAPACITY_CHART_EMPTY_HEIGHT,
            bg=COLORS["surface"],
            highlightthickness=0,
            bd=0,
            relief="flat",
            xscrollincrement=8,
        )
        self.canvas.grid(row=0, column=0, sticky="ew")
        self.scrollbar = None
        if not self.compact:
            self.scrollbar = tk.Scrollbar(
                chart_frame,
                orient="horizontal",
                command=self.canvas.xview,
                bg=COLORS["panel"],
                troughcolor=COLORS["panel"],
                activebackground=COLORS["primary"],
                highlightthickness=0,
                bd=0,
            )
            self.scrollbar.grid(row=1, column=0, sticky="ew", pady=(1, 0))
            self.canvas.configure(xscrollcommand=self.scrollbar.set)
            self.scrollbar.grid_remove()

        self._accessible_var = tk.StringVar(value="접근성 요약: 검사 후 드라이브별 사용·여유·전후 변화가 표시됩니다.")
        self._accessible_label = tk.Label(
            self,
            textvariable=self._accessible_var,
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Malgun Gothic", 7 if self.compact else 8),
            anchor="w",
            justify="left",
            # The compact label remains a focusable screen-reader summary,
            # but stays on one visual line so it cannot push the control
            # panel's management buttons outside the minimum window.
            wraplength=0 if self.compact else 960,
            height=1 if self.compact else 0,
            takefocus=True,
        )
        if not self.compact:
            self._accessible_label.pack(fill="x", pady=(2, 0))

        self.canvas.bind("<Configure>", self._queue_redraw, add="+")
        self.canvas.bind("<Motion>", self._on_motion, add="+")
        self.canvas.bind("<Leave>", self._on_leave, add="+")
        if not self.compact:
            self.canvas.bind("<Shift-MouseWheel>", self._on_shift_wheel, add="+")
            self.canvas.bind("<Button-4>", lambda _event: self.canvas.xview_scroll(-1, "units"), add="+")
            self.canvas.bind("<Button-5>", lambda _event: self.canvas.xview_scroll(1, "units"), add="+")
        self._tooltip = Tooltip(self.canvas, text_getter=self._tooltip_text, delay_ms=550, wraplength=430)
        self.set_results()

    def set_language_var(self, language_var: Any = None) -> None:
        if language_var is self._language_var:
            self._refresh_language()
            return
        self._language_var = language_var
        if language_var is not None:
            try:
                self._language_trace_id = language_var.trace_add("write", lambda *_args: self._refresh_language())
            except Exception:
                self._language_trace_id = None
        self._refresh_language()

    def _refresh_language(self) -> None:
        language = self._language_var.get() if self._language_var is not None else "ko"
        try:
            self._title_label.configure(text=tr("capacity_title", language))
            self._subtitle_label.configure(text=tr("capacity_subtitle", language))
        except tk.TclError:
            return
        self._update_accessible_summary()
        self._queue_redraw()

    def _update_accessible_summary(self) -> None:
        language = self._language_var.get() if self._language_var is not None else "ko"
        if not self._views:
            text = f"{tr('capacity_title', language)}: {tr('capacity_empty', language)}"
            if self._accessible_var.get() != text:
                self._accessible_var.set(text)
            return
        parts = []
        for view in self._views:
            delta = tr("no_change", language)
            if view.free_delta_bytes > 0:
                delta = f"+{format_size(view.free_delta_bytes)}"
            elif view.free_delta_bytes < 0:
                delta = f"-{format_size(abs(view.free_delta_bytes))}"
            parts.append(
                f"{view.drive} {tr('used', language)} {view.used_percent:.1f}% / "
                f"{tr('free', language)} {view.free_percent:.1f}% / "
                f"{tr('before_after', language)} {delta} / "
                f"{_status_label(view.status, language)}"
            )
        text = f"{tr('accessibility_summary', language)}: " + " · ".join(parts)
        if self._accessible_var.get() != text:
            self._accessible_var.set(text)

    def set_results(self, diagnostics: Any = None, space_recovery: Any = None, space_delta: Any = None) -> None:
        views = build_capacity_views(diagnostics, space_recovery, space_delta)
        if views == self._views and self._last_render_key is not None:
            return
        self._views = views
        self._hover_index = None
        self._update_accessible_summary()
        self._queue_redraw()

    def _queue_redraw(self, _event: Any = None) -> None:
        if self._redraw_after_id is not None:
            return
        try:
            self._redraw_after_id = self.after_idle(self._redraw)
        except tk.TclError:
            self._redraw_after_id = None

    def _on_motion(self, event: Any) -> None:
        if not self._views:
            return
        x = self.canvas.canvasx(event.x)
        index = int((x - 8) // (self._card_width + CAPACITY_CARD_GAP))
        within = (x - 8) % (self._card_width + CAPACITY_CARD_GAP)
        new_index = index if 0 <= index < len(self._views) and within <= self._card_width else None
        if new_index != self._hover_index:
            self._hover_index = new_index
            self._queue_redraw()

    def _on_leave(self, _event: Any = None) -> None:
        if self._hover_index is not None:
            self._hover_index = None
            self._queue_redraw()

    def _on_shift_wheel(self, event: Any) -> str:
        direction = -1 if getattr(event, "delta", 0) > 0 else 1
        self.canvas.xview_scroll(direction, "units")
        return "break"

    def _tooltip_text(self) -> str:
        if not self._views:
            language = self._language_var.get() if self._language_var is not None else "ko"
            return tr("capacity_empty", language)
        language = self._language_var.get() if self._language_var is not None else "ko"
        if self.compact and len(self._views) > 1:
            return "\n\n".join(_view_tooltip(view, language) for view in self._views)
        index = self._hover_index if self._hover_index is not None else 0
        if not 0 <= index < len(self._views):
            index = 0
        return _view_tooltip(self._views[index], language)

    def _compact_primary_view(self) -> DriveCapacityView | None:
        if not self._views:
            return None
        for view in self._views:
            if view.system_volume:
                return view
        return self._views[0]

    def _redraw(self) -> None:
        self._redraw_after_id = None
        try:
            language = self._language_var.get() if self._language_var is not None else "ko"
            visible_width = max(1, self.canvas.winfo_width())
            render_key = (
                self._views,
                self._hover_index,
                normalize_language(language),
                visible_width,
                self.compact,
                tuple(COLORS.get(key, "") for key in ("surface", "panel", "border", "text", "muted", "primary", "success", "accent", "accent_dark", "warning", "idle")),
            )
            if render_key == self._last_render_key:
                return
            self._last_render_key = render_key
            self.canvas.delete("all")
            self._image_refs = []
            if not self._views:
                self.canvas.configure(height=CAPACITY_CHART_EMPTY_HEIGHT, scrollregion=(0, 0, max(1, visible_width), CAPACITY_CHART_EMPTY_HEIGHT))
                if self.scrollbar is not None:
                    self.scrollbar.grid_remove()
                self.canvas.create_text(
                    8,
                    CAPACITY_CHART_EMPTY_HEIGHT // 2,
                    text=tr(
                        "capacity_empty",
                        language,
                    ),
                    anchor="w",
                    fill=COLORS["muted"],
                    font=("Malgun Gothic", 8),
                )
                return

            self.canvas.configure(height=self._chart_height)
            if self.compact:
                # Sidebar compact mode is intentionally scrollbar-free. Fit a
                # single primary/system-drive card to the actual canvas width.
                self._card_width = max(180, visible_width - 16)
                self.canvas.configure(scrollregion=(0, 0, visible_width, self._chart_height))
                self.canvas.xview_moveto(0)
                primary = self._compact_primary_view()
                if primary is not None:
                    self._draw_card(0, primary)
            else:
                self._card_width = CAPACITY_CARD_WIDTH
                chart_width = 8 + len(self._views) * self._card_width + max(0, len(self._views) - 1) * CAPACITY_CARD_GAP + 8
                self.canvas.configure(scrollregion=(0, 0, chart_width, self._chart_height))
                if self.scrollbar is not None:
                    if chart_width > visible_width + 2:
                        self.scrollbar.grid()
                    else:
                        self.scrollbar.grid_remove()
                        self.canvas.xview_moveto(0)
                for index, view in enumerate(self._views):
                    self._draw_card(index, view)
        except tk.TclError:
            return

    def _draw_card(self, index: int, view: DriveCapacityView) -> None:
        left = 8 + index * (self._card_width + CAPACITY_CARD_GAP)
        top = 3 if self.compact else 4
        right = left + self._card_width
        bottom = top + self._chart_height - (4 if self.compact else 8)
        hover = index == self._hover_index
        border = COLORS["primary"] if hover else COLORS["border"]
        self.canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            fill=COLORS["surface"],
            outline=border,
            width=2 if hover else 1,
        )
        language = self._language_var.get() if self._language_var is not None else "ko"
        drive_label = view.drive if self.compact else f"{view.drive}{' · ' + tr('system_volume', language) if view.system_volume else ''}"
        self.canvas.create_text(
            left + 10,
            top + (10 if self.compact else 13),
            text=drive_label,
            anchor="w",
            fill=COLORS["text"],
            font=("Malgun Gothic", 8 if self.compact else 9, "bold"),
        )
        status = _status_label(view.status, language)
        status_color = _status_color(view.status)
        self.canvas.create_text(
            right - 10,
            top + (10 if self.compact else 13),
            text=status,
            anchor="e",
            fill=status_color,
            font=("Malgun Gothic", 8, "bold"),
        )

        total_text = format_size(view.total_bytes) if view.total_bytes else tr("unknown_capacity", language)
        used_text = format_size(view.used_bytes) if view.total_bytes else tr("unknown_capacity", language)
        free_text = format_size(view.free_bytes) if view.total_bytes else tr("unknown_capacity", language)
        reclaim_text = format_size(view.reclaimable_bytes)

        if self.compact:
            self._draw_compact_capacity_card(left, top, right, bottom, view, language)
            return

        # Full-size dashboard keeps the larger existing presentation.
        cx = left + 50
        cy = top + 73
        radius = self._ring_diameter / 2
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        shadow_box = (box[0], box[1] + 4, box[2], box[3] + 4)
        self.canvas.create_arc(
            *shadow_box,
            start=90,
            extent=359.9,
            style="arc",
            outline=COLORS["border"],
            width=self._ring_width + 2,
        )
        self.canvas.create_arc(
            *box,
            start=90,
            extent=359.9,
            style="arc",
            outline=COLORS["panel"],
            width=self._ring_width,
        )
        _ratio, extent = capacity_ring_values(view.used_percent)
        if view.total_bytes > 0 and extent:
            self.canvas.create_arc(
                *box,
                start=90,
                extent=extent,
                style="arc",
                outline=status_color if view.status != "healthy" else COLORS["primary"],
                width=self._ring_width,
            )
            self.canvas.create_arc(
                *box,
                start=90,
                extent=max(-18.0, extent * 0.18),
                style="arc",
                outline=COLORS["border"],
                width=2,
            )
        center_text = f"{tr('used', language)}\n{view.used_percent:.0f}%" if view.total_bytes else tr("unknown_capacity", language)
        self.canvas.create_text(
            cx,
            cy,
            text=center_text,
            justify="center",
            fill=COLORS["text"] if view.total_bytes else COLORS["muted"],
            font=("Malgun Gothic", 8, "bold"),
        )
        info_x = left + 91
        info = (
            f"{tr('total', language)}  {total_text}\n{tr('free', language)} {free_text}\n{tr('reclaimable', language)} {reclaim_text}"
        )
        self.canvas.create_text(
            info_x,
            top + 61,
            text=info,
            anchor="w",
            justify="left",
            fill=COLORS["text"],
            font=("Malgun Gothic", 8),
        )
        if view.total_bytes:
            if view.free_delta_bytes > 0:
                footer = f"{tr('before_after', language)} +{format_size(view.free_delta_bytes)}"
            elif view.free_delta_bytes < 0:
                footer = f"{tr('before_after', language)} -{format_size(abs(view.free_delta_bytes))}"
            else:
                footer = f"{tr('free', language)} {view.free_percent:.1f}%"
        else:
            footer = f"{tr('status', language)} · {status}"
        self.canvas.create_text(
            left + 10,
            bottom - 11,
            text=footer,
            anchor="w",
            fill=status_color,
            font=("Malgun Gothic", 8, "bold"),
        )

    def _draw_compact_capacity_card(self, left: int, top: int, right: int, bottom: int, view: DriveCapacityView, language: Any) -> None:
        total_text = format_size(view.total_bytes) if view.total_bytes else tr("unknown_capacity", language)
        used_text = format_size(view.used_bytes) if view.total_bytes else tr("unknown_capacity", language)
        free_text = format_size(view.free_bytes) if view.total_bytes else tr("unknown_capacity", language)
        reclaim_text = format_size(view.reclaimable_bytes)

        donut_x = left + 58
        donut_y = top + 42
        donut_width = 102
        donut_height = 64

        image = self._build_compact_donut_image(view, donut_width, donut_height)
        if image is not None:
            self._image_refs.append(image)
            self.canvas.create_image(donut_x, donut_y, image=image, anchor="center")
        else:
            self._draw_compact_capacity_fallback(left, top, view, language)
            return

        self.canvas.create_text(
            donut_x,
            donut_y - 2,
            text=f"{view.used_percent:.0f}%" if view.total_bytes else "?",
            justify="center",
            fill=COLORS["text"] if view.total_bytes else COLORS["muted"],
            font=("Malgun Gothic", 8, "bold"),
        )
        self.canvas.create_text(
            donut_x,
            donut_y + 10,
            text=tr("used", language),
            justify="center",
            fill=COLORS["muted"],
            font=("Malgun Gothic", 7, "bold"),
        )

        info_x = left + 118
        info_width = max(138, self._card_width - 130)
        used_pct = f"{view.used_percent:.0f}%" if view.total_bytes else "-"
        free_pct = f"{view.free_percent:.0f}%" if view.total_bytes else "-"

        self.canvas.create_rectangle(info_x, top + 18, info_x + 7, top + 25, fill=CAPACITY_USED_COLOR, outline="")
        self.canvas.create_text(
            info_x + 13,
            top + 21,
            text=f"{tr('used', language)} {used_pct} · {used_text}",
            width=info_width - 12,
            anchor="w",
            justify="left",
            fill=COLORS["text"],
            font=("Malgun Gothic", 7, "bold"),
        )
        self.canvas.create_rectangle(info_x, top + 33, info_x + 7, top + 40, fill=CAPACITY_FREE_COLOR, outline="")
        self.canvas.create_text(
            info_x + 13,
            top + 36,
            text=f"{tr('free', language)} {free_pct} · {free_text}",
            width=info_width - 12,
            anchor="w",
            justify="left",
            fill=COLORS["text"],
            font=("Malgun Gothic", 7, "bold"),
        )
        self.canvas.create_text(
            info_x,
            top + 52,
            text=f"{tr('total', language)} {total_text} · {tr('reclaimable', language)} {reclaim_text}",
            width=info_width,
            anchor="w",
            justify="left",
            fill=COLORS["muted"],
            font=("Malgun Gothic", 7),
        )

    def _build_compact_donut_image(self, view: DriveCapacityView, width: int, height: int):
        return build_capacity_donut_photo(
            self.canvas,
            used_percent=view.used_percent if view.total_bytes else 0.0,
            width=width,
            height=height,
            surface_color=COLORS["surface"],
            supersample=5,
        )

    def _draw_compact_capacity_fallback(self, left: int, top: int, view: DriveCapacityView, language: Any) -> None:
        cx = left + 45
        cy = top + 31
        outer_rx = 34
        outer_ry = 21
        inner_rx = 17
        inner_ry = 9
        depth = 7
        top_box = (cx - outer_rx, cy - outer_ry, cx + outer_rx, cy + outer_ry)
        base_box = (cx - outer_rx, cy - outer_ry + depth, cx + outer_rx, cy + outer_ry + depth)
        inner_top = (cx - inner_rx, cy - inner_ry, cx + inner_rx, cy + inner_ry)
        inner_base = (cx - inner_rx, cy - inner_ry + depth, cx + inner_rx, cy + inner_ry + depth)
        used_extent = 0.0
        if view.total_bytes:
            _ratio, used_extent = capacity_ring_values(view.used_percent)
        free_extent = -359.9 - used_extent if view.total_bytes else -359.9
        self.canvas.create_arc(*base_box, start=90, extent=359.9, style="pieslice", outline=CAPACITY_FREE_DARK if view.total_bytes else CAPACITY_RING_SHADOW, fill=CAPACITY_FREE_DARK if view.total_bytes else CAPACITY_RING_SHADOW)
        if view.total_bytes and used_extent:
            self.canvas.create_arc(*base_box, start=90, extent=used_extent, style="pieslice", outline=CAPACITY_USED_DARK, fill=CAPACITY_USED_DARK)
        self.canvas.create_oval(*inner_base, fill=COLORS["surface"], outline=COLORS["surface"])
        self.canvas.create_arc(*top_box, start=90, extent=359.9, style="pieslice", outline=CAPACITY_FREE_COLOR if view.total_bytes else COLORS["panel"], fill=CAPACITY_FREE_COLOR if view.total_bytes else COLORS["panel"])
        if view.total_bytes and used_extent:
            self.canvas.create_arc(*top_box, start=90, extent=used_extent, style="pieslice", outline=CAPACITY_USED_COLOR, fill=CAPACITY_USED_COLOR)
        self.canvas.create_oval(*inner_top, fill=COLORS["surface"], outline=COLORS["surface"])
        self.canvas.create_arc(*top_box, start=18, extent=122, style="arc", outline=CAPACITY_USED_HIGHLIGHT if view.total_bytes else COLORS["border"], width=2)
        if view.total_bytes and free_extent:
            self.canvas.create_arc(*top_box, start=102 + used_extent, extent=max(-34.0, free_extent * 0.32), style="arc", outline=CAPACITY_FREE_HIGHLIGHT, width=2)
        self.canvas.create_text(cx, cy - 2, text=f"{view.used_percent:.0f}%" if view.total_bytes else "?", justify="center", fill=COLORS["text"] if view.total_bytes else COLORS["muted"], font=("Malgun Gothic", 8, "bold"))
        self.canvas.create_text(cx, cy + 9, text=tr("used", language), justify="center", fill=COLORS["muted"], font=("Malgun Gothic", 7, "bold"))

