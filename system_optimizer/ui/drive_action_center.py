from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from system_optimizer.config import APP_NAME, COLORS
from system_optimizer.core.file_analysis import FileAnalysisResult, analyze_file_roots
from system_optimizer.ui.drive_action_style import ACTION_CARD_BG, make_drive_action_button
from system_optimizer.ui.popup_chrome import create_popup_window
from system_optimizer.utils.filesystem import format_size
from system_optimizer.utils.paths import reveal_in_explorer


class DriveSpaceDetailsDialog:
    def __init__(self, app, drives: tuple[str, ...]) -> None:
        self.app = app
        self.drives = drives
        self.window, body = create_popup_window(
            app,
            "드라이브 공간 상세",
            width=980,
            height=620,
            min_width=760,
            min_height=480,
        )
        title = tk.Label(
            body,
            text="상위 사용처 · 파일 유형별 사용량",
            bg="white",
            fg=COLORS["header"],
            font=("Malgun Gothic", 13, "bold"),
            anchor="w",
        )
        title.pack(fill="x", padx=14, pady=(12, 7))
        note = tk.Label(
            body,
            text="최근 드라이브 분석에서 실제 수집한 결과입니다. 파일 삭제나 시스템 변경은 수행하지 않습니다.",
            bg="white",
            fg=COLORS["muted"],
            font=("Malgun Gothic", 9),
            anchor="w",
        )
        note.pack(fill="x", padx=14, pady=(0, 8))

        self.notebook = ttk.Notebook(body)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 7))
        self.top_trees: dict[str, ttk.Treeview] = {}
        analyses = getattr(app, "last_directory_analysis", {}) or {}
        for drive in drives:
            page = tk.Frame(self.notebook, bg="white")
            self.notebook.add(page, text=drive)
            summary = analyses.get(drive)
            if summary is None:
                tk.Label(
                    page,
                    text="이 드라이브의 상세 사용량 결과가 없습니다. 먼저 드라이브 분석을 실행하세요.",
                    bg="white",
                    fg=COLORS["muted"],
                    font=("Malgun Gothic", 10),
                ).pack(anchor="w", padx=12, pady=12)
                continue

            top_box = ttk.LabelFrame(page, text="상위 폴더/파일")
            top_box.pack(fill="both", expand=True, padx=10, pady=(10, 6))
            top_tree = ttk.Treeview(top_box, columns=("size", "path"), show="headings", height=8)
            top_tree.heading("size", text="크기")
            top_tree.heading("path", text="경로")
            top_tree.column("size", width=130, anchor="e", stretch=False)
            top_tree.column("path", width=700, anchor="w", stretch=True)
            top_tree.pack(fill="both", expand=True, padx=6, pady=6)
            self.top_trees[str(page)] = top_tree
            top_tree.bind("<Double-1>", lambda _event: self._reveal_selected(), add="+")
            for path, size in getattr(summary, "top_items", ()) or ():
                top_tree.insert("", "end", values=(format_size(int(size)), path))

            type_box = ttk.LabelFrame(page, text="파일 유형별 사용량")
            type_box.pack(fill="x", padx=10, pady=(0, 10))
            type_tree = ttk.Treeview(type_box, columns=("type", "size"), show="headings", height=7)
            type_tree.heading("type", text="유형")
            type_tree.heading("size", text="사용량")
            type_tree.column("type", width=260, anchor="w", stretch=True)
            type_tree.column("size", width=150, anchor="e", stretch=False)
            type_tree.pack(fill="x", padx=6, pady=6)
            for name, size in getattr(summary, "bytes_by_type", ()) or ():
                type_tree.insert("", "end", values=(name, format_size(int(size))))

        actions = tk.Frame(body, bg="white")
        actions.pack(fill="x", padx=14, pady=(0, 10))
        make_drive_action_button(actions, text="선택 위치 열기", command=self._reveal_selected).pack(side="left")
        make_drive_action_button(actions, text="경로 복사", command=self._copy_selected).pack(side="left", padx=(6, 0))
        tk.Label(
            actions,
            text="상위 사용처 행을 더블클릭해도 Windows 탐색기에서 위치를 엽니다.",
            bg="white",
            fg=COLORS["muted"],
            font=("Malgun Gothic", 8),
        ).pack(side="right")

    def _selected_path(self) -> str | None:
        try:
            tree = self.top_trees.get(str(self.notebook.select()))
            if tree is None:
                return None
            selected = tree.selection()
            if not selected:
                return None
            values = tree.item(selected[0], "values")
            return str(values[1]) if len(values) > 1 and values[1] else None
        except Exception:
            return None

    def _reveal_selected(self) -> None:
        path = self._selected_path()
        if not path:
            messagebox.showinfo("선택 위치 열기", "상위 사용처 행을 먼저 선택하세요.", parent=self.window)
            return
        if not reveal_in_explorer(path):
            messagebox.showerror("선택 위치 열기", "Windows 탐색기에서 위치를 열지 못했습니다.", parent=self.window)

    def _copy_selected(self) -> None:
        path = self._selected_path()
        if not path:
            messagebox.showinfo("경로 복사", "상위 사용처 행을 먼저 선택하세요.", parent=self.window)
            return
        self.window.clipboard_clear()
        self.window.clipboard_append(path)


def _selected_drives(app) -> tuple[str, ...]:
    panel = getattr(app, "drive_analysis_panel", None)
    if panel is not None:
        try:
            drives = tuple(panel.selected_drives())
            if drives:
                return drives
        except Exception:
            pass
    diagnostics = getattr(app, "last_storage_diagnostics", None)
    drives = tuple(getattr(diagnostics, "drives", ()) or ())
    if drives:
        return tuple(dict.fromkeys(str(d).strip().upper().rstrip("\\") for d in drives if str(d).strip()))
    default_drive = str(os.environ.get("SystemDrive") or "C:").strip().upper().rstrip("\\")
    return (default_drive,)


def _drive_roots(drives: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(f"{drive}\\" for drive in drives)


from system_optimizer.ui.state import operation_running
from system_optimizer.ui.task_lifecycle import closing, registry, start_worker


class DriveActionCenterDialog:
    """Executable, non-admin drive actions derived from the latest drive analysis."""

    def __init__(self, app) -> None:
        self.app = app
        self.drives = _selected_drives(app)
        self.cancel_token = threading.Event()
        self.worker: threading.Thread | None = None
        self._worker_events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._poll_after_id: str | None = None
        self._closing = False
        self._busy = False
        self._task = None
        self._close_requested = False
        self.window, body = create_popup_window(
            app,
            "드라이브 작업 센터",
            width=980,
            height=700,
            min_width=800,
            min_height=540,
        )
        self.window.update_idletasks()
        self.compact_layout = self.window.winfo_height() < 620
        self.status_var = tk.StringVar(value="대기 · 실행할 기능을 선택하세요")
        self.progress_var = tk.DoubleVar(value=0.0)
        self._buttons: list[tk.Button] = []
        self._reading_buttons: set[tk.Button] = set()
        self.action_buttons: dict[str, ttk.Button] = {}
        self._build(body)
        self.window.protocol("WM_DELETE_WINDOW", self._request_close)
        self.window.bind("<Escape>", self._request_close)
        self.window.bind("<Destroy>", self._on_destroy, add="+")

    def _build(self, parent: tk.Widget) -> None:
        header = tk.Frame(parent, bg="white")
        header.pack(fill="x", padx=14, pady=(12, 8))
        tk.Label(
            header,
            text="드라이브 분석 후 바로 실행할 수 있는 기능",
            bg="white",
            fg=COLORS["header"],
            font=("Malgun Gothic", 13, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text=f"대상: {', '.join(self.drives)} · 관리자 권한이나 시스템 복구 명령 없이 현재 사용자 권한에서 동작합니다.",
            bg="white",
            fg=COLORS["muted"],
            font=("Malgun Gothic", 9),
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

        grid = tk.Frame(parent, bg="white")
        grid.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        for col in range(2):
            grid.grid_columnconfigure(col, weight=1, uniform="drive_action")
        for row in range(4):
            grid.grid_rowconfigure(row, weight=1)

        actions = (
            ("대용량 파일 찾기", "선택 드라이브에서 100MB 이상 큰 파일을 찾아 크기순으로 표시합니다.", "큰 파일 찾기", self._scan_large),
            ("중복 파일 찾기", "10MB 이상 파일을 크기→부분 해시→전체 SHA-256 순으로 검증해 중복 그룹을 찾습니다.", "중복 찾기", self._scan_duplicates),
            ("오래된 대용량 찾기", "180일 이상 수정되지 않은 100MB 이상 파일을 찾아 정리 검토 대상을 보여줍니다.", "오래된 파일 찾기", self._scan_old),
            ("폴더 선택 분석", "사용자가 고른 폴더만 대용량·중복·오래된 파일 기준으로 분석합니다.", "폴더 선택", self._scan_folder),
            ("상위 사용처 보기", "최근 드라이브 분석의 상위 폴더/파일과 파일 유형별 사용량을 확인합니다.", "사용처 보기", self._show_space_details),
            ("탐색기에서 드라이브 열기", "분석한 드라이브 루트를 Windows 탐색기에서 바로 엽니다.", "드라이브 열기", self._open_drives),
            ("임시·캐시 정리", "검증된 Temp/Cache 후보만 다시 선별하고 사용자 최종 승인 후 정리합니다.", "정리 후보 보기", self._start_safe_cleanup),
            ("최근 파일 분석 결과", "최근 대용량·중복·오래된 파일 결과를 열고 위치 열기·CSV 내보내기를 사용합니다.", "결과 열기", self._show_recent_results),
        )
        for index, (title, description, button_text, command) in enumerate(actions):
            row, col = divmod(index, 2)
            card = tk.Frame(grid, bg=ACTION_CARD_BG, highlightthickness=1, highlightbackground=COLORS["border"])
            card.grid(row=row, column=col, sticky="nsew", padx=(0, 5) if col == 0 else (5, 0), pady=3)
            card.grid_columnconfigure(0, weight=1)
            tk.Label(
                card, text=title, bg=ACTION_CARD_BG, fg=COLORS["header"],
                font=("Malgun Gothic", 10, "bold"), anchor="w",
            ).grid(row=0, column=0, sticky="ew", padx=10, pady=(5 if self.compact_layout else 5, 2))
            button_row = 1
            if not self.compact_layout:
                tk.Label(
                    card, text=description, bg=ACTION_CARD_BG, fg=COLORS["muted"],
                    font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=390,
                ).grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 4))
                button_row = 2
            btn = make_drive_action_button(
                card,
                text=button_text,
                command=command,
                font_size=10,
                padx=10,
                pady=4,
            )
            btn.grid(row=button_row, column=0, sticky="e", padx=10, pady=(0, 5 if self.compact_layout else 6))
            self._buttons.append(btn)
            self.action_buttons[title] = btn
            if title in {"상위 사용처 보기", "탐색기에서 드라이브 열기", "최근 파일 분석 결과"}:
                self._reading_buttons.add(btn)

        footer = tk.Frame(parent, bg="white")
        footer.pack(fill="x", padx=14, pady=(0, 12))
        footer.grid_columnconfigure(0, weight=1)
        # Local progressbar style; do not change the global ttk theme.
        ttk.Style(self.window).configure(
            "DriveTask.Horizontal.TProgressbar", thickness=13,
            troughcolor=COLORS["surface"], background=COLORS["primary"],
        )
        self.progress_bar = ttk.Progressbar(
            footer, maximum=100, variable=self.progress_var, style="DriveTask.Horizontal.TProgressbar"
        )
        self.progress_bar.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.cancel_button = ttk.Button(footer, text="작업 중지", command=self._cancel, state="disabled")
        self.cancel_button.grid(row=0, column=1, sticky="e")
        self.status_label = tk.Label(
            footer, textvariable=self.status_var, bg="white", fg=COLORS["muted"],
            font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=740,
        )
        self.status_label.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        self._refresh_available_actions()

    def _schedule_worker_poll(self) -> None:
        if self._closing:
            return
        try:
            self._poll_after_id = self.window.after(80, self._poll_worker_events)
        except tk.TclError:
            self._poll_after_id = None

    def _poll_worker_events(self) -> None:
        self._poll_after_id = None
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._worker_events.get_nowait()
                if kind == "progress":
                    ratio, text = payload  # type: ignore[misc]
                    self.progress_var.set(max(0.0, min(100.0, float(ratio) * 100.0)))
                    self.status_var.set(str(text))
                elif kind in {"result", "error"} and self.worker is not None and self.worker.is_alive():
                    self._worker_events.put((kind, payload))
                    break
                elif kind == "result":
                    result, label = payload  # type: ignore[misc]
                    self._finish_scan(result, str(label))
                elif kind == "error":
                    self._fail_scan(str(payload))
        except queue.Empty:
            pass
        except Exception as exc:
            self.cancel_token.set()
            self.app.logger.log(f"파일 분석 결과 처리 오류: {exc}", "ERROR")
            self._fail_scan(str(exc))
        if self._close_requested and not self._busy and not (self.worker and self.worker.is_alive()):
            self._request_close()
        elif self._busy or (self.worker is not None and self.worker.is_alive()) or not self._worker_events.empty():
            self._schedule_worker_poll()

    def _on_destroy(self, event=None) -> None:
        if event is not None and getattr(event, "widget", None) is not self.window:
            return
        self._closing = True
        self.cancel_token.set()
        registry(self.app).finish(self._task)
        self._task = None
        self._poll_after_id = None

    def _request_close(self, _event=None):
        if self._busy or (self.worker and self.worker.is_alive()):
            self._close_requested = True
            self._cancel()
            return "break"
        self._closing = True
        self.cancel_token.set()
        if self._poll_after_id is not None:
            try:
                self.window.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            self._poll_after_id = None
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        return "break"

    def _refresh_available_actions(self) -> None:
        """Keep read-only destinations useful without showing dead-end actions."""
        for title, button in self.action_buttons.items():
            available = True
            if title == "최근 파일 분석 결과":
                available = getattr(self.app, "last_file_analysis", None) is not None
            elif title == "상위 사용처 보기":
                available = bool(getattr(self.app, "last_directory_analysis", None))
            if self._busy and button not in self._reading_buttons:
                available = False
            button.configure(state="normal" if available else "disabled")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in self._buttons:
            button.configure(state="normal" if busy and button in self._reading_buttons else
                             "disabled" if busy else "normal")
        self._refresh_available_actions()
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def _cancel(self) -> None:
        self.cancel_token.set()
        self.status_var.set("중지 요청 · 안전한 경계에서 분석을 마칩니다")

    def _scan_large(self) -> None:
        self._start_scan(_drive_roots(self.drives), mode="large")

    def _scan_duplicates(self) -> None:
        self._start_scan(_drive_roots(self.drives), mode="duplicate")

    def _scan_old(self) -> None:
        self._start_scan(_drive_roots(self.drives), mode="old")

    def _scan_folder(self) -> None:
        initial = _drive_roots(self.drives)[0] if self.drives else os.path.expanduser("~")
        path = filedialog.askdirectory(parent=self.window, title="분석할 폴더 선택", initialdir=initial)
        if path:
            self._start_scan((path,), mode="all")

    def _start_scan(self, roots: tuple[str, ...], *, mode: str) -> None:
        if closing(self.app):
            return
        if operation_running(self.app) or self._busy or (self.worker is not None and self.worker.is_alive()):
            messagebox.showinfo("파일 분석", "현재 분석이 끝난 뒤 다시 실행하세요.", parent=self.window)
            return
        self.cancel_token = threading.Event()
        token = self.cancel_token
        self.progress_var.set(0.0)
        self._set_busy(True)
        labels = {
            "large": "대용량 파일 분석",
            "duplicate": "중복 파일 분석",
            "old": "오래된 대용량 파일 분석",
            "all": "선택 폴더 종합 분석",
        }
        self.status_var.set(f"{labels[mode]} 시작")

        def progress(ratio: float, text: str) -> None:
            self._worker_events.put(("progress", (float(ratio), str(text))))

        kwargs = dict(
            large_min_bytes=100 * 1024 * 1024,
            duplicate_min_bytes=10 * 1024 * 1024,
            max_files=200_000,
            max_seconds=180.0,
            max_large_results=200,
            max_duplicate_groups=150,
            old_min_bytes=100 * 1024 * 1024,
            old_min_age_days=180,
            max_old_results=200,
        )
        if mode == "large":
            kwargs.update(include_large=True, include_duplicates=False, include_old_large=False)
        elif mode == "duplicate":
            kwargs.update(include_large=False, include_duplicates=True, include_old_large=False)
        elif mode == "old":
            kwargs.update(include_large=False, include_duplicates=False, include_old_large=True)
        else:
            kwargs.update(include_large=True, include_duplicates=True, include_old_large=True)

        def run() -> None:
            try:
                result = analyze_file_roots(roots, token, progress, **kwargs)
                self._worker_events.put(("result", (result, labels[mode])))
            except Exception as exc:
                self._worker_events.put(("error", str(exc)))

        self.worker = threading.Thread(target=run, daemon=False)
        try:
            self._task = start_worker(self.app, self.worker, labels[mode], cancel=token, pending_ui=True)
        except Exception as exc:
            self._fail_scan(str(exc))
            return
        self._schedule_worker_poll()

    def _finish_scan(self, result: FileAnalysisResult, label: str) -> None:
        registry(self.app).finish(self._task)
        self._task = None
        self.worker = None
        self._set_busy(False)
        if not result.cancelled:
            self.progress_var.set(100.0)
        self.app.last_file_analysis = result
        self._refresh_available_actions()
        workflow = getattr(self.app, "workflow", None)
        if workflow is not None:
            try:
                workflow.last_file_analysis = result
            except Exception:
                pass
        if hasattr(self.app, "refresh_dashboard"):
            try:
                self.app.refresh_dashboard(refresh_disk_usage=False)
            except Exception:
                pass
        if result.cancelled:
            self.status_var.set(
                f"{label} 중지됨 · 현재까지 파일 {result.scanned_files:,}개 분석 · 최근 결과에서 확인할 수 있습니다"
            )
            return
        suffix = " · 일부 결과" if result.truncated else ""
        self.status_var.set(
            f"{label} 완료{suffix} · 파일 {result.scanned_files:,}개 / 큰 파일 {len(result.large_files):,} / 오래된 {len(getattr(result, 'old_large_files', ())):,} / 중복 {len(result.duplicate_groups):,}"
        )
        if closing(self.app) or self._close_requested:
            return
        try:
            self.app.show_file_analysis_results()
        except Exception:
            pass

    def _fail_scan(self, message: str) -> None:
        registry(self.app).finish(self._task)
        self._task = None
        self.worker = None
        self._set_busy(False)
        self.progress_var.set(0.0)
        self.status_var.set("분석 실패 · 세부 내용을 확인하세요")
        if not closing(self.app) and not self._close_requested:
            messagebox.showerror("드라이브 파일 분석", message, parent=self.window)

    def _show_space_details(self) -> None:
        DriveSpaceDetailsDialog(self.app, self.drives)

    def _open_drives(self) -> None:
        opened = 0
        for root in _drive_roots(self.drives)[:4]:
            if os.path.isdir(root) and reveal_in_explorer(root):
                opened += 1
        if not opened:
            messagebox.showwarning("탐색기 열기", "현재 Windows에서 열 수 있는 드라이브를 찾지 못했습니다.", parent=self.window)
        else:
            self.status_var.set(f"Windows 탐색기에서 드라이브 {opened}개를 열었습니다")

    def _start_safe_cleanup(self) -> None:
        if closing(self.app):
            return
        if operation_running(self.app):
            messagebox.showinfo("작업 실행 중", "현재 작업이 끝난 뒤 다시 실행하세요.", parent=self.window)
            return
        panel = getattr(self.app, "drive_analysis_panel", None)
        if panel is None:
            messagebox.showwarning("임시·캐시 정리", "드라이브 분석 화면을 먼저 열어 대상 드라이브를 선택하세요.", parent=self.window)
            return
        allowed: list[str] = []
        for drive in self.drives:
            try:
                summary = panel.summary_for_drive(drive)
                if bool(getattr(summary, "allow_temp_cache", False)):
                    panel.set_cleanup_choice(drive, True)
                    allowed.append(drive)
            except Exception:
                continue
        if not allowed:
            messagebox.showwarning(
                "임시·캐시 정리",
                "현재 진단에서는 안전하게 정리할 드라이브가 없습니다. 저장장치 위험 신호가 있으면 백업을 우선하세요.",
                parent=self.window,
            )
            return
        self.status_var.set("임시·캐시 정리 후보 선택 단계로 이동합니다")
        self.window.after(50, self.app.run_selected_drive_cleanup)

    def _show_recent_results(self) -> None:
        self.app.show_file_analysis_results()


def show_drive_action_center(app):
    existing = getattr(app, "drive_action_center_dialog", None)
    try:
        if existing is not None and existing.window.winfo_exists():
            existing.window.deiconify()
            existing.window.lift()
            existing.window.focus_force()
            return existing.window
    except Exception:
        pass
    dialog = DriveActionCenterDialog(app)
    app.drive_action_center_dialog = dialog
    return dialog.window
