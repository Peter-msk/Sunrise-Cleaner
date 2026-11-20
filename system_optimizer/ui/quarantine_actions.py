from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk

from system_optimizer.config import COLORS
from system_optimizer.core.quarantine import (
    DEFAULT_RETENTION_DAYS,
    list_quarantine_items,
    purge_expired_quarantine,
    restore_quarantine_item,
)
from system_optimizer.utils.filesystem import format_size
from system_optimizer.utils.resources import try_apply_window_icon
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.ui.popup_chrome import apply_build_test_window_visibility, bind_escape_to_close


_QUARANTINE_SCOPE = StyleScope("QuarantineCenter")
_QUARANTINE_STYLES = {
    "header": _QUARANTINE_SCOPE.name("Header", "TLabel"),
    "table": _QUARANTINE_SCOPE.name("Table", "Treeview"),
    "button": _QUARANTINE_SCOPE.name("Button", "TButton"),
}


def _apply_quarantine_styles(window) -> None:
    style = ttk.Style(window)
    style.configure(_QUARANTINE_STYLES["header"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 11, "bold"))
    style.configure(
        _QUARANTINE_STYLES["table"],
        background=COLORS["surface"],
        fieldbackground=COLORS["surface"],
        foreground=COLORS["text"],
        font=("Malgun Gothic", 9),
        rowheight=26,
    )
    style.configure(f"{_QUARANTINE_STYLES['table']}.Heading", font=("Malgun Gothic", 9, "bold"))
    style.configure(_QUARANTINE_STYLES["button"], font=("Malgun Gothic", 9), padding=4)


class QuarantineCenterDialog(tk.Toplevel):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        apply_build_test_window_visibility(self, master)
        self.title("Sunrise Cleaner - 격리·복원 센터")
        self.transient(master)
        bind_escape_to_close(self)
        self._apply_geometry(master)
        try_apply_window_icon(self)
        self._items = ()
        self._busy = False
        owner = master.winfo_toplevel()
        register_style_owner(owner, "quarantine-center-dialog", lambda: _apply_quarantine_styles(owner))

        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="격리·복원 센터", style=_QUARANTINE_STYLES["header"]).pack(anchor="w")
        ttk.Label(
            outer,
            text=(
                f"사용자 영역 파일의 검증된 복사본을 관리합니다. 기본 보존 기간은 {DEFAULT_RETENTION_DAYS}일이며, "
                "보존 기간 만료 항목도 영구 삭제 전 별도 승인이 필요합니다."
            ),
            wraplength=920,
        ).pack(anchor="w", pady=(2, 8))

        frame = ttk.Frame(outer)
        frame.pack(fill="both", expand=True)
        columns = ("status", "size", "created", "expires", "original")
        self.tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse", style=_QUARANTINE_STYLES["table"])
        labels = {"status": "상태", "size": "크기", "created": "격리 시각", "expires": "보존 만료", "original": "원래 경로"}
        widths = {"status": 90, "size": 90, "created": 150, "expires": 150, "original": 520}
        for column in columns:
            self.tree.heading(column, text=labels[column])
            self.tree.column(column, width=widths[column], minwidth=70, anchor="w")
        y_scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        x_scroll = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.status_var = tk.StringVar()
        ttk.Label(outer, textvariable=self.status_var, foreground="#56657A").pack(anchor="w", pady=(7, 0))
        actions = ttk.Frame(outer)
        actions.pack(fill="x", side="bottom", pady=(8, 0), before=frame)
        self.restore_button = ttk.Button(actions, text="선택 항목 복원", command=self.restore_selected, style=_QUARANTINE_STYLES["button"])
        self.restore_button.pack(side="left")
        self.purge_button = ttk.Button(actions, text="만료 항목 영구 삭제", command=self.purge_expired, style=_QUARANTINE_STYLES["button"])
        self.purge_button.pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="새로 고침", command=self.refresh, style=_QUARANTINE_STYLES["button"]).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="닫기", command=self.destroy, style=_QUARANTINE_STYLES["button"]).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._update_actions())
        self.refresh()

    def _apply_geometry(self, master: tk.Misc) -> None:
        try:
            owner = master.winfo_toplevel()
            if hasattr(owner, "_screen_work_area"):
                x0, y0, work_w, work_h = owner._screen_work_area()
            else:
                x0, y0, work_w, work_h = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()
            width = min(980, max(720, int(work_w) - 40))
            height = min(520, max(400, int(work_h) - 40))
            x = int(x0) + max(0, (int(work_w) - width) // 2)
            y = int(y0) + max(0, (int(work_h) - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
            self.minsize(min(720, width), min(400, height))
        except Exception:
            self.geometry("900x500")
            self.minsize(720, 400)

    def refresh(self) -> None:
        self._items = list_quarantine_items(include_restored=True)
        for iid in self.tree.get_children(""):
            self.tree.delete(iid)
        for item in self._items:
            self.tree.insert(
                "",
                "end",
                iid=item.item_id,
                values=(
                    item.status,
                    format_size(item.size_bytes),
                    item.created_utc.replace("T", " ")[:19],
                    item.expires_utc.replace("T", " ")[:19],
                    item.original_path,
                ),
            )
        active = sum(1 for item in self._items if item.status == "quarantined")
        self.status_var.set(f"목록 {len(self._items):,}개 · 복원 가능 {active:,}개 · 실패 시 원본/격리본 보존")
        self._update_actions()

    def _selected_item(self):
        selected = self.tree.selection()
        if not selected:
            return None
        item_id = selected[0]
        return next((item for item in self._items if item.item_id == item_id), None)

    def _update_actions(self) -> None:
        item = self._selected_item()
        enabled = item is not None and item.status == "quarantined" and not self._busy
        self.restore_button.configure(state="normal" if enabled else "disabled")
        self.purge_button.configure(state="normal" if not self._busy else "disabled")

    def restore_selected(self) -> None:
        item = self._selected_item()
        if item is None or item.status != "quarantined" or self._busy:
            return
        if not messagebox.askyesno("복원 확인", f"다음 파일을 복원하시겠습니까?\n\n{item.original_path}", parent=self):
            return
        self._busy = True
        self._update_actions()
        self.status_var.set("복원 중 · SHA-256 검증 후 원래 경로에 기록합니다")

        def worker() -> None:
            result = restore_quarantine_item(item.item_id)
            try:
                self.after(0, lambda: self._restore_finished(result.detail))
            except tk.TclError:
                pass

        threading.Thread(target=worker, name="sunrise-restore", daemon=True).start()

    def _restore_finished(self, detail: str) -> None:
        self._busy = False
        if self.winfo_exists():
            self.refresh()
            messagebox.showinfo("복원 결과", detail, parent=self)

    def purge_expired(self) -> None:
        if self._busy:
            return
        if not messagebox.askyesno(
            "영구 삭제 확인",
            "보존 기간이 지난 격리 복사본을 영구 삭제합니다. 원래 경로로 복원할 수 없게 됩니다. 계속하시겠습니까?",
            parent=self,
        ):
            return
        results = purge_expired_quarantine(approved=True)
        self.refresh()
        messagebox.showinfo("영구 삭제 결과", f"만료 항목 처리 {len(results):,}개", parent=self)


def show_quarantine_center(app) -> None:
    dialog = QuarantineCenterDialog(app)
    dialog.grab_set()
    dialog.focus_force()
