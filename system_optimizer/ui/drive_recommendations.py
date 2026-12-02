from __future__ import annotations

import threading
import tkinter as tk
import tkinter.messagebox as mb
from tkinter import ttk

from system_optimizer.config import APP_NAME, COLORS
from system_optimizer.ui.current_ui_contract import (
    RECOMMENDATION_DIALOG_MIN_HEIGHT,
    RECOMMENDATION_DIALOG_MIN_WIDTH,
    RECOMMENDATION_DIALOG_TARGET_HEIGHT,
    RECOMMENDATION_DIALOG_TARGET_WIDTH,
)
from system_optimizer.core.drive_maintenance import (
    DriveMaintenanceResult,
    DriveRecommendation,
    build_drive_recommendations,
    execute_drive_recommendations,
)
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.ui.popup_chrome import apply_build_test_window_visibility, bind_escape_to_close
from system_optimizer.utils.resources import try_apply_window_icon
from system_optimizer.utils.filesystem import format_size


_SUCCESS_STATES = {"completed", "scheduled", "deferred", "info", "launched"}


_DIALOG_SCOPE = StyleScope("DriveRecommendation")
_DIALOG_STYLES = {
    "header": _DIALOG_SCOPE.name("Header", "TLabel"),
    "group": _DIALOG_SCOPE.name("Group", "TLabelframe"),
    "section": _DIALOG_SCOPE.name("Section", "TLabelframe"),
    "button": _DIALOG_SCOPE.name("Button", "TButton"),
    "primary_button": _DIALOG_SCOPE.name("Primary.Button", "TButton"),
    "secondary_button": _DIALOG_SCOPE.name("Secondary.Button", "TButton"),
    "check": _DIALOG_SCOPE.name("Check", "TCheckbutton"),
}


def _apply_dialog_styles(window) -> None:
    style = ttk.Style(window)
    style.configure(_DIALOG_STYLES["header"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 14, "bold"))
    for key in ("group", "section"):
        style.configure(
            _DIALOG_STYLES[key],
            background=COLORS["surface"],
            relief="solid",
            bordercolor=COLORS["border"],
        )
        style.configure(
            f"{_DIALOG_STYLES[key]}.Label",
            background=COLORS["bg"],
            foreground=COLORS["header"],
            font=("Malgun Gothic", 9, "bold"),
        )
    style.configure(_DIALOG_STYLES["button"], font=("Malgun Gothic", 10), padding=(12, 6))
    style.configure(_DIALOG_STYLES["primary_button"], font=("Malgun Gothic", 10, "bold"), padding=(14, 7), background=COLORS["primary"], foreground="#FFFFFF", borderwidth=0)
    style.map(_DIALOG_STYLES["primary_button"], background=[("disabled", "#B9D5F2"), ("pressed", COLORS["primary_dark"]), ("active", "#3790EA")], foreground=[("disabled", "#F3F7FB"), ("!disabled", "#FFFFFF")])
    style.configure(_DIALOG_STYLES["secondary_button"], font=("Malgun Gothic", 10), padding=(12, 6), background="#EEF7FF", foreground=COLORS["header"])
    style.map(_DIALOG_STYLES["secondary_button"], background=[("pressed", "#D9EAFE"), ("active", "#EAF4FF")])
    style.configure(_DIALOG_STYLES["check"], background=COLORS["surface"], foreground=COLORS["text"], font=("Malgun Gothic", 10))
    style.map(_DIALOG_STYLES["check"], background=[("active", COLORS["surface"]), ("disabled", COLORS["surface"])])


def _recommendation_copy(item: DriveRecommendation) -> tuple[str, str]:
    """Translate maintenance keys into short, explicit app/user responsibilities."""
    drives = ", ".join(item.drives)
    scope = f"{drives}에서 " if drives else ""
    copy_by_key = {
        "backup_first": (
            f"{scope}저장장치 위험 신호를 확인했습니다. Sunrise Cleaner는 복구·최적화를 실행하지 않습니다.",
            "중요한 파일을 다른 저장장치에 먼저 백업하세요.",
        ),
        "diagnostic_limited": (
            "진단 범위가 제한되어 전체 상태를 정상으로 확정할 수 없습니다.",
            "더 자세한 점검은 장치 제조사 도구 등에서 직접 확인하세요.",
        ),
        "trim_disabled": (
            "SSD TRIM/UNMAP이 꺼져 있는 것으로 확인됐습니다.",
            "Sunrise Cleaner는 Windows 전역 설정을 바꾸지 않습니다.",
        ),
        "rerun_health_limited": (
            f"{scope}CHKDSK 읽기 전용 검사를 현재 Windows 계정으로 다시 실행합니다.",
            "검사 결과를 확인하세요. Windows가 권한을 거부하면 사유가 표시됩니다.",
        ),
        "repair_file_system": (
            f"{scope}CHKDSK /F로 파일 시스템 복구를 시도합니다. UAC를 띄우거나 볼륨을 강제로 분리하지 않습니다.",
            "중요한 파일을 백업하세요. 시스템 드라이브 검사 예약은 별도 확인을 받습니다.",
        ),
        "system_file_repair": (
            "SFC /scannow로 Windows 보호 시스템 파일을 검사하고 가능한 손상을 복구합니다.",
            "작업 중 전원을 끄지 마세요. 현재 권한으로 실행하며 Windows가 거부하면 사유가 표시됩니다.",
        ),
        "rerun_cleanup_scan": (
            f"{scope}임시·캐시 정리 후보와 예상 용량을 검색합니다. 이 검색은 파일을 삭제하지 않습니다.",
            "후보 목록에서 삭제할 항목을 검토하고 승인하세요.",
        ),
        "open_windows_disk_cleanup": (
            f"{scope}Microsoft 디스크 정리 화면을 엽니다. Sunrise Cleaner는 이 작업에서 파일을 삭제하지 않습니다.",
            "Windows 화면에서 항목과 용량을 확인해 직접 선택하세요. 이전 Windows 설치 파일은 되돌리기를 막을 수 있습니다.",
        ),
        "optimize_drives": (
            f"{scope}Windows 드라이브 최적화(/O)를 현재 계정 권한으로 실행합니다.",
            "최적화가 오래 걸릴 수 있습니다. Windows가 거부하면 권한 제한 결과를 표시합니다.",
        ),
        "no_action": (
            "현재 진단에서 앱이 수행할 추가 조치는 없습니다.",
            "정기적으로 다시 점검해 상태 변화를 확인하세요.",
        ),
    }
    return copy_by_key.get(item.key, (item.description, item.safety_note))


def build_recommendation_diagnosis_text(diagnostics, space_recovery=None, directory_analysis=None) -> str:
    """Create a concise, user-facing result summary for the recommendation dialog."""
    if diagnostics is None:
        return "최근 드라이브 진단 결과가 없습니다. 먼저 읽기 전용 진단을 실행하세요."

    assessment = getattr(diagnostics, "assessment", None)
    title = str(getattr(assessment, "title", "진단 완료") or "진단 완료")
    confidence = str(getattr(assessment, "confidence", "") or "").strip()
    coverage = getattr(diagnostics, "coverage", None)
    coverage_percent = int(
        getattr(coverage, "coverage_percent", 0)
        or getattr(assessment, "coverage_percent", 0)
        or 0
    )
    line = f"진단 상태: {title}"
    if confidence:
        line += f" · 신뢰도 {confidence}"
    if coverage_percent:
        line += f" · 확인 범위 {coverage_percent}%"
    lines = [line]

    report_map = {
        str(getattr(report, "drive", "")).strip().upper().rstrip("\\"): report
        for report in getattr(space_recovery, "reports", ()) or ()
    }
    volumes = tuple(getattr(diagnostics, "volumes", ()) or ())
    if volumes:
        drive_parts: list[str] = []
        for volume in volumes[:6]:
            drive = str(getattr(volume, "drive", "")).strip().upper().rstrip("\\")
            total = max(0, int(getattr(volume, "total_bytes", 0) or 0))
            free = max(0, int(getattr(volume, "free_bytes", 0) or 0))
            fs_name = str(getattr(volume, "file_system", "") or "파일시스템 미확인")
            if total:
                percent = free / total * 100.0
                volume_text = f"{drive} {fs_name} · 총 {format_size(total)} · 여유 {format_size(free)} ({percent:.1f}%)"
            else:
                volume_text = f"{drive} {fs_name} · 용량 확인 불가"
            status = str(getattr(volume, "space_status", "") or "")
            status_label = {"critical": "매우 부족", "warning": "부족", "observe": "확인 권장", "healthy": "여유 있음"}.get(status)
            if status_label:
                volume_text += f" · {status_label}"
            report = report_map.get(drive)
            if report is not None:
                categories = tuple(getattr(report, "categories", ()) or ())
                candidate_count = sum(max(0, int(getattr(item, "candidate_count", 0) or 0)) for item in categories)
                volume_text += f" · 정리 후보 {format_size(max(0, int(getattr(report, 'reclaimable_bytes', 0) or 0)))} 추정 / {candidate_count}개"
            drive_parts.append(volume_text)
        lines.append("드라이브 용량: " + "\n".join(drive_parts))

    reasons = tuple(str(value).strip() for value in (getattr(assessment, "reasons", ()) or ()) if str(value).strip())
    if reasons:
        lines.append("진단 근거: " + " · ".join(reasons[:2]))

    if not report_map:
        lines.append("정리 후보 용량: 아직 계산하지 않았습니다. 후보 검색은 용량을 확인하며, 검색만으로 삭제하지 않습니다.")

    analyses = directory_analysis if isinstance(directory_analysis, dict) else {}
    type_parts: list[str] = []
    for drive in (str(value).strip().upper().rstrip("\\") for value in (getattr(diagnostics, "drives", ()) or ())):
        summary = analyses.get(drive)
        if summary is None:
            continue
        raw_types = getattr(summary, "bytes_by_type", ()) or ()
        type_values = raw_types if isinstance(raw_types, dict) else dict(raw_types)
        ranked = sorted(
            ((str(name), max(0, int(size))) for name, size in type_values.items() if int(size) > 0),
            key=lambda item: (-item[1], item[0].casefold()),
        )[:3]
        if ranked:
            type_parts.append(f"{drive}: " + " / ".join(f"{name} {format_size(size)}" for name, size in ranked))
    if type_parts:
        lines.append("파일 유형별 사용량(읽기 전용): " + " · ".join(type_parts))
    return "\n".join(lines)


def begin_cleanup_search(app, dialog=None) -> bool:
    """Switch the selected cleanup-search action into the main workflow now."""
    from system_optimizer.ui.state import operation_running
    if closing(app):
        return False
    if operation_running(app):
        mb.showwarning("작업 실행 중", "현재 작업이 끝난 뒤 정리 후보 검색을 다시 시작하세요.", parent=dialog or app)
        return False
    try:
        app.show_dashboard_tab("drives")
        app.profile_var.set("정리 전용")
        app.update_idletasks()
        app.after(120, app.start_workflow)
    except Exception as exc:
        logger = getattr(app, "logger", None)
        if logger is not None:
            try:
                logger.log(f"드라이브 보완 후 정리 후보 검색을 시작하지 못했습니다: {exc}", "ERROR")
            except Exception:
                pass
        mb.showerror("정리 후보 검색", f"검색을 시작하지 못했습니다.\n{exc}", parent=dialog or app)
        return False
    if dialog is not None:
        dialog.destroy()
    return True


from system_optimizer.ui.state import operation_running, actual_operation_running
from system_optimizer.ui.task_lifecycle import closing, registry, start_worker, post_ui


class DriveRecommendationDialog(tk.Toplevel):
    def __init__(self, app) -> None:
        super().__init__(app)
        apply_build_test_window_visibility(self, app)
        self.app = app
        self.title(f"{APP_NAME} - 드라이브 진단 상세 및 보완")
        self._apply_geometry()
        self.configure(bg=COLORS["bg"])
        try_apply_window_icon(self)
        self.transient(app)
        bind_escape_to_close(self, self._on_close)
        self.recommendations: list[DriveRecommendation] = list(getattr(app, "drive_recommendations", []) or [])
        self.vars: list[tuple[DriveRecommendation, tk.BooleanVar]] = []
        self.worker: threading.Thread | None = None
        self._task = None
        self._close_requested = False
        self.cancel_token = threading.Event()
        self.results: list[DriveMaintenanceResult] = []
        self._deferred_cleanup = False
        self._result_metrics_frame: tk.Frame | None = None
        register_style_owner(app, "drive-recommendation-dialog", lambda: _apply_dialog_styles(app))
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(1, self._activate_modal)

    def _apply_geometry(self) -> None:
        try:
            if hasattr(self.app, "_screen_work_area"):
                x0, y0, work_w, work_h = self.app._screen_work_area()
            else:
                x0, y0, work_w, work_h = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()
            max_w = max(640, int(work_w) - 40)
            max_h = max(420, int(work_h) - 40)
            width = min(max(RECOMMENDATION_DIALOG_TARGET_WIDTH, int(work_w * 0.82)), max_w)
            height = min(max(RECOMMENDATION_DIALOG_TARGET_HEIGHT, int(work_h * 0.84)), max_h)
            x = int(x0) + max(0, (int(work_w) - width) // 2)
            y = int(y0) + max(0, (int(work_h) - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
            self.minsize(min(RECOMMENDATION_DIALOG_MIN_WIDTH, width), min(RECOMMENDATION_DIALOG_MIN_HEIGHT, height))
        except Exception:
            self.geometry("820x540")
            self.minsize(760, 500)

    def _activate_modal(self) -> None:
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _build_ui(self) -> None:
        root = tk.Frame(self, bg=COLORS["bg"], padx=14, pady=12)
        root.pack(fill="both", expand=True)

        header = tk.Frame(root, bg="#F4F9FE", highlightthickness=1, highlightbackground=COLORS["border"])
        header.pack(fill="x", pady=(0, 8))
        tk.Frame(header, bg=COLORS["primary"], width=4).pack(side="left", fill="y", padx=(0, 10))
        header_text = tk.Frame(header, bg="#F4F9FE")
        header_text.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=7)
        tk.Label(header_text, text="드라이브 진단 결과", bg="#F4F9FE", fg=COLORS["header"], font=("Malgun Gothic", 14, "bold"), anchor="w").pack(fill="x")
        self.instruction_label = tk.Label(
            header_text,
            text="체크한 항목만 실행합니다. 파일 정리는 후보 검색 후 삭제 항목을 다시 승인받습니다. Windows 작업은 현재 계정 권한으로 시도하며 UAC를 띄우지 않습니다.",
            bg="#F4F9FE",
            fg=COLORS["muted"],
            font=("Malgun Gothic", 10),
            anchor="w",
            justify="left",
            wraplength=900,
        )
        self.instruction_label.pack(fill="x", pady=(2, 0))
        header_text.bind("<Configure>", lambda event: self.instruction_label.configure(wraplength=max(240, int(event.width) - 4)), add="+")

        diagnostics = getattr(self.app, "last_storage_diagnostics", None)
        assessment = getattr(diagnostics, "assessment", None)
        grade = getattr(assessment, "title", "미확인")
        confidence = str(getattr(assessment, "confidence", "") or "").strip()
        coverage_percent = int(getattr(assessment, "coverage_percent", 0) or 0)
        if not coverage_percent:
            coverage = getattr(diagnostics, "coverage", None)
            coverage_percent = int(getattr(coverage, "coverage_percent", 0) or 0)
            confidence = confidence or str(getattr(coverage, "level", "") or "").strip()
        coverage_text = f" · 확인 범위 {coverage_percent}%" if coverage_percent else ""
        confidence_text = f" · 신뢰도 {confidence}" if confidence and confidence not in {"미확인", "확인 불가"} else ""
        self.grade_label = tk.Label(
            root,
            text=f"최근 진단 결과  {grade}{coverage_text}{confidence_text}",
            bg="#EAF3FC",
            fg=COLORS["header"],
            font=("Malgun Gothic", 10, "bold"),
            anchor="w",
            padx=10,
            pady=7,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        self.grade_label.pack(fill="x", pady=(0, 8))

        diagnosis_shell = tk.Frame(root, bg="white", highlightthickness=1, highlightbackground=COLORS["border"])
        diagnosis_shell.pack(fill="x", pady=(0, 8))
        tk.Label(
            diagnosis_shell,
            text="무엇을 확인했나요?",
            bg="#F7FAFD",
            fg=COLORS["header"],
            font=("Malgun Gothic", 10, "bold"),
            anchor="w",
            padx=9,
            pady=4,
        ).pack(fill="x")
        self.diagnosis_summary_label = tk.Label(
            diagnosis_shell,
            text=build_recommendation_diagnosis_text(
                diagnostics,
                getattr(self.app, "last_space_recovery", None),
                getattr(self.app, "last_directory_analysis", None),
            ),
            bg="white",
            fg=COLORS["text"],
            font=("Malgun Gothic", 9),
            anchor="nw",
            justify="left",
            padx=9,
            pady=6,
            wraplength=1050,
        )
        self.diagnosis_summary_label.pack(fill="x")
        diagnosis_shell.bind(
            "<Configure>",
            lambda event: self.diagnosis_summary_label.configure(wraplength=max(320, int(event.width) - 24)),
            add="+",
        )

        list_heading = tk.Frame(root, bg=COLORS["bg"])
        list_heading.pack(fill="x", pady=(0, 4))
        tk.Label(list_heading, text="다음 단계", bg=COLORS["bg"], fg=COLORS["header"], font=("Malgun Gothic", 11, "bold"), anchor="w").pack(side="left")
        executable_count = sum(1 for item in self.recommendations if item.executable)
        guide_count = max(0, len(self.recommendations) - executable_count)
        self.selection_count_var = tk.StringVar(value=f"실행 가능 {executable_count}건 · 안내 {guide_count}건")
        tk.Label(list_heading, textvariable=self.selection_count_var, bg=COLORS["bg"], fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="e").pack(side="right")
        tk.Label(root, text="체크한 작업만 시작합니다. 파일 정리는 후보와 예상 용량을 먼저 보여주며, 실제 삭제는 목록에서 다시 선택·승인해야 합니다. Windows 작업은 현재 권한으로만 시도합니다.", bg=COLORS["bg"], fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w", wraplength=1120, justify="left").pack(fill="x", pady=(0, 5))

        list_shell = tk.Frame(root, bg="white", highlightthickness=1, highlightbackground=COLORS["border"])
        list_shell.pack(fill="x")
        self.recommendation_canvas = tk.Canvas(list_shell, bg=COLORS["bg"], bd=0, highlightthickness=0, height=210)
        self.recommendation_scroll = ttk.Scrollbar(list_shell, orient="vertical", command=self.recommendation_canvas.yview)
        self.recommendation_canvas.configure(yscrollcommand=self.recommendation_scroll.set)
        self.recommendation_canvas.pack(side="left", fill="both", expand=True)
        self.recommendation_scroll.pack(side="right", fill="y")
        rows_host = tk.Frame(self.recommendation_canvas, bg=COLORS["bg"])
        self._recommendation_rows_window = self.recommendation_canvas.create_window((0, 0), window=rows_host, anchor="nw")
        rows_host.bind("<Configure>", lambda _event: self.recommendation_canvas.configure(scrollregion=self.recommendation_canvas.bbox("all")), add="+")
        self.recommendation_canvas.bind("<Configure>", lambda event: self.recommendation_canvas.itemconfigure(self._recommendation_rows_window, width=max(1, int(event.width))), add="+")
        self._build_recommendation_rows(rows_host)

        self.status_var = tk.StringVar(value="대기 · 실행할 작업을 체크하세요" if executable_count else "안내 · 앱에서 실행할 작업은 없습니다")
        self.selection_summary_label = tk.Label(root, textvariable=self.status_var, bg=COLORS["bg"], fg=COLORS["header"], font=("Malgun Gothic", 10, "bold"), anchor="w")
        self.selection_summary_label.pack(fill="x", pady=(8, 3))
        self.progress = ttk.Progressbar(root, mode="determinate", maximum=100.0, style="DriveRecommendation.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(0, 7))
        ttk.Style(self).configure("DriveRecommendation.Horizontal.TProgressbar", thickness=12, troughcolor="#E5EDF5", background=COLORS["primary"])

        metrics = tk.Frame(root, bg=COLORS["surface"], highlightthickness=1, highlightbackground=COLORS["border"])
        self._result_metrics_frame = metrics
        self.result_success_var = tk.StringVar(value="0건")
        self.result_failed_var = tk.StringVar(value="0건")
        self.result_restart_var = tk.StringVar(value="0건")
        for column, (label, variable) in enumerate((
            ("완료", self.result_success_var),
            ("확인 필요", self.result_failed_var),
            ("재부팅 예약", self.result_restart_var),
        )):
            metrics.grid_columnconfigure(column, weight=1, uniform="drive_result_metric")
            cell = tk.Frame(metrics, bg=COLORS["surface"])
            cell.grid(row=0, column=column, sticky="nsew", padx=8, pady=3)
            tk.Label(cell, text=label, bg=COLORS["surface"], fg=COLORS["muted"], font=("Malgun Gothic", 9)).pack()
            tk.Label(cell, textvariable=variable, bg=COLORS["surface"], fg=COLORS["header"], font=("Malgun Gothic", 10, "bold")).pack(pady=(1, 0))

        result_frame = tk.Frame(root, bg="white", highlightthickness=1, highlightbackground=COLORS["border"])
        result_frame.pack(fill="both", expand=True, pady=(7, 0))
        tk.Label(result_frame, text="실행 결과", bg="#F7FAFD", fg=COLORS["header"], font=("Malgun Gothic", 10, "bold"), anchor="w", padx=9, pady=4).pack(fill="x")
        self.result_text = tk.Text(
            result_frame,
            height=4,
            wrap="word",
            relief="flat",
            borderwidth=0,
            bg="white",
            fg=COLORS["text"],
            padx=9,
            pady=7,
            font=("Malgun Gothic", 10),
        )
        self.result_text.pack(fill="both", expand=True)
        self._replace_result_text("실행을 시작하면 진행 상태와 결과가 여기에 표시됩니다.\n")

        actions = tk.Frame(root, bg=COLORS["bg"])
        actions.pack(fill="x", side="bottom", pady=(8, 0), before=result_frame)
        self.btn_run = ttk.Button(actions, text="선택한 작업 실행", command=self._run_selected, style=_DIALOG_STYLES["primary_button"])
        self.btn_run.pack(side="right")
        self.btn_close = ttk.Button(actions, text="닫기", command=self._on_close, style=_DIALOG_STYLES["secondary_button"])
        self.btn_close.pack(side="right", padx=(0, 7))
        self._sync_run_button()

    def _build_recommendation_rows(self, parent: tk.Widget) -> None:
        self.recommendation_action_labels: list[tk.Label] = []
        self.recommendation_user_labels: list[tk.Label] = []
        self.recommendation_reason_labels: list[tk.Label] = []
        self.recommendation_badges: list[tk.Label] = []
        if not self.recommendations:
            tk.Label(parent, text="표시할 후속 조치가 없습니다.", bg=COLORS["bg"], fg=COLORS["muted"], font=("Malgun Gothic", 10), anchor="w", padx=10, pady=12).pack(fill="x")
            return

        for index, item in enumerate(self.recommendations):
            row = tk.Frame(
                parent,
                bg=COLORS["surface"],
                highlightthickness=1,
                highlightbackground=COLORS["border"],
                bd=0,
            )
            row.pack(fill="x", padx=7, pady=(7 if index else 6, 0))

            top = tk.Frame(row, bg=COLORS["surface"])
            top.pack(fill="x", padx=9, pady=(5, 2))
            if item.executable:
                var = tk.BooleanVar(value=False)
                self.vars.append((item, var))
                check = ttk.Checkbutton(top, text=item.title, variable=var, command=self._sync_run_button, style=_DIALOG_STYLES["check"])
                check.pack(side="left", anchor="w", fill="x", expand=True)
            else:
                tk.Label(
                    top,
                    text=item.title,
                    bg=COLORS["surface"],
                    fg=COLORS["header"],
                    font=("Malgun Gothic", 10, "bold"),
                    anchor="w",
                ).pack(side="left", anchor="w", fill="x", expand=True)

            executable = item.executable
            badge_text = "Windows 정리 화면 열기" if item.key == "open_windows_disk_cleanup" else "현재 권한으로 실행" if executable else "안내 · 앱 실행 없음"
            badge = tk.Label(top, text=badge_text, bg="#EAF4FF" if executable else "#F1F4F7", fg=COLORS["header"] if executable else COLORS["muted"], font=("Malgun Gothic", 9, "bold"), padx=7, pady=2)
            badge.pack(side="right", padx=(8, 0))
            self.recommendation_badges.append(badge)

            action_copy, user_copy = _recommendation_copy(item)
            detail = tk.Frame(row, bg=COLORS["surface"])
            detail.pack(fill="x", padx=12, pady=(0, 7))
            reason = tk.Label(detail, text=f"확인된 근거: {item.reason}", bg=COLORS["surface"], fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=850)
            reason.pack(fill="x", pady=(0, 1))
            action = tk.Label(detail, text=f"Sunrise Cleaner: {action_copy}", bg=COLORS["surface"], fg=COLORS["text"], font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=850)
            action.pack(fill="x", pady=(0, 1))
            user = tk.Label(detail, text=f"사용자 확인: {user_copy}", bg=COLORS["surface"], fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=850)
            user.pack(fill="x")
            self.recommendation_action_labels.append(action)
            self.recommendation_user_labels.append(user)
            self.recommendation_reason_labels.append(reason)

            def update_wrap(event, action_label=action, user_label=user, host=detail):
                width = max(240, int(host.winfo_width()) - 8)
                reason.configure(wraplength=width)
                action_label.configure(wraplength=width)
                user_label.configure(wraplength=width)

            detail.bind("<Configure>", update_wrap, add="+")

    def _selected_items(self) -> list[DriveRecommendation]:
        return [item for item, var in self.vars if var.get()]

    def _sync_run_button(self) -> None:
        if getattr(self, "btn_run", None) is None:
            return
        selected_count = len(self._selected_items())
        executable_count = len(self.vars)
        if getattr(self, "selection_count_var", None) is not None:
            self.selection_count_var.set(f"선택 {selected_count}/{executable_count}건")
        enabled = bool(selected_count) and not (self.worker and self.worker.is_alive())
        selected = self._selected_items()
        if selected and all(item.key == "rerun_cleanup_scan" for item in selected):
            self.btn_run.configure(text="정리 후보 검색 시작")
            self.status_var.set("선택됨 · 검색만 실행하며 파일은 삭제하지 않습니다")
        else:
            self.btn_run.configure(text="선택한 작업 실행")
            self.status_var.set(
                "선택됨 · 선택한 작업만 실행합니다" if selected_count
                else "대기 · 실행할 작업을 체크하세요" if executable_count
                else "안내 · 앱에서 실행할 작업은 없습니다"
            )
        self.btn_run.configure(state="normal" if enabled else "disabled")

    def _replace_result_text(self, text: str) -> None:
        self.result_text.configure(state="normal")
        self.result_text.delete("1.0", "end")
        self.result_text.insert("end", text)
        self.result_text.configure(state="disabled")

    def _append_result(self, text: str) -> None:
        if not self.winfo_exists():
            return
        self.result_text.configure(state="normal")
        self.result_text.insert("end", text + "\n")
        self.result_text.see("end")
        self.result_text.configure(state="disabled")

    def _run_selected(self) -> None:
        if closing(self.app):
            return
        if operation_running(self.app):
            mb.showinfo("작업 실행 중", "현재 작업이 끝난 뒤 다시 실행하세요.", parent=self)
            return
        selected = self._selected_items()
        if not selected:
            mb.showwarning("권장 보완", "실행할 권장 항목을 하나 이상 선택하세요.", parent=self)
            return

        if all(item.key == "rerun_cleanup_scan" for item in selected):
            begin_cleanup_search(self.app, self)
            return

        allow_restart_schedule = False
        repair_items = [item for item in selected if item.key == "repair_file_system"]
        if repair_items:
            selected_drives = {
                str(drive).strip().upper().rstrip("\\")
                for item in repair_items
                for drive in item.drives
            }
            diagnostics = getattr(self.app, "last_storage_diagnostics", None)
            system_drives = {
                str(getattr(volume, "drive", "")).strip().upper().rstrip("\\")
                for volume in getattr(diagnostics, "volumes", ())
                if bool(getattr(volume, "system_volume", False))
            }
            if selected_drives.intersection(system_drives):
                choice = mb.askyesnocancel(
                    "재시작 검사 예약 확인",
                    "선택한 시스템 드라이브에서 CHKDSK /F 복구를 시도합니다.\n\n"
                    "Windows가 다음 재시작 검사 여부를 물으면 예약하도록 허용할까요?\n"
                    "예: 해당 예약 질문에만 승인 · 아니요: 예약하지 않음 · 취소: 작업 취소\n"
                    "볼륨 강제 분리는 항상 거부하며 UAC는 요청하지 않습니다.",
                    parent=self,
                )
                if choice is None:
                    return
                allow_restart_schedule = bool(choice)

        if operation_running(self.app):
            return
        self.btn_run.configure(state="disabled")
        self.btn_close.configure(state="disabled")
        self.status_var.set("실행 중 · 선택한 보완 작업을 순서대로 진행합니다")
        self.progress["value"] = 0
        self.result_success_var.set("0건")
        self.result_failed_var.set("0건")
        self.result_restart_var.set("0건")
        self.cancel_token = threading.Event()
        token = self.cancel_token
        self.results = []
        self._deferred_cleanup = any(item.key == "rerun_cleanup_scan" for item in selected)
        self._replace_result_text("선택한 보완 작업을 시작합니다.\n")

        def logger(level: str, text: str) -> None:
            self.app.logger.log(text, level)
            post_ui(self.app, self._append_result, text)

        def progress(done: int, total: int, label: str) -> None:
            pct = min(max((float(done) / float(max(1, total))) * 100.0, 0.0), 100.0)
            post_ui(self.app, self._apply_progress, pct, label)

        def worker() -> None:
            try:
                results = execute_drive_recommendations(
                    selected, token, logger, progress, allow_restart_schedule=allow_restart_schedule,
                )
            except Exception as exc:
                post_ui(self.app, self._worker_failed, str(exc), terminal=True)
            else:
                post_ui(self.app, self._finalize, results, terminal=True)

        self.worker = threading.Thread(target=worker, daemon=False)
        try:
            self._task = start_worker(self.app, self.worker, "드라이브 권장 보완", cancel=token, pending_ui=True)
        except Exception as exc:
            self._worker_failed(str(exc))

    def _worker_failed(self, message):
        registry(self.app).finish(self._task)
        self._task = None
        self.worker = None
        if not self.winfo_exists():
            return
        self.btn_close.configure(state="normal")
        self._sync_run_button()
        self.status_var.set("실행 실패 · " + message)
        if self._close_requested:
            self.destroy()

    def _apply_progress(self, pct: float, label: str) -> None:
        if not self.winfo_exists():
            return
        self.progress["value"] = pct
        self.status_var.set(f"실행 중 · {label}")

    def _finalize(self, results: list[DriveMaintenanceResult]) -> None:
        registry(self.app).finish(self._task)
        self._task = None
        self.worker = None
        if not self.winfo_exists():
            return
        self.results = list(results)
        if not self.cancel_token.is_set():
            self.progress["value"] = 100.0
        success = sum(1 for item in results if item.status in _SUCCESS_STATES)
        failed = sum(1 for item in results if item.status not in _SUCCESS_STATES)
        scheduled = sum(1 for item in results if item.status == "scheduled")
        self.result_success_var.set(f"{success}건")
        self.result_failed_var.set(f"{failed}건")
        self.result_restart_var.set(f"{scheduled}건")
        if self._result_metrics_frame is not None and not self._result_metrics_frame.winfo_manager():
            self._result_metrics_frame.pack(fill="x", pady=(0, 7), before=self.result_text.master)

        lines = [
            f"실행 결과: 정상/예약 {success}건 · 실패/중단 {failed}건" + (f" · 재부팅 예약 {scheduled}건" if scheduled else ""),
            "",
        ]
        for item in results:
            marker = "완료" if item.status in _SUCCESS_STATES else "확인 필요"
            lines.append(f"[{marker}] {item.title} · {item.summary}")
        self._replace_result_text("\n".join(lines) + "\n")
        self.btn_close.configure(state="normal")
        self._sync_run_button()
        self.status_var.set("중지됨 · 현재까지 결과를 확인하세요" if self.cancel_token.is_set() else "완료 · 실행 결과를 확인하세요" if not failed else "완료 · 일부 항목은 확인이 필요합니다")

        if self._close_requested:
            self.destroy()
            return
        if not closing(self.app) and not self.cancel_token.is_set() and self._deferred_cleanup and any(item.key == "rerun_cleanup_scan" and item.status == "deferred" for item in results):
            self.status_var.set("선택한 보완 작업 완료 · 정리 후보 검색을 이어서 시작합니다")
            self.btn_close.configure(text="검색 화면으로 전환 중", state="disabled")
            self.after(350, self._start_deferred_cleanup)

    def _start_deferred_cleanup(self) -> None:
        if closing(self.app) or self._close_requested:
            return
        if actual_operation_running(self.app):
            self.after(50, self._start_deferred_cleanup)
            return
        begin_cleanup_search(self.app, self)

    def _on_close(self) -> None:
        if self._task is not None or (self.worker and self.worker.is_alive()):
            self._close_requested = True
            self.cancel_token.set()
            self.status_var.set("중지 요청 · 안전한 종료를 기다립니다")
            return
        self.destroy()


def update_drive_recommendation_button(app) -> None:
    button = getattr(app, "btn_drive_recommendations", None)
    if button is not None:
        button.configure(text="드라이브 작업 센터", state="normal")


def show_drive_recommendations(app) -> None:
    # Compatibility entrypoint retained for existing navigation/contracts.
    # v3.7.6 routes the old diagnostic-recommendation button to the practical
    # non-admin Drive Action Center instead of exposing unavailable repairs.
    from system_optimizer.ui.drive_action_center import show_drive_action_center

    show_drive_action_center(app)
