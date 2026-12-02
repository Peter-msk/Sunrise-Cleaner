from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from datetime import datetime

from system_optimizer.config import COLORS
from system_optimizer.core.schedule import (
    DAY_CODES,
    ScheduleConfig,
    load_schedule,
    register_windows_schedule,
    save_schedule,
    schedule_summary,
    unregister_windows_schedule,
)
from system_optimizer.core.settings_store import export_settings, save_settings, settings_for_app
from system_optimizer.ui.accessibility import apply_font_scale
from system_optimizer.ui.state import operation_running, ensure_operation_idle
from system_optimizer.ui.task_lifecycle import closing, registry, start_worker, post_ui
from system_optimizer.ui.localization import LANGUAGE_NAMES, display_language, normalize_language
from system_optimizer.ui.popup_chrome import apply_build_test_window_visibility, bind_escape_to_close
from system_optimizer.ui.style_scope import StyleScope, register_style_owner
from system_optimizer.utils.paths import get_desktop_path
from system_optimizer.utils.platform import is_windows


_SETTINGS_SCOPE = StyleScope("SettingsDialog")
_SETTINGS_STYLES = {
    "header": _SETTINGS_SCOPE.name("Header", "TLabel"),
    "field": _SETTINGS_SCOPE.name("Field", "TLabel"),
    "section": _SETTINGS_SCOPE.name("Section", "TLabel"),
    "check": _SETTINGS_SCOPE.name("Check", "TCheckbutton"),
    "button": _SETTINGS_SCOPE.name("Button", "TButton"),
}


def _apply_settings_styles(window) -> None:
    style = ttk.Style(window)
    style.configure(_SETTINGS_STYLES["header"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 12, "bold"))
    style.configure(_SETTINGS_STYLES["field"], background=COLORS["bg"], foreground=COLORS["muted"], font=("Malgun Gothic", 9, "bold"))
    style.configure(_SETTINGS_STYLES["section"], background=COLORS["bg"], foreground=COLORS["header"], font=("Malgun Gothic", 10, "bold"))
    style.configure(_SETTINGS_STYLES["check"], background=COLORS["bg"], foreground=COLORS["text"], font=("Malgun Gothic", 10))
    style.map(_SETTINGS_STYLES["check"], background=[("active", COLORS["bg"]), ("disabled", COLORS["bg"])])
    style.configure(_SETTINGS_STYLES["button"], font=("Malgun Gothic", 10), padding=(8, 6))


class SettingsDialog(tk.Toplevel):
    def __init__(self, app) -> None:
        super().__init__(app)
        apply_build_test_window_visibility(self, app)
        self.app = app
        self._task = None
        self._close_requested = False
        self.protocol("WM_DELETE_WINDOW", self._request_close)
        self.title("Sunrise Cleaner - 운영 설정")
        self._apply_geometry()
        self.transient(app)
        bind_escape_to_close(self, self._request_close)
        register_style_owner(app, "settings-dialog", lambda: _apply_settings_styles(app))
        config = load_schedule()
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="운영 편의·접근성 설정", style=_SETTINGS_STYLES["header"]).pack(anchor="w")
        ttk.Label(outer, text="예약 실행은 사용자 검토 화면만 열며, 자동 삭제·복구·서비스 제어를 수행하지 않습니다.", wraplength=570).pack(anchor="w", pady=(3, 12))

        form = ttk.Frame(outer)
        form.pack(fill="x")
        ttk.Label(form, text="언어", style=_SETTINGS_STYLES["field"]).grid(row=0, column=0, sticky="w", pady=5)
        self.language_var = tk.StringVar(value=display_language(app.language_var.get()))
        ttk.Combobox(form, textvariable=self.language_var, values=LANGUAGE_NAMES, state="readonly", width=18).grid(row=0, column=1, sticky="w", padx=(12, 0), pady=5)
        self.notify_var = tk.BooleanVar(value=bool(app.notifications_var.get()))
        ttk.Checkbutton(form, text="작업 완료·예약 알림 사용", variable=self.notify_var, style=_SETTINGS_STYLES["check"]).grid(row=1, column=0, columnspan=2, sticky="w", pady=5)

        ttk.Separator(outer).pack(fill="x", pady=12)
        ttk.Label(outer, text="예약 검토", style=_SETTINGS_STYLES["section"]).pack(anchor="w")
        schedule = ttk.Frame(outer)
        schedule.pack(fill="x", pady=(5, 0))
        self.schedule_enabled_var = tk.BooleanVar(value=config.enabled)
        ttk.Checkbutton(schedule, text="예약 검토 사용", variable=self.schedule_enabled_var, style=_SETTINGS_STYLES["check"]).grid(row=0, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Label(schedule, text="주기").grid(row=1, column=0, sticky="w", pady=4)
        self.frequency_var = tk.StringVar(value="매일" if config.frequency == "daily" else "매주")
        ttk.Combobox(schedule, textvariable=self.frequency_var, values=("매일", "매주"), state="readonly", width=12).grid(row=1, column=1, sticky="w", padx=(12, 0), pady=4)
        ttk.Label(schedule, text="시각 (HH:MM)").grid(row=2, column=0, sticky="w", pady=4)
        self.time_var = tk.StringVar(value=config.time)
        ttk.Entry(schedule, textvariable=self.time_var, width=14).grid(row=2, column=1, sticky="w", padx=(12, 0), pady=4)
        ttk.Label(schedule, text="요일").grid(row=3, column=0, sticky="w", pady=4)
        self.day_var = tk.StringVar(value=config.days[0] if config.days else "MON")
        ttk.Combobox(schedule, textvariable=self.day_var, values=DAY_CODES, state="readonly", width=12).grid(row=3, column=1, sticky="w", padx=(12, 0), pady=4)
        self.schedule_status_var = tk.StringVar(value=schedule_summary(config))
        ttk.Label(outer, textvariable=self.schedule_status_var, foreground="#56657A", wraplength=570).pack(anchor="w", pady=(8, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill="x", side="bottom", pady=(14, 0))
        self.export_button = ttk.Button(actions, text="설정 내보내기", command=self.export, style=_SETTINGS_STYLES["button"])
        self.export_button.pack(side="left")
        self.register_button = ttk.Button(actions, text="Windows 예약 등록", command=self.register, style=_SETTINGS_STYLES["button"])
        self.register_button.pack(side="left", padx=(7, 0))
        self.unregister_button = ttk.Button(actions, text="예약 해제", command=self.unregister, style=_SETTINGS_STYLES["button"])
        self.unregister_button.pack(side="left", padx=(7, 0))
        self.save_button = ttk.Button(actions, text="저장", command=self.save, style=_SETTINGS_STYLES["button"])
        self.save_button.pack(side="right")
        self.close_button = ttk.Button(actions, text="닫기", command=self._request_close, style=_SETTINGS_STYLES["button"])
        self.close_button.pack(side="right", padx=(0, 7))

    def _apply_geometry(self) -> None:
        try:
            if hasattr(self.app, "_screen_work_area"):
                x0, y0, work_w, work_h = self.app._screen_work_area()
            else:
                x0, y0, work_w, work_h = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()
            max_w = max(520, int(work_w) - 40)
            max_h = max(440, int(work_h) - 40)
            width = min(620, max_w)
            height = min(520, max_h)
            x = int(x0) + max(0, (int(work_w) - width) // 2)
            y = int(y0) + max(0, (int(work_h) - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
            self.minsize(min(560, width), min(460, height))
        except Exception:
            self.geometry("620x520")
            self.minsize(560, 460)

    def _config(self) -> ScheduleConfig:
        return ScheduleConfig(
            enabled=bool(self.schedule_enabled_var.get()),
            frequency="daily" if self.frequency_var.get() == "매일" else "weekly",
            time=self.time_var.get().strip(),
            days=(self.day_var.get().strip().upper(),),
            notify_on_completion=bool(self.notify_var.get()),
            review_only=True,
        )

    def save(self) -> None:
        if not ensure_operation_idle(self.app, self):
            return
        self.app.language_var.set(normalize_language(self.language_var.get()))
        self.app.notifications_var.set(bool(self.notify_var.get()))
        save_schedule(self._config())
        save_settings(settings_for_app(self.app))
        apply_font_scale(self.app)
        self.schedule_status_var.set(schedule_summary(self._config()))
        messagebox.showinfo("설정 저장", "운영 설정을 저장했습니다.", parent=self)

    def register(self) -> None:
        if not ensure_operation_idle(self.app, self):
            return
        config = self._config()
        if not config.enabled:
            messagebox.showwarning("예약 설정", "먼저 예약 검토 사용을 선택하세요.", parent=self)
            return
        if not messagebox.askyesno("예약 등록 확인", "Windows 작업 스케줄러에 검토 알림을 등록하시겠습니까?\n자동 삭제는 등록되지 않습니다.", parent=self):
            return
        self._start_schedule_task("예약 등록", lambda: register_windows_schedule(config), config)

    def unregister(self) -> None:
        if not ensure_operation_idle(self.app, self):
            return
        if not messagebox.askyesno("예약 해제 확인", "등록된 Sunrise Cleaner 예약 검토를 해제하시겠습니까?", parent=self):
            return
        self._start_schedule_task("예약 해제", unregister_windows_schedule)

    def _request_close(self):
        if self._task is not None:
            self._close_requested = True
            self.schedule_status_var.set("현재 예약 작업 완료 후 닫습니다.")
        else:
            self.destroy()

    def _start_schedule_task(self, label, operation, config=None):
        if not ensure_operation_idle(self.app, self):
            return
        for button in (self.register_button, self.unregister_button, self.save_button, self.export_button):
            button.configure(state="disabled")
        self.schedule_status_var.set(label + " 중 · Windows 응답 대기")

        def worker():
            try:
                result = operation()
                if result.ok and config is not None:
                    save_schedule(config)
            except Exception as exc:
                post_ui(self.app, self._schedule_finished, label, False, str(exc), terminal=True)
            else:
                post_ui(self.app, self._schedule_finished, label, result.ok, result.message, terminal=True)

        try:
            self._task = start_worker(self.app, threading.Thread(target=worker, daemon=False), label, pending_ui=True)
        except Exception as exc:
            self._schedule_finished(label, False, str(exc))

    def _schedule_finished(self, label, ok, message):
        task = self._task
        try:
            if not self.winfo_exists():
                return
            self.schedule_status_var.set(message)
            if self._close_requested:
                self.destroy()
                return
            if closing(self.app):
                return
            for button in (self.register_button, self.unregister_button, self.save_button, self.export_button):
                button.configure(state="normal")
            (messagebox.showinfo if ok else messagebox.showwarning)(label, message, parent=self)
        finally:
            registry(self.app).finish(task)
            self._task = None

    def export(self) -> None:
        if not ensure_operation_idle(self.app, self):
            return
        initial = os.path.join(get_desktop_path(), f"Sunrise_Cleaner_Settings_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
        path = filedialog.asksaveasfilename(
            parent=self,
            title="설정 내보내기",
            initialfile=os.path.basename(initial),
            initialdir=os.path.dirname(initial),
            defaultextension=".json",
            filetypes=(("JSON", "*.json"), ("모든 파일", "*.*")),
        )
        if not path or operation_running(self.app):
            return
        try:
            self.app.language_var.set(normalize_language(self.language_var.get()))
            self.app.notifications_var.set(bool(self.notify_var.get()))
            values = settings_for_app(self.app)
            config = self._config()
            values["schedule"] = {
                "enabled": config.enabled,
                "frequency": config.frequency,
                "time": config.time,
                "days": list(config.days),
                "notify_on_completion": config.notify_on_completion,
                "review_only": True,
            }
            created = export_settings(path, values)
            messagebox.showinfo("설정 내보내기", f"개인정보·자격 증명을 제외한 설정을 저장했습니다.\n{created}", parent=self)
        except Exception as exc:
            messagebox.showerror("설정 내보내기 실패", str(exc), parent=self)


def show_settings(app) -> None:
    dialog = SettingsDialog(app)
    dialog.grab_set()
    dialog.focus_force()
