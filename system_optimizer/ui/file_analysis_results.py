from __future__ import annotations

import fnmatch
import os
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from system_optimizer.config import COLORS, EXT_GROUPS
from system_optimizer.core.file_analysis import FileAnalysisResult
from system_optimizer.core.file_analysis_export import (
    duplicate_reclaimable_bytes,
    export_file_analysis_csv,
)
from system_optimizer.ui.drive_action_style import ACTION_CARD_BG, make_drive_action_button
from system_optimizer.ui.popup_chrome import create_popup_window
from system_optimizer.ui.state import operation_running, ensure_operation_idle
from system_optimizer.utils.filesystem import format_size
from system_optimizer.utils.paths import get_desktop_path, open_path_with_default_app, reveal_in_explorer


def _modified_text(value: float) -> str:
    try:
        return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, TypeError, ValueError):
        return "-"


class FileAnalysisResultsDialog:
    """Interactive browser for large, old-large and duplicate analysis results."""

    def __init__(self, app, result: FileAnalysisResult) -> None:
        self.app = app
        self.result = result
        self.filter_var = tk.StringVar(value="")
        self.type_filter_var = tk.StringVar(value="전체")
        self.status_var = tk.StringVar(value="")
        self.large_sort = ("size", True)
        self.old_sort = ("modified", False)
        self.duplicate_sort = ("reclaimable", True)
        self._large_paths: dict[str, str] = {}
        self._old_paths: dict[str, str] = {}
        self._duplicate_paths: dict[str, str] = {}
        self._reload_after_id: str | None = None

        self.window, body = create_popup_window(
            app,
            "파일 분석 결과 센터",
            width=1080,
            height=660,
            min_width=820,
            min_height=500,
        )
        self._build_summary(body)
        self._build_toolbar(body)
        self._build_notebook(body)
        self._bind_result_navigation()
        self.filter_var.trace_add("write", lambda *_args: self._schedule_reload())
        self.type_filter_var.trace_add("write", lambda *_args: self._schedule_reload())
        self._reload()

    def _build_summary(self, parent: tk.Widget) -> None:
        frame = tk.Frame(parent, bg=ACTION_CARD_BG, bd=0, highlightthickness=0)
        self.summary_frame = frame
        frame.pack(fill="x", padx=12, pady=(12, 7))
        reclaimable = duplicate_reclaimable_bytes(self.result)
        shown = lambda enabled, count: f"{count:,}개" if enabled else "미분석"
        items = (
            ("분석 파일", f"{self.result.scanned_files:,}개"),
            ("분석 용량", format_size(self.result.scanned_bytes)),
            ("대용량 파일", shown(self.result.performed_large, len(self.result.large_files))),
            ("오래된 대용량", shown(self.result.performed_old, len(getattr(self.result, "old_large_files", ())))),
            ("중복 그룹", shown(self.result.performed_duplicates, len(self.result.duplicate_groups))),
            ("중복 추정", format_size(reclaimable) if self.result.performed_duplicates else "미분석"),
        )
        for column, (title, value) in enumerate(items):
            frame.grid_columnconfigure(column, weight=1, uniform="analysis_summary")
            cell = tk.Frame(frame, bg=ACTION_CARD_BG)
            cell.grid(row=0, column=column, sticky="ew", padx=5, pady=7)
            tk.Label(cell, text=title, bg=ACTION_CARD_BG, fg=COLORS["muted"], font=("Malgun Gothic", 9)).pack(anchor="w")
            tk.Label(cell, text=value, bg=ACTION_CARD_BG, fg=COLORS["header"], font=("Malgun Gothic", 11, "bold")).pack(anchor="w", pady=(2, 0))
        if self.result.cancelled:
            tk.Label(parent, text="분석이 중지되어 현재까지 확인된 일부 결과만 표시합니다.",
                     bg="white", fg=COLORS["warning"], font=("Malgun Gothic", 9), anchor="w").pack(fill="x", padx=16, pady=(0, 4))
        elif self.result.truncated:
            tk.Label(
                parent,
                text="시간·파일 수·결과 수 제한에 도달해 일부만 분석했습니다. 결과는 삭제 후보로 자동 전달되지 않습니다.",
                bg="white",
                fg=COLORS["warning"],
                font=("Malgun Gothic", 9),
                anchor="w",
            ).pack(fill="x", padx=16, pady=(0, 4))

    def _build_toolbar(self, parent: tk.Widget) -> None:
        toolbar = tk.Frame(parent, bg="white")
        toolbar.pack(fill="x", padx=12, pady=(0, 7))
        self.toolbar = toolbar

        search_row = tk.Frame(toolbar, bg="white")
        search_row.pack(fill="x")
        tk.Label(search_row, text="검색", bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9, "bold")).pack(side="left")
        entry = ttk.Entry(search_row, textvariable=self.filter_var, width=36)
        entry.pack(side="left", padx=(7, 5), fill="x", expand=True)
        tk.Label(search_row, text="유형", bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9, "bold")).pack(side="left", padx=(8, 4))
        type_values = ("전체",) + tuple(dict.fromkeys(EXT_GROUPS.values())) + ("기타",)
        self.type_filter_combo = ttk.Combobox(
            search_row,
            textvariable=self.type_filter_var,
            values=type_values,
            state="readonly",
            width=11,
        )
        self.type_filter_combo.pack(side="left", padx=(0, 5))
        reset_button = make_drive_action_button(search_row, text="초기화", command=self._reset_filters, padx=8, pady=3)
        reset_button.pack(side="left")

        action_row = tk.Frame(toolbar, bg="white")
        action_row.pack(fill="x", pady=(5, 0))
        self.toolbar_action_buttons: dict[str, tk.Button] = {}
        for label, command in (
            ("파일 위치 열기", self.reveal_selected_path),
            ("선택 파일 열기", self.open_selected_path),
            ("경로 복사", self.copy_selected_path),
            ("CSV 내보내기", self.export_csv),
        ):
            button = make_drive_action_button(action_row, text=label, command=command, padx=9, pady=4)
            button.pack(side="left", padx=(0, 6) if label != "CSV 내보내기" else 0)
            self.toolbar_action_buttons[label] = button
        self.toolbar_action_buttons["초기화"] = reset_button
        self.selection_hint_var = tk.StringVar(value="결과 파일을 선택하면 위치 열기·파일 열기·경로 복사를 사용할 수 있습니다.")
        tk.Label(toolbar, textvariable=self.selection_hint_var, bg="white", fg=COLORS["muted"],
                 font=("Malgun Gothic", 9), anchor="w").pack(fill="x", pady=(5, 0))

    def _build_notebook(self, parent: tk.Widget) -> None:
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 7))

        large_page = tk.Frame(self.notebook, bg="white")
        old_page = tk.Frame(self.notebook, bg="white")
        duplicate_page = tk.Frame(self.notebook, bg="white")
        self.notebook.add(large_page, text="대용량 파일" if self.result.performed_large else "대용량 파일 · 미분석")
        self.notebook.add(old_page, text="오래된 대용량" if self.result.performed_old else "오래된 대용량 · 미분석")
        self.notebook.add(duplicate_page, text="중복 그룹" if self.result.performed_duplicates else "중복 그룹 · 미분석")

        self.large_tree = ttk.Treeview(large_page, columns=("size", "modified", "path"), show="headings", selectmode="browse")
        self.large_tree.heading("size", text="크기", command=lambda: self._set_large_sort("size"))
        self.large_tree.heading("modified", text="수정일", command=lambda: self._set_large_sort("modified"))
        self.large_tree.heading("path", text="경로", command=lambda: self._set_large_sort("path"))
        self.large_tree.column("size", width=120, minwidth=95, anchor="e", stretch=False)
        self.large_tree.column("modified", width=150, minwidth=125, anchor="center", stretch=False)
        self.large_tree.column("path", width=720, minwidth=360, anchor="w", stretch=True)
        self._pack_tree(large_page, self.large_tree)

        self.old_tree = ttk.Treeview(old_page, columns=("size", "modified", "path"), show="headings", selectmode="browse")
        self.old_tree.heading("size", text="크기", command=lambda: self._set_old_sort("size"))
        self.old_tree.heading("modified", text="수정일", command=lambda: self._set_old_sort("modified"))
        self.old_tree.heading("path", text="경로", command=lambda: self._set_old_sort("path"))
        self.old_tree.column("size", width=120, minwidth=95, anchor="e", stretch=False)
        self.old_tree.column("modified", width=150, minwidth=125, anchor="center", stretch=False)
        self.old_tree.column("path", width=720, minwidth=360, anchor="w", stretch=True)
        self._pack_tree(old_page, self.old_tree)

        self.duplicate_tree = ttk.Treeview(
            duplicate_page,
            columns=("count", "size", "reclaimable", "hash"),
            show=("tree", "headings"),
            selectmode="browse",
        )
        self.duplicate_tree.heading("#0", text="그룹 / 파일 경로", command=lambda: self._set_duplicate_sort("path"))
        self.duplicate_tree.heading("count", text="파일 수", command=lambda: self._set_duplicate_sort("count"))
        self.duplicate_tree.heading("size", text="파일당 크기", command=lambda: self._set_duplicate_sort("size"))
        self.duplicate_tree.heading("reclaimable", text="중복 추정", command=lambda: self._set_duplicate_sort("reclaimable"))
        self.duplicate_tree.heading("hash", text="SHA-256", command=lambda: self._set_duplicate_sort("hash"))
        self.duplicate_tree.column("#0", width=510, minwidth=300, anchor="w", stretch=True)
        self.duplicate_tree.column("count", width=75, minwidth=65, anchor="center", stretch=False)
        self.duplicate_tree.column("size", width=115, minwidth=95, anchor="e", stretch=False)
        self.duplicate_tree.column("reclaimable", width=115, minwidth=95, anchor="e", stretch=False)
        self.duplicate_tree.column("hash", width=145, minwidth=110, anchor="w", stretch=False)
        self._pack_tree(duplicate_page, self.duplicate_tree)

        footer = tk.Frame(parent, bg="white")
        # The footer is a fixed, essential status region.  Tk's packer assigns
        # space in packing order, so a growing notebook must not consume the
        # footer on Windows where Malgun Gothic / DPI can request more height.
        footer.pack(fill="x", padx=14, pady=(0, 10), before=self.notebook)
        tk.Label(
            footer,
            textvariable=self.status_var,
            bg="white",
            fg=COLORS["muted"],
            font=("Malgun Gothic", 9),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self.read_only_label = tk.Label(
            footer,
            text="읽기 전용 · 자동삭제 없음",
            bg="white",
            fg=COLORS["success"],
            font=("Malgun Gothic", 9, "bold"),
        )
        self.read_only_label.pack(side="right")

    def _bind_result_navigation(self) -> None:
        """Only actionable file rows enable file operations; group headers are not files."""
        for tree in (self.large_tree, self.old_tree, self.duplicate_tree):
            tree.bind("<<TreeviewSelect>>", self._sync_selection_actions, add="+")
            tree.bind("<Double-1>", self._open_from_double_click, add="+")
        self.notebook.bind("<<NotebookTabChanged>>", self._sync_selection_actions, add="+")
        self._sync_selection_actions()

    def _sync_selection_actions(self, _event=None) -> None:
        try:
            path = self._selected_path()
            enabled = "normal" if path else "disabled"
            for key in ("파일 위치 열기", "선택 파일 열기", "경로 복사"):
                self.toolbar_action_buttons[key].configure(state=enabled)
            tab = self.notebook.index(self.notebook.select())
            modes = (self.result.performed_large, self.result.performed_old, self.result.performed_duplicates)
            if not modes[tab]:
                text = "이 유형은 이번 검사에서 분석하지 않았습니다. 드라이브 작업 센터에서 해당 분석을 실행하세요."
            elif path:
                text = f"선택됨: {Path(path).name} · 위치 열기·파일 열기·경로 복사 가능"
            elif tab == 2 and self.duplicate_tree.selection():
                text = "중복 그룹을 펼친 뒤 실제 파일 경로 행을 선택하세요."
            else:
                text = "파일 행을 선택하면 위치 열기·파일 열기·경로 복사를 사용할 수 있습니다."
            self.selection_hint_var.set(text)
        except (tk.TclError, IndexError, AttributeError):
            return

    def _open_from_double_click(self, event=None) -> None:
        if event is None:
            return
        tree = event.widget
        if tree.identify_region(event.x, event.y) != "cell" and tree.identify_region(event.x, event.y) != "tree":
            return
        row = tree.identify_row(event.y)
        if not row or (tree is self.duplicate_tree and row not in self._duplicate_paths):
            return
        self.window.after_idle(self.reveal_selected_path)

    @staticmethod
    def _pack_tree(parent: tk.Widget, tree: ttk.Treeview) -> None:
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        y = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        x = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        tree.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")

    def _set_large_sort(self, key: str) -> None:
        current, reverse = self.large_sort
        self.large_sort = (key, not reverse if current == key else key in {"size", "modified"})
        self._reload_large()

    def _set_old_sort(self, key: str) -> None:
        current, reverse = self.old_sort
        self.old_sort = (key, not reverse if current == key else key == "size")
        self._reload_old()

    def _set_duplicate_sort(self, key: str) -> None:
        current, reverse = self.duplicate_sort
        self.duplicate_sort = (key, not reverse if current == key else key in {"count", "size", "reclaimable"})
        self._reload_duplicates()

    def _filter_text(self) -> str:
        return self.filter_var.get().strip().casefold()

    def _reset_filters(self) -> None:
        self.filter_var.set("")
        self.type_filter_var.set("전체")
        if self._reload_after_id is not None:
            try:
                self.window.after_cancel(self._reload_after_id)
            except tk.TclError:
                pass
            self._reload_after_id = None
        self._reload()

    def _path_type(self, path: str) -> str:
        return EXT_GROUPS.get(Path(path).suffix.casefold(), "기타")

    def _path_query_matches(self, path: str) -> bool:
        query = self._filter_text()
        if not query:
            return True
        folded_path = str(path).casefold()
        folded_name = Path(path).name.casefold()
        if any(mark in query for mark in "*?["):
            return fnmatch.fnmatch(folded_name, query) or fnmatch.fnmatch(folded_path, query)
        return query in folded_path

    def _path_type_matches(self, path: str) -> bool:
        selected_type = self.type_filter_var.get().strip() or "전체"
        return selected_type == "전체" or self._path_type(path) == selected_type

    def _path_matches(self, path: str) -> bool:
        return self._path_query_matches(path) and self._path_type_matches(path)

    def _schedule_reload(self) -> None:
        if self._reload_after_id is not None:
            try:
                self.window.after_cancel(self._reload_after_id)
            except tk.TclError:
                pass
        try:
            self._reload_after_id = self.window.after(120, self._run_scheduled_reload)
        except tk.TclError:
            self._reload_after_id = None

    def _run_scheduled_reload(self) -> None:
        self._reload_after_id = None
        self._reload()

    def _reload(self) -> None:
        self._reload_large()
        self._reload_old()
        self._reload_duplicates()

    def _reload_large(self) -> None:
        query = self._filter_text()
        items = [item for item in self.result.large_files if self._path_matches(item.path)]
        key, reverse = self.large_sort
        key_fn = {
            "size": lambda item: int(item.size),
            "modified": lambda item: float(item.modified_time),
            "path": lambda item: item.path.casefold(),
        }[key]
        items.sort(key=key_fn, reverse=reverse)
        self.large_tree.delete(*self.large_tree.get_children(""))
        self._large_paths.clear()
        for index, item in enumerate(items):
            iid = f"large-{index}"
            self._large_paths[iid] = item.path
            self.large_tree.insert("", "end", iid=iid, values=(format_size(item.size), _modified_text(item.modified_time), item.path))
        self._update_status()
        self._sync_selection_actions()

    def _reload_old(self) -> None:
        query = self._filter_text()
        items = [item for item in getattr(self.result, "old_large_files", ()) if self._path_matches(item.path)]
        key, reverse = self.old_sort
        key_fn = {
            "size": lambda item: int(item.size),
            "modified": lambda item: float(item.modified_time),
            "path": lambda item: item.path.casefold(),
        }[key]
        items.sort(key=key_fn, reverse=reverse)
        self.old_tree.delete(*self.old_tree.get_children(""))
        self._old_paths.clear()
        for index, item in enumerate(items):
            iid = f"old-{index}"
            self._old_paths[iid] = item.path
            self.old_tree.insert("", "end", iid=iid, values=(format_size(item.size), _modified_text(item.modified_time), item.path))
        self._update_status()
        self._sync_selection_actions()

    def _reload_duplicates(self) -> None:
        query = self._filter_text()
        selected_type = self.type_filter_var.get().strip() or "전체"
        groups = []
        for group in self.result.duplicate_groups:
            type_match = selected_type == "전체" or any(self._path_type_matches(path) for path in group.paths)
            hash_match = bool(query and query in group.sha256.casefold())
            query_match = not query or hash_match or any(self._path_query_matches(path) for path in group.paths)
            if type_match and query_match:
                groups.append(group)
        key, reverse = self.duplicate_sort
        key_fn = {
            "count": lambda group: len(group.paths),
            "size": lambda group: int(group.size_each),
            "reclaimable": lambda group: int(group.reclaimable_bytes),
            "hash": lambda group: group.sha256,
            "path": lambda group: min((path.casefold() for path in group.paths), default=""),
        }[key]
        groups.sort(key=key_fn, reverse=reverse)
        self.duplicate_tree.delete(*self.duplicate_tree.get_children(""))
        self._duplicate_paths.clear()
        for index, group in enumerate(groups, start=1):
            parent = f"dup-{index}"
            self.duplicate_tree.insert(
                "",
                "end",
                iid=parent,
                text=f"중복 그룹 {index}",
                values=(
                    len(group.paths),
                    format_size(group.size_each),
                    format_size(group.reclaimable_bytes),
                    group.sha256[:16] + "…",
                ),
                open=index <= 3,
            )
            for child_index, path in enumerate(group.paths, start=1):
                iid = f"{parent}-file-{child_index}"
                self._duplicate_paths[iid] = path
                self.duplicate_tree.insert(parent, "end", iid=iid, text=path, values=("", "", "", ""))
        self._update_status()
        self._sync_selection_actions()

    def _update_status(self) -> None:
        query = self._filter_text()
        large_count = len(self.large_tree.get_children("")) if hasattr(self, "large_tree") else 0
        old_count = len(self.old_tree.get_children("")) if hasattr(self, "old_tree") else 0
        duplicate_count = len(self.duplicate_tree.get_children("")) if hasattr(self, "duplicate_tree") else 0
        filters: list[str] = []
        if query:
            filters.append(f"검색 ‘{self.filter_var.get().strip()}’")
        if self.type_filter_var.get() != "전체":
            filters.append(f"유형 {self.type_filter_var.get()}")
        prefix = " · ".join(filters) + " · " if filters else ""
        fmt = lambda performed, count, unit: f"{count:,}{unit}" if performed else "미분석"
        self.status_var.set(
            f"{prefix}대용량 {fmt(self.result.performed_large, large_count, "개")} / "
            f"오래된 대용량 {fmt(self.result.performed_old, old_count, "개")} / "
            f"중복 {fmt(self.result.performed_duplicates, duplicate_count, "그룹")}"
        )

    def _selected_path(self) -> str | None:
        current = self.notebook.index(self.notebook.select())
        if current == 0:
            selected = self.large_tree.selection()
            return self._large_paths.get(selected[0]) if selected else None
        if current == 1:
            selected = self.old_tree.selection()
            return self._old_paths.get(selected[0]) if selected else None
        selected = self.duplicate_tree.selection()
        return self._duplicate_paths.get(selected[0]) if selected else None

    def reveal_selected_path(self) -> None:
        path = self._selected_path()
        if not path:
            messagebox.showinfo("파일 위치 열기", "파일 경로 행을 먼저 선택하세요.", parent=self.window)
            return
        if reveal_in_explorer(path):
            self.status_var.set(f"탐색기에서 위치를 열었습니다: {path}")
        else:
            messagebox.showerror("파일 위치 열기", "Windows 탐색기에서 위치를 열지 못했습니다.", parent=self.window)

    def open_selected_path(self) -> None:
        path = self._selected_path()
        if not path:
            messagebox.showinfo("선택 파일 열기", "파일 경로 행을 먼저 선택하세요.", parent=self.window)
            return
        if open_path_with_default_app(path):
            self.status_var.set(f"기본 앱으로 열었습니다: {path}")
        else:
            messagebox.showerror("선택 파일 열기", "파일이 없거나 기본 앱으로 열 수 없습니다.", parent=self.window)

    def copy_selected_path(self) -> None:
        path = self._selected_path()
        if not path:
            messagebox.showinfo("경로 복사", "파일 경로 행을 먼저 선택하세요.", parent=self.window)
            return
        self.window.clipboard_clear()
        self.window.clipboard_append(path)
        self.status_var.set(f"경로를 복사했습니다: {path}")

    def export_csv(self) -> None:
        if not ensure_operation_idle(self.app, self.window):
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        initial = f"Sunrise_Cleaner_File_Analysis_{stamp}.csv"
        path = filedialog.asksaveasfilename(
            parent=self.window,
            title="파일 분석 결과 CSV 저장",
            initialdir=get_desktop_path(),
            initialfile=initial,
            defaultextension=".csv",
            filetypes=(("CSV 파일", "*.csv"),),
        )
        if not path or operation_running(self.app):
            return
        try:
            created = export_file_analysis_csv(path, self.result)
            self.status_var.set(f"CSV 저장 완료: {created}")
            messagebox.showinfo("내보내기 완료", f"파일 분석 결과를 저장했습니다.\n{created}", parent=self.window)
        except Exception as exc:
            messagebox.showerror("내보내기 실패", str(exc), parent=self.window)


def show_file_analysis_results(app):
    result = getattr(app, "last_file_analysis", None)
    if result is None:
        messagebox.showinfo(
            "파일 분석 결과",
            "아직 표시할 파일 분석 결과가 없습니다.\n드라이브 작업 센터에서 대용량·중복·오래된 파일 분석을 먼저 실행하세요.",
            parent=app,
        )
        return None
    dialog = FileAnalysisResultsDialog(app, result)
    app.file_analysis_results_dialog = dialog
    return dialog.window
