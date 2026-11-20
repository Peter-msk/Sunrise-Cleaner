from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import List

from system_optimizer.config import (
    APP_NAME,
    CANDIDATE_DIALOG_BATCH_BUDGET_SECONDS,
    CANDIDATE_DIALOG_BATCH_SIZE,
    CANDIDATE_DIALOG_CHECKBOX_BATCH_SIZE,
    COLORS,
)
from system_optimizer.core.candidate_grouping import candidate_display_path, candidate_effective_count
from system_optimizer.models import CleanupCandidate
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.ui.popup_chrome import apply_build_test_window_visibility, bind_escape_to_close
from system_optimizer.utils.filesystem import format_size
from system_optimizer.utils.resources import try_apply_window_icon


_DIALOG_SCOPE = StyleScope("CandidateDialog")
_DIALOG_STYLES = {
    "header": _DIALOG_SCOPE.name("Header", "TLabel"),
    "field": _DIALOG_SCOPE.name("Field", "TLabel"),
    "table": _DIALOG_SCOPE.name("Table", "Treeview"),
}


def _apply_dialog_styles(window) -> None:
    style = ttk.Style(window)
    style.configure(_DIALOG_STYLES["header"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 12, "bold"))
    style.configure(_DIALOG_STYLES["field"], background=COLORS["bg"], foreground=COLORS["muted"], font=("Malgun Gothic", 9, "bold"))
    style.configure(
        _DIALOG_STYLES["table"],
        background=COLORS["surface"],
        fieldbackground=COLORS["surface"],
        foreground=COLORS["text"],
        font=("Malgun Gothic", 11),
        rowheight=36,
    )
    style.configure(f"{_DIALOG_STYLES['table']}.Heading", font=("Malgun Gothic", 10, "bold"))


class SelectableCandidatesDialog(tk.Toplevel):
    """Responsive, asynchronously populated cleanup-candidate dialog.

    v2.8.1 never performs filesystem/security checks in this constructor. Policy
    results are prepared in the workflow thread, and Treeview rows are inserted in
    short after() batches so Windows can paint, move and close the dialog normally.
    """

    def __init__(self, master: tk.Misc, candidates: List[CleanupCandidate]) -> None:
        super().__init__(master)
        apply_build_test_window_visibility(self, master)
        self.title(f"{APP_NAME} - 삭제 후보 선택")
        self._apply_responsive_geometry()
        self.resizable(True, True)
        self.transient(master)
        bind_escape_to_close(self, self.cancel)
        self.result: List[CleanupCandidate] = []
        self.result_action = "cancel"
        self.candidates = candidates
        self._deletable_indices = {
            idx
            for idx, candidate in enumerate(candidates)
            if bool(getattr(candidate, "deletable_now_cache", False))
        }
        self._selected_indices = {
            idx
            for idx, candidate in enumerate(candidates)
            if candidate.selected_by_default and idx in self._deletable_indices
        }
        self._sort_column = "size"
        self._sort_reverse = True
        self._heading_labels = {
            "sel": "선택",
            "category": "구분",
            "size": "예상 크기",
            "path": "경로",
            "reason": "사유",
        }
        self._load_order = list(range(len(candidates)))
        self._filtered_indices = list(range(len(candidates)))
        self._load_pos = 0
        self._loading = True
        self._filter_after_id: str | None = None
        self._checkbox_refresh_order: list[int] = []
        self._checkbox_refresh_pos = 0
        self.configure(bg=COLORS["bg"])
        try_apply_window_icon(self)
        self._configure_dialog_styles()

        top = ttk.Frame(self, padding=10)
        top.pack(fill="both", expand=True)

        ttk.Label(top, text="삭제할 항목을 최종 선택하세요.", style=_DIALOG_STYLES["header"]).pack(anchor="w")
        ttk.Label(
            top,
            text=(
                "검색/검토 단계에서는 아무것도 삭제하지 않았습니다. "
                "대량 파일은 안전 그룹으로 묶어 표시하며, 삭제 시 실제 하위 경로를 다시 개별 검증합니다."
            ),
            wraplength=900,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        filter_frame = ttk.Frame(top)
        filter_frame.pack(fill="x", pady=(0, 6))
        ttk.Label(filter_frame, text="검색/필터", style=_DIALOG_STYLES["field"]).pack(side="left", padx=(0, 6))
        self.filter_var = tk.StringVar()
        self.filter_entry = ttk.Entry(filter_frame, textvariable=self.filter_var, width=48)
        self.filter_entry.pack(side="left", fill="x", expand=True)
        self.filter_entry.configure(takefocus=True)
        ttk.Label(filter_frame, text="표시", style=_DIALOG_STYLES["field"]).pack(side="left", padx=(10, 5))
        self.filter_mode_var = tk.StringVar(value="전체")
        self.filter_mode_combo = ttk.Combobox(
            filter_frame,
            textvariable=self.filter_mode_var,
            values=("전체", "선택 가능", "제외"),
            state="readonly",
            width=10,
        )
        self.filter_mode_combo.pack(side="left")
        ttk.Label(
            filter_frame,
            text="경로·구분·사유 검색 · Ctrl+F",
            foreground=COLORS["muted"],
        ).pack(side="left", padx=(10, 0))

        self.count_var = tk.StringVar(value=self._loading_count_text())
        ttk.Label(top, textvariable=self.count_var, foreground=COLORS["muted"]).pack(anchor="w", pady=(0, 2))
        ttk.Label(
            top,
            text="목록은 짧은 단위로 나누어 표시됩니다. 준비 중에도 창 이동·취소·닫기가 가능합니다.",
            foreground=COLORS["muted"],
        ).pack(anchor="w", pady=(0, 6))

        table_frame = ttk.Frame(top)
        table_frame.pack(fill="both", expand=True)

        columns = ("sel", "category", "size", "path", "reason")
        self.tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            selectmode="extended",
            style=_DIALOG_STYLES["table"],
        )
        for column in columns:
            self.tree.heading(column, text=self._heading_labels[column], command=lambda c=column: self._sort_by(c))
        self.tree.column("sel", width=118, minwidth=104, anchor="center", stretch=False)
        self.tree.column("category", width=190, minwidth=140, anchor="w", stretch=False)
        self.tree.column("size", width=115, minwidth=95, anchor="e", stretch=False)
        self.tree.column("path", width=760, minwidth=360, anchor="w", stretch=True)
        self.tree.column("reason", width=300, minwidth=180, anchor="w", stretch=False)

        y_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        x_scroll = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        detail_frame = ttk.Frame(top)
        detail_frame.pack(fill="x", pady=(7, 0))
        ttk.Label(detail_frame, text="선택 경로:", foreground=COLORS["muted"]).pack(side="left", anchor="n")
        self.detail_var = tk.StringVar(value="후보 목록을 준비하고 있습니다.")
        self.detail_label = ttk.Label(detail_frame, textvariable=self.detail_var, foreground=COLORS["muted"], wraplength=900)
        self.detail_label.pack(side="left", fill="x", expand=True, padx=(6, 6))
        self.copy_button = ttk.Button(detail_frame, text="경로 복사", command=self.copy_selected_path, state="disabled")
        self.copy_button.pack(side="right")

        self.tree.bind("<ButtonRelease-1>", self._on_tree_click)
        self.tree.bind("<space>", self._toggle_focused)
        self.tree.bind("<Double-1>", self._toggle_focused)
        self.tree.bind("<<TreeviewSelect>>", self._update_detail_path)
        self.bind("<Configure>", self._on_resize)
        self.bind("<Control-f>", self._focus_filter)
        self.filter_var.trace_add("write", lambda *_args: self._schedule_filter_reload())
        self.filter_mode_var.trace_add("write", lambda *_args: self._schedule_filter_reload())
        self.filter_entry.bind("<Escape>", self._clear_filter)

        actions = ttk.Frame(self, padding=10)
        # Keep destructive/confirmation controls visible even when the table
        # consumes the flexible height on low-resolution notebook displays.
        actions.pack(fill="x", side="bottom", before=top)
        self.select_deletable_button = ttk.Button(actions, text="선택 가능 항목 전체 선택", command=self.select_deletable_all, state="disabled")
        self.select_deletable_button.pack(side="left")
        self.select_all_button = ttk.Button(actions, text="전체 선택", command=self.select_all, state="disabled")
        self.select_all_button.pack(side="left", padx=(6, 0))
        self.clear_button = ttk.Button(actions, text="전체 해제", command=self.clear_all, state="disabled")
        self.clear_button.pack(side="left", padx=6)
        self.restore_button = ttk.Button(actions, text="기본 선택 복원", command=self.restore_default, state="disabled")
        self.restore_button.pack(side="left")
        self.quarantine_button = ttk.Button(actions, text="선택 항목 격리", command=self.quarantine, state="disabled")
        self.quarantine_button.pack(side="left", padx=(10, 0))
        self.confirm_button = ttk.Button(actions, text="선택 항목 삭제 시작", command=self.confirm, state="disabled")
        self.confirm_button.pack(side="right")
        ttk.Button(actions, text="취소", command=self.cancel).pack(side="right", padx=6)

        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.after(1, self._activate_modal)
        self.after(20, self._load_next_batch)
        self.after(50, self._bring_to_front_once)

    def _activate_modal(self) -> None:
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _apply_responsive_geometry(self) -> None:
        try:
            owner = self.master.winfo_toplevel()
            if hasattr(owner, "_screen_work_area"):
                x0, y0, work_w, work_h = owner._screen_work_area()
            else:
                x0, y0, work_w, work_h = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()
            max_w = max(640, int(work_w) - 40)
            max_h = max(420, int(work_h) - 40)
            width = min(max(900, int(work_w * 0.82)), max_w)
            height = min(max(540, int(work_h * 0.78)), max_h)
            x = int(x0) + max(0, (int(work_w) - width) // 2)
            y = int(y0) + max(0, (int(work_h) - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
            self.minsize(min(820, width), min(500, height))
        except Exception:
            self.geometry("900x560")
            self.minsize(820, 500)

    def _configure_dialog_styles(self) -> None:
        try:
            owner = self.master.winfo_toplevel()
            register_style_owner(owner, "candidate-dialog", lambda: _apply_dialog_styles(owner))
        except Exception:
            pass

    def _loading_count_text(self) -> str:
        total_members = sum(candidate_effective_count(item) for item in self.candidates)
        return (
            f"후보 목록 준비 중 {self._load_pos:,}/{len(self._load_order):,}개 그룹 · "
            f"실제 하위 항목 {total_members:,}개"
        )

    def _load_next_batch(self) -> None:
        if not self.winfo_exists() or not self._loading:
            return
        started = time.monotonic()
        inserted = 0
        while self._load_pos < len(self._load_order):
            idx = self._load_order[self._load_pos]
            candidate = self.candidates[idx]
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    self._checkbox_text(idx in self._selected_indices, idx),
                    self._display_category(candidate),
                    self._display_size(candidate),
                    candidate_display_path(candidate),
                    self._display_reason(candidate),
                ),
            )
            self._load_pos += 1
            inserted += 1
            if inserted >= CANDIDATE_DIALOG_BATCH_SIZE:
                break
            if time.monotonic() - started >= CANDIDATE_DIALOG_BATCH_BUDGET_SECONDS:
                break

        if self._load_pos < len(self._load_order):
            self.count_var.set(self._loading_count_text())
            self.after(1, self._load_next_batch)
            return

        self._loading = False
        self._set_action_state("normal")
        self.copy_button.configure(state="normal")
        self.detail_var.set("삭제 후보 행을 선택하면 전체 파일 위치가 여기에 표시됩니다.")
        self._refresh_count()
        self._update_heading_labels()

    def _set_action_state(self, state: str) -> None:
        for button in (
            self.select_deletable_button,
            self.select_all_button,
            self.clear_button,
            self.restore_button,
            self.quarantine_button,
            self.confirm_button,
        ):
            button.configure(state=state)

    def _start_reload(self, order: list[int]) -> None:
        if self._loading:
            return
        self._loading = True
        self._set_action_state("disabled")
        self.copy_button.configure(state="disabled")
        children = self.tree.get_children("")
        if children:
            self.tree.delete(*children)
        self._load_order = order
        self._filtered_indices = list(order)
        self._load_pos = 0
        self.count_var.set(self._loading_count_text())
        self.after(1, self._load_next_batch)

    def _matches_filter(self, idx: int) -> bool:
        candidate = self.candidates[idx]
        mode = self.filter_mode_var.get().strip()
        if mode == "선택 가능" and idx not in self._deletable_indices:
            return False
        if mode == "제외" and idx in self._deletable_indices:
            return False
        needle = self.filter_var.get().strip().casefold()
        if not needle:
            return True
        haystack = " ".join(
            (
                str(candidate.category),
                candidate_display_path(candidate),
                str(candidate.reason),
                str(candidate.warning or ""),
                str(getattr(candidate, "unavailable_reason_cache", "") or ""),
                str(getattr(candidate, "permission_note_cache", "") or ""),
            )
        ).casefold()
        return needle in haystack

    def _schedule_filter_reload(self) -> None:
        if self._loading:
            return
        if self._filter_after_id is not None:
            try:
                self.after_cancel(self._filter_after_id)
            except tk.TclError:
                pass
        try:
            self._filter_after_id = self.after(180, self._apply_filter)
        except tk.TclError:
            self._filter_after_id = None

    def _apply_filter(self) -> None:
        self._filter_after_id = None
        if self._loading:
            return
        order = [idx for idx in range(len(self.candidates)) if self._matches_filter(idx)]
        order.sort(
            key=lambda idx: (self._sort_value(idx, self._sort_column), candidate_display_path(self.candidates[idx]).casefold()),
            reverse=self._sort_reverse,
        )
        self._start_reload(order)

    def _focus_filter(self, _event=None) -> str:
        try:
            self.filter_entry.focus_set()
            self.filter_entry.selection_range(0, "end")
        except tk.TclError:
            pass
        return "break"

    def _clear_filter(self, _event=None) -> str:
        self.filter_var.set("")
        self.filter_mode_var.set("전체")
        return "break"

    def _checkbox_text(self, selected: bool, idx: int | None = None) -> str:
        if idx is not None and idx not in self._deletable_indices:
            return "—  제외"
        return "☑  선택" if selected else "☐  선택"

    @staticmethod
    def _display_category(candidate: CleanupCandidate) -> str:
        count = candidate_effective_count(candidate)
        return f"{candidate.category} ({count:,}개)" if count > 1 else candidate.category

    @staticmethod
    def _display_size(candidate: CleanupCandidate) -> str:
        value = format_size(candidate.size)
        return f"약 {value}" if getattr(candidate, "size_is_estimate", False) else value

    @staticmethod
    def _display_reason(candidate: CleanupCandidate) -> str:
        parts = [candidate.reason]
        unavailable = str(getattr(candidate, "unavailable_reason_cache", "") or "")
        if unavailable:
            parts.append(unavailable)
        permission_note = str(getattr(candidate, "permission_note_cache", "") or "")
        if permission_note:
            parts.append(permission_note)
        if getattr(candidate, "size_is_estimate", False):
            parts.append("용량은 시간/항목 제한 내 추정값")
        if candidate.warning:
            parts.append("주의: " + candidate.warning)
        return " / ".join(part for part in parts if part)

    def _bring_to_front_once(self) -> None:
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
            self.attributes("-topmost", True)
            self.after(300, lambda: self.attributes("-topmost", False))
        except Exception:
            pass

    def _on_resize(self, _event=None) -> None:  # type: ignore[no-untyped-def]
        try:
            self.detail_label.configure(wraplength=max(420, self.winfo_width() - 260))
        except Exception:
            pass

    def _refresh_count(self) -> None:
        filtered = [self.candidates[idx] for idx in self._filtered_indices]
        actual_count = sum(candidate_effective_count(item) for item in filtered)
        selected_actual = sum(candidate_effective_count(self.candidates[idx]) for idx in self._selected_indices)
        selected_bytes = sum(max(0, int(getattr(self.candidates[idx], "size", 0) or 0)) for idx in self._selected_indices)
        self.count_var.set(
            f"필터 표시 {len(filtered):,}/{len(self.candidates):,}개 그룹 / 실제 하위 {actual_count:,}개 / "
            f"선택 가능 {len(self._deletable_indices):,}개 그룹 / "
            f"현재 선택 {len(self._selected_indices):,}개 그룹·{selected_actual:,}개 항목 · 예상 {format_size(selected_bytes)}"
        )

    def _set_row_selected(self, idx: int, selected: bool) -> None:
        if idx not in self._deletable_indices:
            selected = False
        if selected:
            self._selected_indices.add(idx)
        else:
            self._selected_indices.discard(idx)
        if self.tree.exists(str(idx)):
            self.tree.set(str(idx), "sel", self._checkbox_text(idx in self._selected_indices, idx))

    def _schedule_checkbox_refresh(self) -> None:
        self._checkbox_refresh_order = [int(iid) for iid in self.tree.get_children("")]
        self._checkbox_refresh_pos = 0
        self._set_action_state("disabled")
        self.after(1, self._refresh_checkbox_batch)

    def _refresh_checkbox_batch(self) -> None:
        end = min(
            self._checkbox_refresh_pos + CANDIDATE_DIALOG_CHECKBOX_BATCH_SIZE,
            len(self._checkbox_refresh_order),
        )
        for pos in range(self._checkbox_refresh_pos, end):
            idx = self._checkbox_refresh_order[pos]
            if self.tree.exists(str(idx)):
                self.tree.set(str(idx), "sel", self._checkbox_text(idx in self._selected_indices, idx))
        self._checkbox_refresh_pos = end
        if end < len(self._checkbox_refresh_order):
            self.after(1, self._refresh_checkbox_batch)
            return
        self._set_action_state("normal")
        self._refresh_count()
        self._update_heading_labels()

    def _toggle_indices(self, indices: List[int]) -> None:
        if self._loading or not indices:
            return
        indices = [idx for idx in indices if idx in self._deletable_indices]
        if not indices:
            return
        target = any(idx not in self._selected_indices for idx in indices)
        for idx in indices:
            self._set_row_selected(idx, target)
        self._refresh_count()
        self._update_heading_labels()

    def _on_tree_click(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._loading:
            return
        region = self.tree.identify("region", event.x, event.y)
        if region != "cell":
            return
        column = self.tree.identify_column(event.x)
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return
        if column == "#1":
            selected_rows = [int(iid) for iid in self.tree.selection()] or [int(row_id)]
            if int(row_id) not in selected_rows:
                selected_rows = [int(row_id)]
            self._toggle_indices(selected_rows)

    def _toggle_focused(self, _event=None) -> str:
        if not self._loading:
            row_ids = self.tree.selection()
            if row_ids:
                self._toggle_indices([int(iid) for iid in row_ids])
        return "break"

    def _sort_value(self, idx: int, column: str):  # type: ignore[no-untyped-def]
        candidate = self.candidates[idx]
        if column == "sel":
            return idx in self._selected_indices
        if column == "category":
            return candidate.category.casefold()
        if column == "size":
            return candidate.size
        if column == "path":
            return candidate_display_path(candidate).casefold()
        if column == "reason":
            return (candidate.reason + (candidate.warning or "")).casefold()
        return idx

    def _sort_by(self, column: str, reverse: bool | None = None, keep_direction: bool = False) -> None:
        if self._loading:
            return
        if reverse is None:
            if keep_direction and column == self._sort_column:
                reverse = self._sort_reverse
            elif column == self._sort_column:
                reverse = not self._sort_reverse
            else:
                reverse = column in {"size", "sel"}
        self._sort_column = column
        self._sort_reverse = bool(reverse)
        order = list(self._filtered_indices)
        order.sort(
            key=lambda idx: (self._sort_value(idx, column), candidate_display_path(self.candidates[idx]).casefold()),
            reverse=self._sort_reverse,
        )
        self._update_heading_labels()
        self._start_reload(order)

    def _update_heading_labels(self) -> None:
        for column, label in self._heading_labels.items():
            marker = ""
            if column == self._sort_column:
                marker = " ▼" if self._sort_reverse else " ▲"
            self.tree.heading(column, text=f"{label}{marker}", command=lambda c=column: self._sort_by(c))

    def _update_detail_path(self, _event=None) -> None:  # type: ignore[no-untyped-def]
        row_ids = self.tree.selection()
        if not row_ids:
            if not self._loading:
                self.detail_var.set("삭제 후보 행을 선택하면 전체 파일 위치가 여기에 표시됩니다.")
            return
        try:
            idx = int(row_ids[0])
            candidate = self.candidates[idx]
            suffix = ""
            if len(row_ids) > 1:
                suffix = f"  외 {len(row_ids) - 1:,}개 선택"
            reason = str(getattr(candidate, "unavailable_reason_cache", "") or "")
            if reason:
                suffix = f" | {reason}" + suffix
            count = candidate_effective_count(candidate)
            if count > 1:
                suffix = f" | 실제 하위 항목 {count:,}개" + suffix
            self.detail_var.set(f"{candidate_display_path(candidate)}{suffix}")
        except Exception:
            self.detail_var.set("선택한 항목의 경로를 표시할 수 없습니다.")

    def copy_selected_path(self) -> None:
        row_ids = self.tree.selection()
        if not row_ids:
            return
        try:
            paths = [candidate_display_path(self.candidates[int(iid)]) for iid in row_ids]
            self.clipboard_clear()
            self.clipboard_append("\n".join(paths))
        except Exception:
            pass

    def select_all(self) -> None:
        self._selected_indices = set(self._deletable_indices)
        self._schedule_checkbox_refresh()

    def select_deletable_all(self) -> None:
        self._selected_indices = set(self._deletable_indices)
        self._schedule_checkbox_refresh()

    def clear_all(self) -> None:
        self._selected_indices.clear()
        self._schedule_checkbox_refresh()

    def restore_default(self) -> None:
        self._selected_indices = {
            idx
            for idx, candidate in enumerate(self.candidates)
            if candidate.selected_by_default and idx in self._deletable_indices
        }
        self._schedule_checkbox_refresh()

    def _selected_result(self) -> List[CleanupCandidate]:
        return [
            candidate
            for idx, candidate in enumerate(self.candidates)
            if idx in self._selected_indices and idx in self._deletable_indices
        ]

    def _confirm_action(self, *, action: str, title: str) -> bool:
        selected = self._selected_result()
        if not selected:
            messagebox.showinfo(title, "선택된 실행 가능 항목이 없습니다.", parent=self)
            return False
        actual = sum(candidate_effective_count(item) for item in selected)
        size = sum(max(0, int(getattr(item, "size", 0) or 0)) for item in selected)
        verb = "삭제" if action == "delete" else "격리"
        return messagebox.askyesno(
            title,
            f"선택 {len(selected):,}개 그룹 · 실제 하위 {actual:,}개 · 예상 {format_size(size)}\n\n"
            f"{verb} 실행 직전에 각 파일의 경로·존재·안전정책을 다시 검증합니다.\n"
            f"검증에 실패한 항목은 건너뛰고 기록합니다.\n\n선택 항목 {verb}를 시작하시겠습니까?",
            parent=self,
        )

    def confirm(self) -> None:
        if self._loading or not self._confirm_action(action="delete", title="선택 항목 삭제 확인"):
            return
        self.result = self._selected_result()
        self.result_action = "delete"
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def quarantine(self) -> None:
        if self._loading or not self._confirm_action(action="quarantine", title="선택 항목 격리 확인"):
            return
        self.result = self._selected_result()
        self.result_action = "quarantine"
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def cancel(self) -> None:
        self.result = []
        self.result_action = "cancel"
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
