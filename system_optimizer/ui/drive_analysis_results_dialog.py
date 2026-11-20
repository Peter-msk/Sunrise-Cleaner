from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Any

from system_optimizer.config import COLORS
from system_optimizer.ui.drive_analysis_style import STYLE, status_color as _status_color
from system_optimizer.ui.popup_chrome import apply_build_test_window_visibility, bind_escape_to_close
from system_optimizer.ui.current_ui_contract import (
    FIXED_WINDOW_HEIGHT, FIXED_WINDOW_WIDTH,
    DRIVE_ANALYSIS_AUTO_WINDOW_RESIZE,
    DRIVE_ANALYSIS_INLINE_MIN_WORK_HEIGHT, DRIVE_ANALYSIS_INLINE_MIN_WORK_WIDTH,
    DRIVE_ANALYSIS_SMALL_SCREEN_SUMMARY_MODE,
)


class AllDriveAnalysisDialog(tk.Toplevel):
    """Scrollable-free full result viewer using max three columns and pagination."""

    def __init__(self, panel: "DriveAnalysisPanel") -> None:
        super().__init__(panel.app)
        apply_build_test_window_visibility(self, panel.app)
        self.panel = panel
        self.title("전체 드라이브 분석결과")
        self.transient(panel.app)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        bind_escape_to_close(self)
        self.page = 0
        self.status_labels: dict[str, tk.Label] = {}
        self.choice_buttons: dict[str, tuple[ttk.Button, ttk.Button]] = {}
        self.image_refs: list[object] = []

        root = tk.Frame(self, bg=COLORS["bg"], bd=0, highlightthickness=0)
        root.pack(fill="both", expand=True, padx=12, pady=10)
        header = tk.Frame(root, bg=COLORS["bg"], bd=0, highlightthickness=0)
        header.pack(fill="x", pady=(0, 8))
        tk.Label(
            header,
            text="전체 드라이브 분석결과",
            bg=COLORS["bg"],
            fg=COLORS["header"],
            font=("Malgun Gothic", 11, "bold"),
        ).pack(side="left")
        self.page_label = tk.Label(
            header,
            text="",
            bg=COLORS["bg"],
            fg=COLORS["muted"],
            font=("Malgun Gothic", 8),
        )
        self.page_label.pack(side="left", padx=(10, 0))
        ttk.Button(header, text="닫기", command=self.destroy).pack(side="right")
        self.run_cleanup_button = ttk.Button(
            header, text="선택 정리 실행", command=lambda: panel.app.run_selected_drive_cleanup(), state="disabled"
        )
        self.run_cleanup_button.pack(side="right", padx=(0, 5))

        self.prev_button = ttk.Button(header, text="이전", command=lambda: self._change_page(-1))
        self.next_button = ttk.Button(header, text="다음", command=lambda: self._change_page(1))
        self.next_button.pack(side="right", padx=(0, 5))
        self.prev_button.pack(side="right", padx=(0, 5))

        self.grid_frame = tk.Frame(
            root,
            bg=COLORS["surface"],
            bd=0,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        self.grid_frame.pack(fill="both", expand=True)
        self.render()
        self.after_idle(self._fit_geometry)

    def _work_area(self) -> tuple[int, int, int, int]:
        try:
            return tuple(int(v) for v in self.panel.app._screen_work_area())  # type: ignore[attr-defined]
        except Exception:
            return 0, 0, int(self.winfo_screenwidth()), int(self.winfo_screenheight())

    def _popup_columns(self) -> int:
        _x, _y, work_w, _work_h = self._work_area()
        if work_w < 760:
            return 1
        if work_w < 1000:
            return 2
        return STYLE.popup_max_columns

    def _page_size(self) -> int:
        # Keep the popup scroll-free. Small work areas use one card row per
        # page; larger desktop work areas may use two rows.
        _x, _y, _work_w, work_h = self._work_area()
        columns = self._popup_columns()
        rows = 1 if work_h < 900 else 2
        return max(1, columns * rows)

    def _change_page(self, delta: int) -> None:
        drives = self.panel.selected_drives()
        page_size = self._page_size()
        pages = max(1, math.ceil(len(drives) / page_size))
        self.page = max(0, min(pages - 1, self.page + delta))
        self.render()
        self.after_idle(self._fit_geometry)

    def render(self) -> None:
        for child in self.grid_frame.winfo_children():
            child.destroy()
        self.image_refs = []
        self.status_labels = {}
        self.choice_buttons = {}

        drives = self.panel.selected_drives()
        page_size = self._page_size()
        pages = max(1, math.ceil(len(drives) / page_size))
        if self.page >= pages:
            self.page = pages - 1
        start = self.page * page_size
        page_drives = drives[start : start + page_size]
        columns = min(self._popup_columns(), max(1, len(page_drives)))
        _x, _y, work_w, _work_h = self._work_area()
        popup_card_min = min(STYLE.popup_card_min_width, max(240, (work_w - 48) // max(1, columns)))
        for col in range(columns):
            self.grid_frame.grid_columnconfigure(col, weight=1, uniform="drive_popup", minsize=popup_card_min)
        rows = max(1, math.ceil(len(page_drives) / columns))
        for row in range(rows):
            self.grid_frame.grid_rowconfigure(row, weight=1)

        for index, drive in enumerate(page_drives):
            summary = self.panel.summary_for_drive(drive)
            card = self.panel._build_card(
                self.grid_frame,
                summary,
                status_registry=self.status_labels,
                button_registry=self.choice_buttons,
                image_registry=self.image_refs,
                popup=True,
            )
            row, col = divmod(index, columns)
            card.grid(
                row=row,
                column=col,
                sticky="nsew",
                padx=(STYLE.card_outer_x, STYLE.card_outer_x),
                pady=(STYLE.card_top_gap, STYLE.card_bottom_gap),
            )

        self.page_label.configure(text=f"{len(drives)}개 드라이브 · {self.page + 1}/{pages} 페이지")
        self.prev_button.configure(state="normal" if self.page > 0 else "disabled")
        self.next_button.configure(state="normal" if self.page < pages - 1 else "disabled")
        for drive in page_drives:
            self.render_choice_state(drive)
        self.run_cleanup_button.configure(state="normal" if self.panel.cleanup_drives() else "disabled")

    def render_choice_state(self, drive: str) -> None:
        buttons = self.choice_buttons.get(drive)
        if not buttons:
            return
        include, exclude = buttons
        active = bool(self.panel.choice_for_drive(drive))
        include.configure(state="disabled" if active else "normal")
        exclude.configure(state="normal" if active else "disabled")

    def update_status(self, drive: str, text: str, state: str) -> None:
        label = self.status_labels.get(drive)
        if label is not None:
            label.configure(text=text, fg=_status_color(state))

    def _fit_geometry(self) -> None:
        try:
            self.update_idletasks()
            x0, y0, work_w, work_h = self._work_area()
            margin = STYLE.auto_window_screen_margin
            max_w = max(1, work_w - margin)
            max_h = max(1, work_h - margin)
            floor_w = min(760, max_w)
            # Low-height laptop work areas should not reserve an oversized
            # empty card field. Keep enough room for one complete row while
            # retaining the larger desktop canvas at 900px+ work heights.
            floor_h = min(360 if work_h < 900 else 420, max_h)
            req_w = max(floor_w, self.winfo_reqwidth() + 8)
            req_h = max(floor_h, self.winfo_reqheight() + 8)
            width = min(req_w, max_w)
            height = min(req_h, max_h)
            x = x0 + max(0, (work_w - width) // 2)
            y = y0 + max(0, (work_h - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
            self.minsize(min(width, floor_w), min(height, floor_h))
        except tk.TclError:
            return

