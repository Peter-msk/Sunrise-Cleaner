from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Iterable

from system_optimizer.config import COLORS
from system_optimizer.core.drive_analysis_summary import DriveAnalysisSummary, build_drive_analysis_summary
from system_optimizer.ui.storage_visuals import build_capacity_donut_photo
from system_optimizer.ui.drive_analysis_style import STYLE, status_color as _status_color
from system_optimizer.ui.drive_analysis_results_dialog import AllDriveAnalysisDialog
from system_optimizer.ui.popup_chrome import apply_build_test_window_visibility, bind_escape_to_close
from system_optimizer.ui.current_ui_contract import (
    FIXED_WINDOW_HEIGHT, FIXED_WINDOW_WIDTH,
    DRIVE_ANALYSIS_AUTO_WINDOW_RESIZE,
    DRIVE_ANALYSIS_INLINE_MIN_WORK_HEIGHT, DRIVE_ANALYSIS_INLINE_MIN_WORK_WIDTH,
    DRIVE_ANALYSIS_SMALL_SCREEN_SUMMARY_MODE,
)
from system_optimizer.utils.filesystem import format_size




class DriveAnalysisPanel(tk.Frame):
    """Scroll-free bottom workspace for selected-drive analysis.

    Main window rules:
    - hidden until explicit drive selection;
    - one, two or three selected drives are shown in one row with equal columns;
    - when four or more drives are selected, only the first three are shown in
      the main window and a dedicated full-results popup exposes the rest;
    - no horizontal/vertical scrollbars are used in the main workspace.
    """

    def __init__(self, app, parent: tk.Widget) -> None:
        super().__init__(
            parent,
            bg=COLORS["border"],
            bd=0,
            highlightthickness=0,
        )
        self.app = app
        self._selected_drives: tuple[str, ...] = ()
        self._summaries: dict[str, DriveAnalysisSummary] = {}
        self._choices: dict[str, tk.BooleanVar] = {}
        self._image_refs: list[object] = []
        self._status_labels: dict[str, tk.Label] = {}
        self._choice_buttons: dict[str, tuple[ttk.Button, ttk.Button]] = {}
        self._user_activated = False
        self._all_dialog: AllDriveAnalysisDialog | None = None
        self._fit_after_id = None
        self._fitting_window = False
        self._summary_only = False
        envelope = getattr(app, "_screen_envelope", {}) or {}
        self._base_min_size = tuple(envelope.get("minimum", (FIXED_WINDOW_WIDTH, FIXED_WINDOW_HEIGHT)))

        self.panel_surface = tk.Frame(self, bg=COLORS["surface"], bd=0, highlightthickness=0)
        self.panel_surface.pack(fill="both", expand=True, padx=1, pady=1)
        header_bg = "#F2F6FA"
        # Header height follows actual font/button metrics so 125/150% DPI
        # cannot cut labels or button text.
        header = tk.Frame(self.panel_surface, bg=header_bg, bd=0, highlightthickness=0)
        header.pack(fill="x")
        self.header = header
        tk.Frame(header, width=4, bg=COLORS["primary_dark"], bd=0, highlightthickness=0).pack(side="left", fill="y")
        tk.Label(
            header,
            text="선택 드라이브 분석 결과",
            bg=header_bg,
            fg=COLORS["header"],
            font=("Malgun Gothic", 10, "bold"),
            anchor="w",
        ).pack(side="left", padx=(STYLE.section_header_x, 0), pady=STYLE.section_header_y)
        self.visible_summary_label = tk.Label(
            header,
            text="",
            bg=header_bg,
            fg=COLORS["muted"],
            font=("Malgun Gothic", 8),
            anchor="w",
        )
        self.visible_summary_label.pack(side="left", padx=(10, 0), pady=STYLE.section_header_y)

        header_button_kw = dict(
            font=("Malgun Gothic", 8, "bold"), padx=10, pady=5, bd=0, relief="flat", cursor="hand2",
            bg="#EAF4FF", fg=COLORS["header"], activebackground="#D8EBFB",
            activeforeground=COLORS["primary_dark"], highlightthickness=0,
        )
        self.run_cleanup_button = tk.Button(
            header, text="선택 드라이브 정리 실행",
            command=lambda: app.run_selected_drive_cleanup(), state="disabled",
            bg=COLORS["primary"], fg="#FFFFFF", activebackground=COLORS["primary_dark"], activeforeground="#FFFFFF",
            disabledforeground="#F3F7FB", **{k: v for k, v in header_button_kw.items() if k not in {"bg", "fg", "activebackground", "activeforeground"}},
        )
        self.run_cleanup_button.pack(side="right", padx=(0, STYLE.section_header_x), pady=STYLE.section_header_y)
        self.all_results_button = tk.Button(
            header, text="전체 분석결과", command=self.open_all_results, **header_button_kw,
        )
        self.all_results_button.pack(side="right", padx=(0, STYLE.header_action_gap), pady=STYLE.section_header_y)
        self.all_results_button.pack_forget()
        self.header_separator = tk.Frame(self.panel_surface, bg=COLORS["border"], height=1, bd=0, highlightthickness=0)
        self.header_separator.pack(fill="x")

        self.surface = tk.Frame(
            self.panel_surface,
            bg=COLORS["surface"],
            highlightthickness=0,
            bd=0,
        )
        self.surface.pack(fill="both", expand=True, padx=STYLE.section_body_x, pady=(0, STYLE.section_body_bottom))
        self.grid_frame = tk.Frame(self.surface, bg=COLORS["surface"], bd=0, highlightthickness=0)
        self.grid_frame.pack(fill="both", expand=True)

    def _show(self) -> None:
        if not self.winfo_ismapped():
            self.pack(fill="both", expand=True, pady=(STYLE.section_top_gap, 0))

    def _hide(self) -> None:
        if self.winfo_ismapped():
            self.pack_forget()
        self._close_all_dialog()
        try:
            self.app.minsize(*self._base_min_size)
        except tk.TclError:
            pass

    def _work_area(self) -> tuple[int, int, int, int]:
        try:
            return tuple(int(v) for v in self.app._screen_work_area())  # type: ignore[attr-defined]
        except Exception:
            return 0, 0, int(self.winfo_screenwidth()), int(self.winfo_screenheight())

    def _inline_details_allowed(self) -> bool:
        if not DRIVE_ANALYSIS_SMALL_SCREEN_SUMMARY_MODE:
            return True
        _x, _y, work_w, work_h = self._work_area()
        return (
            work_w >= DRIVE_ANALYSIS_INLINE_MIN_WORK_WIDTH
            and work_h >= DRIVE_ANALYSIS_INLINE_MIN_WORK_HEIGHT
        )

    def selected_drives(self) -> tuple[str, ...]:
        return self._selected_drives

    def visible_drives(self) -> tuple[str, ...]:
        return self._selected_drives[: STYLE.main_max_cards]

    def hidden_drive_count(self) -> int:
        return max(0, len(self._selected_drives) - STYLE.main_max_cards)

    def cleanup_drives(self) -> tuple[str, ...]:
        return tuple(drive for drive, var in self._choices.items() if bool(var.get()) and drive in self._selected_drives)

    def choice_for_drive(self, drive: str) -> bool:
        var = self._choices.get(drive)
        return bool(var.get()) if var is not None else False

    def summary_for_drive(self, drive: str) -> DriveAnalysisSummary:
        return self._summaries.get(drive) or build_drive_analysis_summary(drive, None, None)

    def on_user_drive_selection(self) -> None:
        self._user_activated = True
        drives = tuple(
            drive for drive, variable in getattr(self.app, "disk_health_drive_vars", {}).items() if bool(variable.get())
        )
        self.set_selected_drives(drives, user_activated=True)

    def set_selected_drives(self, drives: Iterable[str], *, user_activated: bool = False) -> None:
        if user_activated:
            self._user_activated = True
        normalized = tuple(dict.fromkeys(str(item).strip().upper().rstrip("\\") for item in drives if str(item).strip()))
        self._selected_drives = normalized
        for drive in normalized:
            self._choices.setdefault(drive, tk.BooleanVar(value=False))
        for drive, variable in self._choices.items():
            if drive not in normalized:
                variable.set(False)
        if not normalized or not self._user_activated:
            self._hide()
            return
        self._show()
        self._render()

    def clear_results(self) -> None:
        self._summaries = {}
        for var in self._choices.values():
            var.set(False)
        self._render()

    def set_results(self, diagnostics=None, space_recovery=None) -> None:
        self._summaries = {
            drive: build_drive_analysis_summary(drive, diagnostics, space_recovery)
            for drive in self._selected_drives
        }
        self._render()

    def set_cleanup_status(self, drive: str, text: str, state: str = "normal") -> None:
        drive = str(drive).upper().rstrip("\\")
        label = self._status_labels.get(drive)
        if label is not None:
            label.configure(text=text, fg=_status_color(state))
        dialog = self._live_all_dialog()
        if dialog is not None:
            dialog.update_status(drive, text, state)

    def _choice_changed(self) -> None:
        state = "normal" if self.cleanup_drives() else "disabled"
        self.run_cleanup_button.configure(state=state)
        dialog = self._live_all_dialog()
        if dialog is not None:
            dialog.run_cleanup_button.configure(state=state)

    def set_cleanup_choice(self, drive: str, value: bool) -> None:
        """Public Local-Owner API for selecting one drive for safe Temp/Cache cleanup."""
        drive = str(drive).strip().upper().rstrip("\\")
        if not drive or drive not in self._selected_drives:
            return
        var = self._choices.setdefault(drive, tk.BooleanVar(value=False))
        var.set(bool(value))
        self._choice_changed()
        self._render_choice_state(drive)
        dialog = self._live_all_dialog()
        if dialog is not None:
            dialog.render_choice_state(drive)

    def _set_choice(self, drive: str, value: bool) -> None:
        # Compatibility wrapper for the card-local buttons. External owners use
        # set_cleanup_choice() instead of reaching into this private method.
        self.set_cleanup_choice(drive, value)

    def _render_choice_state(self, drive: str) -> None:
        buttons = self._choice_buttons.get(drive)
        if not buttons:
            return
        include, exclude = buttons
        active = bool(self._choices[drive].get())
        include.configure(state="disabled" if active else "normal")
        exclude.configure(state="normal" if active else "disabled")

    def open_all_results(self) -> None:
        if len(self._selected_drives) <= STYLE.main_max_cards and not self._summary_only:
            return
        dialog = self._live_all_dialog()
        if dialog is None:
            dialog = AllDriveAnalysisDialog(self)
            self._all_dialog = dialog
        else:
            dialog.render()
        try:
            dialog.deiconify()
            dialog.lift()
            dialog.focus_force()
        except tk.TclError:
            return

    def _live_all_dialog(self) -> AllDriveAnalysisDialog | None:
        dialog = self._all_dialog
        try:
            if dialog is not None and dialog.winfo_exists():
                return dialog
        except tk.TclError:
            pass
        self._all_dialog = None
        return None

    def _close_all_dialog(self) -> None:
        dialog = self._live_all_dialog()
        if dialog is not None:
            try:
                dialog.destroy()
            except tk.TclError:
                pass
        self._all_dialog = None

    def _render(self) -> None:
        for child in self.grid_frame.winfo_children():
            child.destroy()
        self._image_refs = []
        self._status_labels = {}
        self._choice_buttons = {}
        if not self._selected_drives:
            self._hide()
            return

        visible = self.visible_drives()
        self._summary_only = not self._inline_details_allowed()
        if self._summary_only:
            self._render_summary_strip()
            self._choice_changed()
            dialog = self._live_all_dialog()
            if dialog is not None:
                dialog.render()
            self._schedule_fit_window()
            return

        if not self.surface.winfo_ismapped():
            self.surface.pack(fill="both", expand=True, padx=STYLE.section_body_x, pady=(0, STYLE.section_body_bottom))
        self.run_cleanup_button.configure(text="선택 드라이브 정리 실행")
        if not self.run_cleanup_button.winfo_ismapped():
            self.run_cleanup_button.pack(side="right", padx=(0, STYLE.section_header_x), pady=STYLE.section_header_y)
        columns = min(STYLE.main_max_columns, max(1, len(visible)))
        for col in range(STYLE.main_max_columns):
            self.grid_frame.grid_columnconfigure(col, weight=0, minsize=0)
        for col in range(columns):
            self.grid_frame.grid_columnconfigure(col, weight=1, uniform="drive_main")
        self.grid_frame.grid_rowconfigure(0, weight=1)

        for index, drive in enumerate(visible):
            summary = self.summary_for_drive(drive)
            card = self._build_card(
                self.grid_frame,
                summary,
                status_registry=self._status_labels,
                button_registry=self._choice_buttons,
                image_registry=self._image_refs,
                popup=False,
            )
            card.grid(
                row=0,
                column=index,
                sticky="nsew",
                padx=(STYLE.card_outer_x, STYLE.card_outer_x),
                pady=(STYLE.card_top_gap, STYLE.card_bottom_gap),
            )

        hidden = self.hidden_drive_count()
        if hidden:
            self.visible_summary_label.configure(text=f"메인 3개 표시 · 추가 {hidden}개")
            self.all_results_button.configure(text=f"전체 분석결과 ({len(self._selected_drives)})")
            if not self.all_results_button.winfo_ismapped():
                self.all_results_button.pack(
                    side="right",
                    padx=(0, STYLE.header_action_gap),
                    pady=STYLE.section_header_y,
                    before=self.run_cleanup_button,
                )
        else:
            self.visible_summary_label.configure(text=f"선택 {len(self._selected_drives)}개")
            if self.all_results_button.winfo_ismapped():
                self.all_results_button.pack_forget()
            self._close_all_dialog()

        self._choice_changed()
        dialog = self._live_all_dialog()
        if dialog is not None:
            dialog.render()
        self._schedule_fit_window()

    def _render_summary_strip(self) -> None:
        drives = self._selected_drives
        analyzed = sum(1 for drive in drives if self.summary_for_drive(drive).analyzed)
        attention = sum(
            1 for drive in drives
            if self.summary_for_drive(drive).analyzed
            and self.summary_for_drive(drive).health_grade not in {"healthy", "normal"}
        )
        # On low-height notebook work areas even a second body row competes
        # with the fixed status bar. Keep the summary in the natural-height
        # header and put full cards in the paged detail window.
        if self.surface.winfo_ismapped():
            self.surface.pack_forget()
        state = "주의 있음" if attention else f"분석 {analyzed}/{len(drives)}"
        self.visible_summary_label.configure(text=f"작은 화면 · 선택 {len(drives)}개 · {state}")
        if self.run_cleanup_button.winfo_ismapped():
            self.run_cleanup_button.pack_forget()
        self.all_results_button.configure(text="상세 결과")
        if not self.all_results_button.winfo_ismapped():
            self.all_results_button.pack(
                side="right", padx=(0, STYLE.header_action_gap),
                pady=STYLE.section_header_y, before=self.run_cleanup_button,
            )

    def _schedule_fit_window(self) -> None:
        # R27 keeps the application frame fixed. Inline analysis content must
        # use its allocated area; only standalone result dialogs may size to
        # their content.
        if not DRIVE_ANALYSIS_AUTO_WINDOW_RESIZE:
            return
        # The analysis workspace is hidden at startup and appears only after
        # explicit user drive selection, so it is safe to flush its geometry
        # synchronously here.  This avoids measuring the pre-allocation 1px
        # card height that an early idle callback can observe.
        if self._fitting_window:
            return
        try:
            self.update_idletasks()
            self._fit_window_to_analysis()
        except tk.TclError:
            return

    def _fit_window_to_analysis(self) -> None:
        if not DRIVE_ANALYSIS_AUTO_WINDOW_RESIZE:
            return
        if not self.winfo_ismapped() or self._fitting_window:
            return
        self._fitting_window = True
        try:
            self.app.update_idletasks()
            current_w = max(1, self.app.winfo_width())
            current_h = max(1, self.app.winfo_height())
            if self._summary_only:
                # Laptop/small-work-area fallback: keep the normal application
                # envelope and expose full cards in the paged detail dialog.
                self.app.minsize(*self._base_min_size)
                return

            req_w = max(self._base_min_size[0], self.app.winfo_reqwidth())
            req_h = max(STYLE.auto_window_min_height, self.app.winfo_reqheight())

            width_shortfall = max(0, self.grid_frame.winfo_reqwidth() - self.grid_frame.winfo_width())
            height_shortfall = max(0, self.grid_frame.winfo_reqheight() - self.grid_frame.winfo_height())
            req_w = max(req_w, current_w + width_shortfall + 4)
            req_h = max(req_h, current_h + height_shortfall + 8)
            if len(self.visible_drives()) >= 3:
                req_w = max(req_w, STYLE.auto_window_min_width_three_cards)

            x0, y0, work_w, work_h = self._work_area()
            margin = STYLE.auto_window_screen_margin
            max_w = max(1, work_w - margin)
            max_h = max(1, work_h - margin)
            target_w = min(max(current_w, req_w), max_w)
            target_h = min(max(current_h, req_h), max_h)
            min_w = min(req_w, max_w)
            min_h = min(req_h, max_h)
            self.app.minsize(max(1, min_w), max(1, min_h))
            if target_w > current_w + 2 or target_h > current_h + 2:
                self.app.geometry(f"{target_w}x{target_h}")
                self.app.update_idletasks()
        except tk.TclError:
            return
        finally:
            self._fitting_window = False

    def _build_card(
        self,
        parent: tk.Widget,
        summary: DriveAnalysisSummary,
        *,
        status_registry: dict[str, tk.Label],
        button_registry: dict[str, tuple[ttk.Button, ttk.Button]],
        image_registry: list[object],
        popup: bool,
    ) -> tk.Frame:
        shell = tk.Frame(parent, bg=COLORS["border"], highlightthickness=0, bd=0)
        card_surface = tk.Frame(shell, bg=COLORS["surface"], bd=0, highlightthickness=0)
        card_surface.pack(fill="both", expand=True, padx=1, pady=1)
        shell.sunrise_surface = card_surface  # type: ignore[attr-defined]
        header_bg = "#F3F8FD" if summary.analyzed else "#F7F9FB"
        # Font-driven header height prevents Korean title/status clipping at
        # 125/150% Windows scaling.
        header = tk.Frame(card_surface, bg=header_bg)
        header.pack(fill="x")
        tk.Frame(header, width=4, bg=COLORS["primary_dark"]).pack(side="left", fill="y")
        tk.Label(
            header,
            text=f"{summary.drive}{' · 시스템' if summary.system_volume else ''}",
            bg=header_bg,
            fg=COLORS["header"],
            font=("Malgun Gothic", 10, "bold"),
            anchor="w",
        ).pack(side="left", padx=(8, 5), pady=3)
        status_text = summary.health_title if summary.analyzed else "분석 대기"
        status_label = tk.Label(
            header,
            text=status_text,
            bg=header_bg,
            fg=_status_color(summary.health_grade),
            font=("Malgun Gothic", 8, "bold"),
            anchor="e",
        )
        status_label.pack(side="right", padx=8, pady=3)
        status_registry[summary.drive] = status_label

        body = tk.Frame(card_surface, bg=COLORS["surface"])
        body.pack(fill="both", expand=True, padx=STYLE.card_body_x, pady=(STYLE.card_body_top, STYLE.card_body_bottom))
        body.grid_columnconfigure(0, minsize=STYLE.donut_column_width)
        body.grid_columnconfigure(1, weight=1)

        visual = tk.Frame(body, bg=COLORS["surface"], width=STYLE.donut_column_width, height=STYLE.donut_height + 8)
        visual.grid(row=0, column=0, sticky="nw")
        visual.grid_propagate(False)
        image = build_capacity_donut_photo(
            visual,
            used_percent=summary.used_percent,
            width=STYLE.donut_width,
            height=STYLE.donut_height,
            surface_color=COLORS["surface"],
            supersample=STYLE.donut_supersample,
        )
        if image is not None:
            image_registry.append(image)
            tk.Label(visual, image=image, bg=COLORS["surface"], bd=0).place(
                x=4, y=0, width=STYLE.donut_width, height=STYLE.donut_height
            )
        else:
            tk.Label(
                visual,
                text=f"사용 {summary.used_percent:.0f}%\n여유 {summary.free_percent:.0f}%",
                bg=COLORS["surface"],
                fg=COLORS["header"],
                font=("Malgun Gothic", 10, "bold"),
                justify="center",
            ).place(x=4, y=8, width=STYLE.donut_width, height=54)

        key = tk.Frame(body, bg=COLORS["surface"])
        key.grid(row=0, column=1, sticky="nsew", padx=(STYLE.card_info_gap, 0))
        key.grid_columnconfigure(0, weight=1)
        if summary.analyzed:
            key_rows = (
                f"총 {format_size(summary.total_bytes)} · 여유 {format_size(summary.free_bytes)}",
                f"{summary.media_type} · {summary.file_system or '파일시스템 미확인'}",
                f"{summary.device_name}",
            )
        else:
            key_rows = (
                "읽기 전용 분석 대기",
                "[검색·검토 시작] 후 결과 표시",
            )
        for index, line in enumerate(key_rows):
            tk.Label(
                key,
                text=line,
                bg=COLORS["surface"],
                fg=COLORS["text"] if index == 0 else COLORS["muted"],
                font=("Malgun Gothic", 8, "bold" if index == 0 else "normal"),
                anchor="w",
                justify="left",
                wraplength=STYLE.card_text_wrap if not popup else STYLE.detail_text_wrap,
            ).grid(row=index, column=0, sticky="ew", pady=(0, 2))

        details = tk.Frame(body, bg="#F8FAFC", highlightthickness=1, highlightbackground=COLORS["border"], bd=0)
        details.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        details.grid_columnconfigure(0, weight=1)
        if summary.analyzed:
            frag = "미분석" if summary.fragmentation_percent is None else f"{summary.fragmentation_percent:.1f}% · {summary.fragmentation_summary}"
            reclaim = format_size(summary.reclaimable_bytes) if summary.reclaimable_bytes else "정리 선택 시 계산"
            detail_rows = (
                f"파일시스템 · {summary.chkdsk_summary}",
                f"조각화 · {frag}",
                f"TRIM/UNMAP · {summary.trim_summary}",
                f"신뢰도 {summary.coverage_level} · 임시·캐시 {reclaim}",
            )
        else:
            detail_rows = (
                "분석 전에는 정리 대상을 선택할 수 없습니다.",
                "정리 범위: 승인한 임시·캐시 후보만",
            )
        for index, line in enumerate(detail_rows):
            tk.Label(
                details,
                text=line,
                bg="#F8FAFC",
                fg=COLORS["text"] if index == 0 else COLORS["muted"],
                font=("Malgun Gothic", 8),
                anchor="w",
                justify="left",
                wraplength=STYLE.detail_text_wrap if not popup else STYLE.detail_text_wrap + 30,
                padx=6,
                pady=0,
            ).grid(row=index, column=0, sticky="ew")

        action_separator = tk.Frame(body, bg=COLORS["border"], height=1, bd=0, highlightthickness=0)
        shell.sunrise_action_separator = action_separator  # type: ignore[attr-defined]
        action_separator.grid(
            row=2,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(STYLE.action_separator_gap, 0),
        )

        actions = tk.Frame(body, bg=COLORS["surface"])
        actions.grid(
            row=3,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(STYLE.action_top_gap, STYLE.action_bottom_gap),
        )
        actions.grid_columnconfigure(0, weight=1)
        note = tk.Label(
            actions,
            text=summary.cleanup_note,
            bg=COLORS["surface"],
            fg=COLORS["warning"] if not summary.allow_temp_cache else COLORS["muted"],
            font=("Malgun Gothic", 8),
            anchor="w",
            justify="left",
            wraplength=STYLE.detail_text_wrap if popup else STYLE.card_text_wrap + 34,
        )
        note.grid(row=0, column=0, sticky="ew")
        button_bar = tk.Frame(actions, bg=COLORS["surface"], bd=0, highlightthickness=0)
        button_bar.grid(row=1, column=0, sticky="e", pady=(3, 0))
        include = ttk.Button(
            button_bar,
            text="정리 대상",
            width=STYLE.action_button_width,
            command=lambda d=summary.drive: self._set_choice(d, True),
        )
        exclude = ttk.Button(
            button_bar,
            text="정리 제외",
            width=STYLE.action_button_width,
            command=lambda d=summary.drive: self._set_choice(d, False),
        )
        include.pack(side="left")
        exclude.pack(side="left", padx=(STYLE.action_button_gap, 0))
        button_registry[summary.drive] = (include, exclude)
        if not summary.analyzed or not summary.allow_temp_cache:
            include.configure(state="disabled")
            exclude.configure(state="disabled")
            self._choices[summary.drive].set(False)
        else:
            active = bool(self._choices[summary.drive].get())
            include.configure(state="disabled" if active else "normal")
            exclude.configure(state="normal" if active else "disabled")
        return shell


def build_drive_analysis_panel(app, parent: tk.Widget) -> DriveAnalysisPanel:
    panel = DriveAnalysisPanel(app, parent)
    app.drive_analysis_panel = panel
    # Hidden at startup. Explicit checkbox interaction reveals it.
    for variable in getattr(app, "disk_health_drive_vars", {}).values():
        variable.trace_add("write", lambda *_args: panel.on_user_drive_selection())
    return panel
