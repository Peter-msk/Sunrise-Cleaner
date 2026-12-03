from __future__ import annotations

import threading
import tkinter as tk
import tkinter.messagebox as mb
from tkinter import ttk

from system_optimizer.config import APP_NAME, NOTICE_CHECK_INTERVAL_SECONDS, SELF_UPDATE_HELPER_EXE_NAME
from system_optimizer.core.notice_monitor import check_notice_and_update, fetch_notice_for_display
from system_optimizer.core.update import UpdateInfo, check_for_updates as run_update_check, security_policy_text
from system_optimizer.ui.dialogs import show_text_window
from system_optimizer.ui.task_lifecycle import closing, registry, start_background, start_worker, request_shutdown
from system_optimizer.ui.state import actual_operation_running, ensure_operation_idle
from system_optimizer.utils.notifications import show_windows_notification
from system_optimizer.core.self_update import (
    SelfUpdateDownloadResult,
    download_update_executable,
    get_update_log_path,
    launch_self_update_helper,
    record_update_decision,
)


def _set_update_status(app, text: str) -> None:
    app.update_status_var.set(text)
    try:
        app.runtime_update_status_var.set(text)
    except Exception:
        pass


def _control_update_policy(app) -> str:
    decision = getattr(app, "_control_decision", None)
    return str(getattr(decision, "update", "allow") or "allow").strip().lower()


def show_security_policy(app) -> None:
    show_text_window(app, "Sunrise Group 보안 정책", security_policy_text())


def show_notice(app) -> None:
    if not ensure_operation_idle(app):
        return
    _set_update_status(app, "공지사항 확인 중...")
    app.logger.log("사용자 요청으로 공지사항을 확인합니다. 업데이트 확인과 분리된 조회입니다.", "INFO")
    try:
        app._notice_display_task = start_worker(app, threading.Thread(target=lambda: _notice_display_worker(app), daemon=False), "공지 조회", pending_ui=True)
    except Exception as exc:
        app.ui_queue.put(("notice_display_error", str(exc)))


def _notice_display_worker(app) -> None:
    try:
        notice_text, notice_source, notice_error = fetch_notice_for_display()
        app.ui_queue.put(("notice_display_result", {
            "notice_text": notice_text,
            "notice_source": notice_source,
            "notice_error": notice_error,
        }))
    except Exception as exc:
        app.ui_queue.put(("notice_display_error", str(exc)))


def check_for_updates(app, *, automatic: bool = False, startup_gate: bool = False) -> None:
    if closing(app):
        return
    if not automatic and not startup_gate and not ensure_operation_idle(app):
        return
    if _control_update_policy(app) == "block":
        if startup_gate:
            app.ui_queue.put(("startup_update_gate_result", {"update_available": False, "error": ""}))
        elif not automatic:
            mb.showinfo("업데이트 확인", "Sunrise Control 정책에 따라 현재 업데이트 확인이 비활성화되어 있습니다.", parent=app)
        return
    if getattr(app, "_update_check_inflight", False) or vars(app).get("_mandatory_gate_pending", False):
        return
    app._update_check_inflight = True
    app._update_check_context = {"automatic": bool(automatic), "startup_gate": bool(startup_gate)}
    _set_update_status(app, "업데이트 정보 확인 중...")
    if automatic:
        app.logger.log("자동 업데이트 확인을 시작합니다. 새 버전 발견 시 필수 업데이트 창을 표시합니다.", "INFO")
    else:
        app.logger.log("사용자 요청으로 업데이트 정보를 확인합니다.", "INFO")
    try:
        if automatic or startup_gate:
            start_background(app, lambda: _update_check_worker(app), "자동 업데이트 확인")
        else:
            app._manual_update_task = start_worker(app, threading.Thread(target=lambda: _update_check_worker(app), daemon=False), "업데이트 확인", pending_ui=True)
    except Exception as exc:
        app.ui_queue.put(("update_error", str(exc)))


def _update_check_worker(app) -> None:
    try:
        update_info = run_update_check()
        app.ui_queue.put(("update_result", update_info))
    except Exception as exc:
        app.ui_queue.put(("update_error", str(exc)))


def _self_update_download_worker(app, info: UpdateInfo) -> None:
    try:
        result = download_update_executable(info)
        app.ui_queue.put(("self_update_download_result", result))
    except Exception as exc:
        app.ui_queue.put(("self_update_error", str(exc)))


def start_self_update_download(app, info: UpdateInfo) -> None:
    _set_update_status(app, "업데이트 파일 다운로드·검증 중...")
    app.logger.log("사용자 승인으로 새 단일 실행파일 다운로드를 시작합니다.", "INFO")
    start_worker(app, threading.Thread(target=lambda: _self_update_download_worker(app, info), daemon=False), "업데이트 다운로드")


class MandatoryUpdateDialog(tk.Toplevel):
    """One-way update gate: update, or close the dialog and terminate the app."""

    def __init__(self, app, info: UpdateInfo) -> None:
        super().__init__(app)
        self.app = app
        self.info = info
        self.busy = False
        self.title("Sunrise Cleaner 업데이트")
        self.resizable(False, False)
        self._startup_hidden_root = not bool(getattr(app, "_control_gate_complete", False))
        if not self._startup_hidden_root:
            self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self.close_and_exit)
        self.bind("<Escape>", lambda _event: self.close_and_exit())

        frame = ttk.Frame(self, padding=(22, 18, 22, 18))
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="새 버전이 확인되었습니다", font=("Malgun Gothic", 14, "bold")).pack(anchor="w")
        ttk.Label(
            frame,
            text=(
                f"현재 버전  v{info.current_version}\n"
                f"새 버전     v{info.latest_version}"
            ),
            font=("Malgun Gothic", 10),
            justify="left",
        ).pack(anchor="w", pady=(12, 8))

        notes = str(info.notes or "").strip()
        if notes:
            notes_box = tk.Text(frame, width=64, height=7, wrap="word", font=("Malgun Gothic", 9), relief="solid", borderwidth=1)
            notes_box.insert("1.0", notes)
            notes_box.configure(state="disabled")
            notes_box.pack(fill="x", pady=(0, 10))

        ttk.Label(
            frame,
            text=(
                "업데이트를 진행하면 기존과 동일하게 공식 EXE를 HTTPS로 내려받아 SHA-256을 검증한 뒤 교체합니다.\n"
                "이 창을 닫으면 현재 Sunrise Cleaner도 종료됩니다. 업데이트를 건너뛰고 계속 사용하는 선택지는 없습니다."
            ),
            justify="left",
            wraplength=560,
        ).pack(anchor="w", pady=(0, 12))

        self.status_var = tk.StringVar(value="업데이트를 진행하거나 창을 닫아 프로그램을 종료하세요.")
        ttk.Label(frame, textvariable=self.status_var, justify="left", wraplength=560).pack(anchor="w", pady=(0, 12))
        self.update_button = ttk.Button(frame, text="업데이트 진행", command=self.begin_update)
        self.update_button.pack(fill="x", ipady=5)

        self.update_idletasks()
        width = max(620, self.winfo_reqwidth())
        height = max(360, self.winfo_reqheight())
        try:
            app.update_idletasks()
            if self._startup_hidden_root:
                screen_w = int(app.winfo_screenwidth())
                screen_h = int(app.winfo_screenheight())
                x = max(0, (screen_w - width) // 2)
                y = max(0, (screen_h - height) // 2)
            else:
                x = app.winfo_rootx() + max(0, (app.winfo_width() - width) // 2)
                y = app.winfo_rooty() + max(0, (app.winfo_height() - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            self.geometry(f"{width}x{height}")
        self.grab_set()
        self.focus_force()

    def begin_update(self) -> None:
        if self.busy or actual_operation_running(self.app) or closing(self.app):
            if not self.busy and not closing(self.app):
                mb.showinfo("작업 실행 중", "현재 작업이 안전하게 끝난 후 업데이트를 진행하세요.", parent=self)
            return
        self.busy = True
        self.update_button.configure(state="disabled")
        self.status_var.set("업데이트 파일을 다운로드하고 무결성을 검증하고 있습니다...")
        record_update_decision(approved=True, phase="download", latest_version=self.info.latest_version)
        try:
            start_self_update_download(self.app, self.info)
        except Exception as exc:
            self.set_error(str(exc))

    def set_error(self, message: str) -> None:
        self.busy = False
        self.status_var.set(message + "\n다시 시도하거나 창을 닫아 프로그램을 종료하세요.")
        try:
            self.update_button.configure(state="normal", text="업데이트 다시 시도")
            self.grab_set()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def set_applying(self, version: str) -> None:
        self.busy = True
        self.update_button.configure(state="disabled")
        self.status_var.set(f"v{version} 검증 완료 · 기존 프로그램을 안전하게 교체하고 다시 시작합니다...")

    def close_and_exit(self) -> None:
        record_update_decision(approved=False, phase="close_exit", latest_version=self.info.latest_version)
        try:
            self.app.logger.log("사용자가 필수 업데이트 창을 닫았습니다. 프로그램을 종료합니다.", "INFO")
        except Exception:
            pass
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            request_shutdown(self.app)
        except Exception:
            pass


def _defer_mandatory_update(app, info):
    if closing(app):
        return
    # Existing operation may still require its selection modal. Do not steal
    # its grab. Prevent new operations while the mandatory gate is pending.
    app._mandatory_gate_pending = True
    if actual_operation_running(app) or app.grab_current() is not None:
        app.after(100, lambda: _defer_mandatory_update(app, info))
        return
    _show_mandatory_update_dialog(app, info)


def _show_mandatory_update_dialog(app, info: UpdateInfo) -> MandatoryUpdateDialog:
    existing = getattr(app, "_mandatory_update_dialog", None)
    try:
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return existing
    except Exception:
        pass
    # During a startup Control gate the normal workspace must stay withdrawn.
    # The mandatory Toplevel is standalone in that state, preventing a flash of
    # the normal UI before the user chooses update or exit.
    if bool(getattr(app, "_control_gate_complete", False)):
        try:
            app.deiconify()
            app.lift()
        except Exception:
            pass
    dialog = MandatoryUpdateDialog(app, info)
    app._mandatory_update_dialog = dialog
    app._mandatory_update_info = info
    return dialog


def start_notice_monitor(app) -> None:
    if closing(app) or getattr(app, "_notice_monitor_started", False):
        return
    if _control_update_policy(app) == "block":
        return
    app._notice_monitor_started = True
    delay_ms = NOTICE_CHECK_INTERVAL_SECONDS * 1000 if getattr(app, "_startup_update_check_completed", False) else 1500
    app.after(delay_ms, lambda: _run_notice_monitor_once(app, initial=True))


def _run_notice_monitor_once(app, initial: bool = False) -> None:
    if closing(app) or not app.winfo_exists():
        return
    try:
        start_background(app, lambda: _notice_monitor_worker(app, initial), "자동 공지 확인")
    except Exception as exc:
        app.ui_queue.put(("notice_monitor_error", str(exc)))


def _notice_monitor_worker(app, initial: bool) -> None:
    try:
        result = check_notice_and_update(initial=initial)
        app.ui_queue.put(("notice_monitor_result", result))
    except Exception as exc:
        app.ui_queue.put(("notice_monitor_error", str(exc)))


def schedule_next_notice_check(app) -> None:
    if closing(app):
        return
    try:
        app.after(NOTICE_CHECK_INTERVAL_SECONDS * 1000, lambda: _run_notice_monitor_once(app, initial=False))
    except Exception:
        pass


def handle_notice_monitor_result(app, result: object) -> None:
    try:
        notice_text = str(getattr(result, "notice_text", "") or "").strip()
        if notice_text:
            from system_optimizer.ui.home_page import update_home_notice
            source = "원격 공지 확인 실패 가능 · 확인된 안내" if not getattr(result, "ok", True) else "원격 notice.txt 확인됨"
            update_home_notice(app, notice_text, source=source)
        latest = str(getattr(result, "latest_version", "") or "").strip()
        update_available = bool(getattr(result, "update_available", False))
        if update_available and latest:
            _set_update_status(app, f"새 버전 v{latest} 확인됨 · 업데이트 창 준비")
            app.logger.log(f"새 버전 v{latest} 자동 감지. 필수 업데이트 창을 표시합니다.", "INFO")
            existing = getattr(app, "_mandatory_update_dialog", None)
            existing_alive = False
            try:
                existing_alive = existing is not None and existing.winfo_exists()
            except Exception:
                existing_alive = False
            if not existing_alive and not getattr(app, "_update_check_inflight", False) and _control_update_policy(app) != "block":
                check_for_updates(app, automatic=True, startup_gate=False)
        elif not getattr(result, "ok", True):
            _set_update_status(app, "공지·업데이트 원격 확인 실패")
        else:
            _set_update_status(app, "공지·업데이트 자동 확인 정상")

        if bool(getattr(result, "should_notify", False)) and not update_available:
            title = str(getattr(result, "title", f"{APP_NAME} 업데이트 공지"))
            message = str(getattr(result, "message", "업데이트 공지사항이 변경되었습니다."))
            notified = False
            try:
                notified = show_windows_notification(title, message, hwnd=int(app.winfo_id()))
            except Exception:
                notified = False
            app.logger.log(f"업데이트 공지 변경 감지: {message}" + ("" if notified else " (Windows 알림 표시 실패, 로그로 대체)"), "INFO")
    finally:
        schedule_next_notice_check(app)


def handle_notice_monitor_error(app, message: str) -> None:
    _set_update_status(app, "공지 자동 확인 지연 · 네트워크 또는 게시 상태 확인 필요")
    try:
        app.logger.log(f"업데이트 공지 확인 실패: {message}", "WARN")
    finally:
        schedule_next_notice_check(app)


def handle_update_result(app, payload: object) -> None:
    try:
        context = getattr(app, "_update_check_context", {}) or {}
        app._update_check_inflight = False
        app._update_check_context = None
        automatic = bool(context.get("automatic", False))
        startup_gate = bool(context.get("startup_gate", False))
        try:
            info = payload.get("info") if isinstance(payload, dict) and "info" in payload else payload
            if not isinstance(info, UpdateInfo):
                raise TypeError("업데이트 확인 결과 형식이 올바르지 않습니다.")

            latest_value = str(info.latest_version or "").strip()
            latest_display = f"v{latest_value}" if latest_value else "확인 실패"
            if info.update_available:
                _set_update_status(app, f"새 버전 {latest_display} 확인됨")
                if not str(info.download_url or "").strip():
                    raise RuntimeError("새 버전이 확인되었지만 공식 다운로드 주소가 없습니다.")
                if startup_gate:
                    app.ui_queue.put(("startup_update_gate_result", {"update_available": True, "error": ""}))
                _defer_mandatory_update(app, info)
                return

            if not latest_value:
                _set_update_status(app, "업데이트 원격 확인 실패")
                app.logger.log(info.message, "WARN")
            else:
                _set_update_status(app, f"게시 버전 {latest_display} · 현재 v{info.current_version}")
            if startup_gate:
                app.ui_queue.put(("startup_update_gate_result", {"update_available": False, "error": "" if latest_value else info.message}))
            elif not automatic:
                message = "\n".join([
                    f"현재 버전: v{info.current_version}",
                    f"확인된 최신 버전: {latest_display}",
                    "",
                    str(info.message),
                ])
                mb.showinfo("업데이트 확인", message, parent=app)
        except Exception as exc:
            _set_update_status(app, "업데이트 확인 실패 · 로그 확인")
            if startup_gate:
                app.ui_queue.put(("startup_update_gate_result", {"update_available": False, "error": str(exc)}))
            elif not automatic:
                mb.showerror("업데이트 확인 실패", str(exc), parent=app)
    finally:
        registry(app).finish(vars(app).pop("_manual_update_task", None))


def handle_update_error(app, message: str) -> None:
    try:
        context = getattr(app, "_update_check_context", {}) or {}
        app._update_check_inflight = False
        app._update_check_context = None
        startup_gate = bool(context.get("startup_gate", False))
        automatic = bool(context.get("automatic", False))
        _set_update_status(app, "업데이트 확인 실패 · 네트워크와 로그를 확인하세요")
        app.logger.log(f"업데이트 확인 실패: {message}", "WARN")
        if startup_gate:
            app.ui_queue.put(("startup_update_gate_result", {"update_available": False, "error": str(message)}))
        elif not automatic:
            mb.showerror("업데이트 확인 실패", str(message), parent=app)
    finally:
        registry(app).finish(vars(app).pop("_manual_update_task", None))


def handle_notice_display_result(app, payload: object) -> None:
    try:
        try:
            if not isinstance(payload, dict):
                mb.showerror("공지사항 확인 실패", "공지사항 확인 결과 형식이 올바르지 않습니다.")
                return
            notice_text = str(payload.get("notice_text", "") or "").strip()
            notice_error = str(payload.get("notice_error", "") or "").strip()
            if not notice_text:
                notice_text = "표시할 공지사항이 없습니다."
            else:
                from system_optimizer.ui.home_page import update_home_notice
                update_home_notice(app, notice_text, source="공지사항 보기에서 확인한 notice.txt")
            if notice_error:
                notice_text += "\n\n※ 원격 공지사항 확인 중 문제가 있어 기본 안내를 표시했습니다."
            _set_update_status(app, "원격 공지 확인 실패 · 기본 안내" if notice_error else "공지사항 확인 완료")
            show_text_window(app, f"{APP_NAME} 공지사항", notice_text)
        except Exception as exc:
            _set_update_status(app, "공지사항 확인 실패 · 로그 확인")
            mb.showerror("공지사항 확인 실패", str(exc))
    finally:
        registry(app).finish(vars(app).pop("_notice_display_task", None))


def handle_notice_display_error(app, message: str) -> None:
    try:
        _set_update_status(app, "공지사항 확인 실패 · 로그 확인")
        mb.showerror("공지사항 확인 실패", str(message))
    finally:
        registry(app).finish(vars(app).pop("_notice_display_task", None))


def _mandatory_dialog(app) -> MandatoryUpdateDialog | None:
    dialog = getattr(app, "_mandatory_update_dialog", None)
    try:
        if isinstance(dialog, MandatoryUpdateDialog) and dialog.winfo_exists():
            return dialog
    except Exception:
        return None
    return None


def handle_self_update_download_result(app, result: object) -> None:
    dialog = _mandatory_dialog(app)
    try:
        if not isinstance(result, SelfUpdateDownloadResult):
            raise TypeError("업데이트 다운로드 결과 형식이 올바르지 않습니다.")
        if not result.ok:
            _set_update_status(app, "업데이트 다운로드 또는 검증 실패")
            app.logger.log(f"업데이트 다운로드 실패: {result.message}", "ERROR")
            if dialog is not None:
                dialog.set_error("업데이트 다운로드 또는 검증에 실패했습니다.")
                mb.showerror("업데이트 다운로드 실패", f"{result.message}\n\n로그: {get_update_log_path()}", parent=dialog)
            else:
                mb.showerror("업데이트 다운로드 실패", f"{result.message}\n\n로그: {get_update_log_path()}", parent=app)
            return

        _set_update_status(app, f"업데이트 v{result.latest_version} 다운로드·SHA-256 검증 완료")
        app.logger.log(result.message, "SUCCESS")
        record_update_decision(approved=True, phase="apply", latest_version=result.latest_version)
        if dialog is not None:
            dialog.set_applying(result.latest_version)
        def launch_after_drain():
            try:
                if launch_self_update_helper(result, restart=True):
                    app.logger.log("업데이트 적용을 위해 프로그램을 종료합니다.", "INFO")
                    return True
            except Exception as exc:
                app.logger.log(f"업데이트 도우미 실행 실패: {exc}", "ERROR")
            _set_update_status(app, "업데이트 적용 도우미 실행 실패")
            if dialog is not None:
                dialog.set_error("업데이트 적용 도우미 실행에 실패했습니다.")
            return False

        request_shutdown(app, before_exit=launch_after_drain)
    except Exception as exc:
        _set_update_status(app, "업데이트 적용 실패 · 로그 확인")
        if dialog is not None:
            dialog.set_error("업데이트 적용 중 오류가 발생했습니다.")
            mb.showerror("업데이트 적용 실패", str(exc), parent=dialog)
        else:
            mb.showerror("업데이트 적용 실패", str(exc), parent=app)


def handle_self_update_error(app, message: str) -> None:
    _set_update_status(app, "업데이트 오류 · 로그 확인")
    app.logger.log(f"업데이트 다운로드/적용 오류: {message}", "ERROR")
    dialog = _mandatory_dialog(app)
    if dialog is not None:
        dialog.set_error("업데이트 처리 중 오류가 발생했습니다.")
        mb.showerror("업데이트 오류", str(message), parent=dialog)
    else:
        mb.showerror("업데이트 오류", str(message), parent=app)
