from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from system_optimizer.config import COLORS
from system_optimizer.core.diagnostic_results_export import (
    DiagnosticResultRow,
    collect_diagnostic_rows,
    export_diagnostic_results_csv,
    export_diagnostic_results_json,
)
from system_optimizer.ui.popup_chrome import create_popup_window
from system_optimizer.ui.state import operation_running, ensure_operation_idle
from system_optimizer.utils.paths import get_desktop_path


CATEGORY_LABELS = ("전체", "보안 노출", "Windows 시스템", "저장장치")


class DiagnosticResultsDialog:
    """Unified read-only browser for security and system diagnostic results."""

    def __init__(self, app) -> None:
        self.app = app
        self.rows = collect_diagnostic_rows(
            security_scan=getattr(app, "last_security_scan", None),
            system_diagnostics=getattr(app, "last_system_diagnostics", None),
            storage_diagnostics=getattr(app, "last_storage_diagnostics", None),
        )
        self.filter_var = tk.StringVar(value="")
        self.category_var = tk.StringVar(value="전체")
        self.status_var = tk.StringVar(value="")
        self.detail_var = tk.StringVar(value="행을 선택하면 근거·권고·대상 정보를 표시합니다.")
        self.sort_key = "category"
        self.sort_reverse = False
        self._row_by_iid: dict[str, DiagnosticResultRow] = {}

        self.window, body = create_popup_window(
            app,
            "진단 결과 센터",
            width=1120,
            height=700,
            min_width=860,
            min_height=520,
        )
        self._build_summary(body)
        self._build_toolbar(body)
        self._build_table(body)
        self.filter_var.trace_add("write", lambda *_args: self._reload())
        self.category_var.trace_add("write", lambda *_args: self._reload())
        self._reload()

    def _build_summary(self, parent: tk.Widget) -> None:
        frame = tk.Frame(parent, bg="#F7FAFD")
        frame.pack(fill="x", padx=12, pady=(12, 7))
        security_count = sum(1 for row in self.rows if row.category == "보안 노출" and row.item_type == "검토 파일")
        system_issue_count = sum(1 for row in self.rows if row.category == "Windows 시스템" and row.item_type == "문제 카드")
        storage_rows = [row for row in self.rows if row.category == "저장장치" and row.item_type == "종합 평가"]
        storage_state = storage_rows[0].title if storage_rows else "미실행"
        items = (
            ("전체 결과", f"{len(self.rows):,}건"),
            ("보안 검토", f"{security_count:,}건"),
            ("시스템 문제", f"{system_issue_count:,}건"),
            ("저장장치", storage_state),
        )
        for column, (title, value) in enumerate(items):
            frame.grid_columnconfigure(column, weight=1, uniform="diagnostic_summary")
            cell = tk.Frame(frame, bg="#F7FAFD")
            cell.grid(row=0, column=column, sticky="ew", padx=5, pady=7)
            tk.Label(cell, text=title, bg="#F7FAFD", fg=COLORS["muted"], font=("Malgun Gothic", 9)).pack(anchor="w")
            tk.Label(cell, text=value, bg="#F7FAFD", fg=COLORS["header"], font=("Malgun Gothic", 11, "bold")).pack(anchor="w", pady=(2, 0))

    def _build_toolbar(self, parent: tk.Widget) -> None:
        row = tk.Frame(parent, bg="white")
        row.pack(fill="x", padx=12, pady=(0, 7))
        self.toolbar = row
        tk.Label(row, text="범위", bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9, "bold")).pack(side="left")
        self.category_combo = ttk.Combobox(row, textvariable=self.category_var, state="readonly", values=CATEGORY_LABELS, width=14)
        self.category_combo.pack(side="left", padx=(7, 10))
        tk.Label(row, text="검색", bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9, "bold")).pack(side="left")
        self.search_entry = ttk.Entry(row, textvariable=self.filter_var, width=28)
        self.search_entry.pack(side="left", padx=(7, 5), fill="x", expand=True)
        ttk.Button(row, text="초기화", command=self._reset_filter).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="선택 내용 복사", command=self.copy_selected).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="CSV 저장", command=self.export_csv).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="JSON 저장", command=self.export_json).pack(side="left")

    def _build_table(self, parent: tk.Widget) -> None:
        pane = tk.PanedWindow(parent, orient="vertical", sashwidth=5, bg="#E5EBF1", bd=0)
        table_wrap = tk.Frame(pane, bg="white")
        detail_wrap = tk.Frame(pane, bg="#F8FAFC")
        pane.add(table_wrap, minsize=205, stretch="always")
        pane.add(detail_wrap, minsize=68, stretch="never")

        columns = ("category", "type", "status", "title", "summary", "target")
        self.tree = ttk.Treeview(table_wrap, columns=columns, show="headings", selectmode="browse")
        headings = {
            "category": "범위", "type": "구분", "status": "상태", "title": "항목",
            "summary": "요약", "target": "대상 / 경로",
        }
        widths = {
            "category": 105, "type": 110, "status": 90, "title": 180, "summary": 360, "target": 260,
        }
        for key in columns:
            self.tree.heading(key, text=headings[key], command=lambda k=key: self._set_sort(k))
            self.tree.column(key, width=widths[key], minwidth=70 if key != "summary" else 180, anchor="w", stretch=key in {"summary", "target"})
        table_wrap.grid_rowconfigure(0, weight=1)
        table_wrap.grid_columnconfigure(0, weight=1)
        y = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        x = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._update_detail())

        tk.Label(detail_wrap, text="선택 항목 상세", bg="#F8FAFC", fg=COLORS["muted"], font=("Malgun Gothic", 9, "bold")).pack(anchor="w", padx=10, pady=(7, 2))
        self.detail_label = tk.Label(
            detail_wrap, textvariable=self.detail_var, bg="#F8FAFC", fg=COLORS["text"],
            font=("Malgun Gothic", 9), justify="left", anchor="nw", wraplength=1000,
        )
        self.detail_label.pack(fill="both", expand=True, padx=10, pady=(0, 7))

        footer = tk.Frame(parent, bg="white")
        footer.pack(fill="x", padx=14, pady=(0, 10))
        tk.Label(footer, textvariable=self.status_var, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w").pack(side="left", fill="x", expand=True)
        self.read_only_label = tk.Label(footer, text="읽기 전용 · 자동복구/자동삭제 없음", bg="white", fg=COLORS["success"], font=("Malgun Gothic", 9, "bold"))
        self.read_only_label.pack(side="right")
        # Reserve the footer first so the compact 860x520 envelope cannot let
        # the resizable PanedWindow push safety/status text below the viewport.
        footer.pack_forget()
        footer.pack(side="bottom", fill="x", padx=14, pady=(0, 8))
        pane.pack(side="top", fill="both", expand=True, padx=12, pady=(0, 5))

    def _reset_filter(self) -> None:
        self.category_var.set("전체")
        self.filter_var.set("")

    def _set_sort(self, key: str) -> None:
        if self.sort_key == key:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_key = key
            self.sort_reverse = key in {"status"}
        self._reload()

    def _visible_rows(self) -> list[DiagnosticResultRow]:
        category = self.category_var.get().strip()
        query = self.filter_var.get().strip().casefold()
        rows = [row for row in self.rows if category == "전체" or row.category == category]
        if query:
            rows = [row for row in rows if query in row.searchable_text()]
        attr = {
            "category": "category", "type": "item_type", "status": "status",
            "title": "title", "summary": "summary", "target": "target",
        }.get(self.sort_key, "category")
        rows.sort(key=lambda row: str(getattr(row, attr, "")).casefold(), reverse=self.sort_reverse)
        return rows

    def _reload(self) -> None:
        rows = self._visible_rows()
        self.tree.delete(*self.tree.get_children(""))
        self._row_by_iid.clear()
        for index, row in enumerate(rows):
            iid = f"diagnostic-{index}"
            self._row_by_iid[iid] = row
            self.tree.insert("", "end", iid=iid, values=(row.category, row.item_type, row.status, row.title, row.summary, row.target))
        prefix = f"검색 ‘{self.filter_var.get().strip()}’ · " if self.filter_var.get().strip() else ""
        self.status_var.set(f"{prefix}{self.category_var.get()} {len(rows):,}건 / 전체 {len(self.rows):,}건")
        self.detail_var.set("행을 선택하면 근거·권고·대상 정보를 표시합니다.")

    def _selected_row(self) -> DiagnosticResultRow | None:
        selected = self.tree.selection()
        return self._row_by_iid.get(selected[0]) if selected else None

    @staticmethod
    def _row_detail(row: DiagnosticResultRow) -> str:
        parts = [
            f"범위: {row.category} / 구분: {row.item_type} / 상태: {row.status}",
            f"항목: {row.title}",
            f"요약: {row.summary}",
        ]
        if row.detail:
            parts.append(f"상세/권고: {row.detail}")
        if row.target:
            parts.append(f"대상: {row.target}")
        if row.source:
            parts.append(f"출처: {row.source}")
        if row.confidence:
            parts.append(f"신뢰도: {row.confidence}")
        return "\n".join(parts)

    def _update_detail(self) -> None:
        row = self._selected_row()
        self.detail_var.set(self._row_detail(row) if row else "행을 선택하면 근거·권고·대상 정보를 표시합니다.")

    def copy_selected(self) -> None:
        row = self._selected_row()
        if row is None:
            messagebox.showinfo("선택 내용 복사", "복사할 진단 결과 행을 먼저 선택하세요.", parent=self.window)
            return
        text = self._row_detail(row)
        self.window.clipboard_clear()
        self.window.clipboard_append(text)
        self.status_var.set(f"선택 내용을 복사했습니다: {row.title}")

    def export_csv(self) -> None:
        self._export("csv")

    def export_json(self) -> None:
        self._export("json")

    def _export(self, kind: str) -> None:
        if not ensure_operation_idle(self.app, self.window):
            return
        rows = self._visible_rows()
        if not rows:
            messagebox.showinfo("내보내기", "현재 필터 조건에 내보낼 결과가 없습니다.", parent=self.window)
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        ext = ".csv" if kind == "csv" else ".json"
        path = filedialog.asksaveasfilename(
            parent=self.window,
            title=f"진단 결과 {kind.upper()} 저장",
            initialdir=get_desktop_path(),
            initialfile=f"Sunrise_Cleaner_Diagnostics_{stamp}{ext}",
            defaultextension=ext,
            filetypes=((f"{kind.upper()} 파일", f"*{ext}"),),
        )
        if not path or operation_running(self.app):
            return
        try:
            created = export_diagnostic_results_csv(path, rows) if kind == "csv" else export_diagnostic_results_json(path, rows)
            self.status_var.set(f"{kind.upper()} 저장 완료: {created}")
            messagebox.showinfo("내보내기 완료", f"현재 필터 결과 {len(rows):,}건을 저장했습니다.\n{created}", parent=self.window)
        except Exception as exc:
            messagebox.showerror("내보내기 실패", str(exc), parent=self.window)


def show_diagnostic_results(app):
    rows = collect_diagnostic_rows(
        security_scan=getattr(app, "last_security_scan", None),
        system_diagnostics=getattr(app, "last_system_diagnostics", None),
        storage_diagnostics=getattr(app, "last_storage_diagnostics", None),
    )
    if not rows:
        messagebox.showinfo(
            "진단 결과",
            "아직 표시할 진단 결과가 없습니다.\n보안 노출 점검, 시스템 진단 또는 드라이브 건강 진단을 실행하세요.",
            parent=app,
        )
        return None
    dialog = DiagnosticResultsDialog(app)
    app.diagnostic_results_dialog = dialog
    return dialog.window
