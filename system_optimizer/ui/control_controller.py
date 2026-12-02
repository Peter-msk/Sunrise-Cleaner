from __future__ import annotations

from system_optimizer.ui.task_lifecycle import closing, start_background, request_shutdown
import tkinter as tk
import tkinter.messagebox as mb
from tkinter import ttk
from typing import Callable

from system_optimizer.core.control_client import ControlDecision, decision_summary, resolve_control


def start_startup_control(app, *, ready_callback: Callable[[], None] | None = None) -> None:
    """Resolve Sunrise Control before normal application entry.

    The production widget tree is already constructed, but the root remains
    withdrawn until the decision is known. Network work stays off the Tk thread.
    """
    if closing(app) or getattr(app, "_control_gate_started", False):
        return
    app._control_gate_started = True
    app._control_gate_complete = False
    app._startup_ready_callback = ready_callback
    app._startup_update_gate_pending = False
    app._startup_update_required_by_control = False
    app._control_decision = None
    try:
        app.withdraw()
    except Exception:
        pass
    try:
        app.update_status_var.set("Sunrise Control 정책 확인 중...")
        app.runtime_update_status_var.set("Sunrise Control 정책 확인 중...")
    except Exception:
        pass
    try:
        start_background(app, lambda: _control_worker(app), "SunriseControl")
    except Exception as exc:
        app.ui_queue.put(("control_error", str(exc)))


def _control_worker(app) -> None:
    try:
        decision = resolve_control()
        app.ui_queue.put(("control_result", decision))
    except Exception as exc:
        # resolve_control is fail-open by contract, so reaching this branch is
        # an unexpected local implementation failure rather than a remote outage.
        app.ui_queue.put(("control_error", str(exc)))


def _show_root_for_modal(app) -> None:
    try:
        app.deiconify()
        app.lift()
        app.update_idletasks()
    except Exception:
        pass


class ControlPolicyDialog(tk.Toplevel):
    """Small startup gate for maintenance/block without flashing the main UI."""

    def __init__(self, app, decision: ControlDecision) -> None:
        super().__init__(app)
        self.app = app
        self.decision = decision
        self.title("Sunrise Cleaner 점검 안내" if decision.operation == "maintenance" else "Sunrise Cleaner 사용 안내")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.close_and_exit)
        self.bind("<Escape>", lambda _event: self.close_and_exit())

        default_message = (
            "현재 시스템 점검 중입니다.\n잠시 후 다시 실행해 주세요."
            if decision.operation == "maintenance"
            else "현재 이 프로그램의 사용이 일시 중지되었습니다.\n공지 또는 업데이트 안내를 확인해 주세요."
        )
        message = decision.message.strip() or default_message

        frame = ttk.Frame(self, padding=(22, 18, 22, 18))
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text="Sunrise Control 안내",
            font=("Malgun Gothic", 13, "bold"),
        ).pack(anchor="w")
        if len(message) > 600 or message.count("\n") > 8:
            message_shell = ttk.Frame(frame)
            message_shell.pack(fill="both", expand=True, pady=(12, 16))
            message_box = tk.Text(
                message_shell,
                name="control_message_scroll",
                width=68,
                height=10,
                wrap="word",
                font=("Malgun Gothic", 9),
                relief="solid",
                borderwidth=1,
            )
            scrollbar = ttk.Scrollbar(message_shell, orient="vertical", command=message_box.yview)
            message_box.configure(yscrollcommand=scrollbar.set)
            message_box.insert("1.0", message)
            message_box.configure(state="disabled")
            message_box.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")
        else:
            ttk.Label(
                frame,
                text=message,
                justify="left",
                wraplength=520,
            ).pack(anchor="w", fill="x", pady=(12, 16))
        ttk.Button(frame, text="종료", command=self.close_and_exit).pack(fill="x", ipady=4)

        self.update_idletasks()
        width = max(560, min(680, self.winfo_reqwidth()))
        height = max(230, min(520, self.winfo_reqheight()))
        try:
            screen_w = int(app.winfo_screenwidth())
            screen_h = int(app.winfo_screenheight())
            x = max(0, (screen_w - width) // 2)
            y = max(0, (screen_h - height) // 2)
            self.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            self.geometry(f"{width}x{height}")
        self.grab_set()
        self.lift()
        self.focus_force()

    def close_and_exit(self) -> None:
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            request_shutdown(self.app)
        except Exception:
            pass


def _terminate_with_control_message(app, decision: ControlDecision) -> None:
    existing = getattr(app, "_control_policy_dialog", None)
    try:
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
    except Exception:
        pass
    # The production root remains withdrawn until Control allows normal entry.
    # A standalone Toplevel avoids a one-frame flash of the normal workspace.
    dialog = ControlPolicyDialog(app, decision)
    app._control_policy_dialog = dialog


def _enter_normal_application(app) -> None:
    if getattr(app, "_control_gate_complete", False):
        return
    app._control_gate_complete = True
    try:
        app.deiconify()
        app.lift()
    except Exception:
        pass

    decision = getattr(app, "_control_decision", None)
    if decision is None or getattr(decision, "update", "allow") != "block":
        # Imported lazily to keep the Control Local Owner independent of the
        # updater implementation. The existing updater remains authoritative.
        from system_optimizer.ui.update_controller import start_notice_monitor
        start_notice_monitor(app)

    callback = getattr(app, "_startup_ready_callback", None)
    app._startup_ready_callback = None
    if callable(callback):
        try:
            app.after(350, callback)
        except Exception:
            pass


def handle_control_result(app, decision: object) -> None:
    if not isinstance(decision, ControlDecision):
        handle_control_error(app, "Control decision 형식이 올바르지 않습니다.")
        return
    app._control_decision = decision
    summary = decision_summary(decision)
    level = "WARN" if summary["source"] in {"cache", "fallback"} else "INFO"
    suffix = " · 원격 Control 조회 실패와 제품 자체 오류를 분리하여 캐시/fallback을 적용" if level == "WARN" else ""
    app.logger.log(
        "Sunrise Control 적용: "
        f"source={summary['source']} operation={summary['operation']} update={summary['update']} "
        f"revision={summary['control_revision']}" + suffix,
        level,
    )

    if decision.operation in {"maintenance", "block"} and not (
        decision.update == "required" and decision.update_required_now
    ):
        _terminate_with_control_message(app, decision)
        return

    if decision.update == "block":
        if decision.operation == "allow":
            try:
                app.update_status_var.set("Sunrise Control · 업데이트 확인 비활성")
                app.runtime_update_status_var.set("Sunrise Control · 업데이트 확인 비활성")
            except Exception:
                pass
            _enter_normal_application(app)
        else:
            _terminate_with_control_message(app, decision)
        return

    from system_optimizer.ui.update_controller import check_for_updates
    if decision.update == "required" and decision.update_required_now:
        # A minimum-version violation is the one case where normal entry must
        # wait for the existing updater because the installed version is not
        # allowed to continue.
        app._startup_update_gate_pending = True
        app._startup_update_required_by_control = True
        check_for_updates(app, automatic=True, startup_gate=True)
        return

    # For the normal allow path, do not turn network latency into a blank
    # startup screen. Enter the app immediately, then perform one automatic
    # update check in the background. If a newer version is found, the modal
    # update-or-exit gate appears automatically.
    app._startup_update_check_completed = True
    _enter_normal_application(app)
    check_for_updates(app, automatic=True, startup_gate=False)


def finish_startup_update_check(app, *, update_available: bool, error: str = "") -> None:
    if not getattr(app, "_startup_update_gate_pending", False):
        return
    app._startup_update_gate_pending = False
    required = bool(getattr(app, "_startup_update_required_by_control", False))
    app._startup_update_required_by_control = False
    decision = getattr(app, "_control_decision", None)

    if update_available:
        # The mandatory update dialog owns the gate from this point.
        return

    if required:
        _show_root_for_modal(app)
        detail = "\n\n업데이트 확인 오류: " + error if error else ""
        try:
            mb.showerror(
                "업데이트 필요",
                "Sunrise Control 정책상 현재 버전은 최소 지원 버전보다 낮습니다.\n"
                "필수 업데이트를 확인하지 못해 프로그램을 계속 실행할 수 없습니다."
                + detail,
                parent=app,
            )
        finally:
            try:
                request_shutdown(app)
            except Exception:
                pass
        return

    if decision is not None and getattr(decision, "operation", "allow") != "allow":
        _terminate_with_control_message(app, decision)
        return

    if error:
        app.logger.log(f"시작 업데이트 확인 지연: {error}. 기존 버전으로 정상 진입합니다.", "WARN")
    _enter_normal_application(app)


def handle_control_error(app, message: str) -> None:
    # Unexpected local Control-client failures do not become a product-wide
    # outage. The v1 fallback contract is allow/allow.
    app.logger.log(f"Sunrise Control 로컬 처리 오류: {message}. fallback allow/allow 적용", "WARN")
    app._control_decision = ControlDecision(
        source="fallback",
        operation="allow",
        update="allow",
        minimum_version="",
        update_required_now=False,
        message="",
        control_revision=0,
        cache_ttl_seconds=21600,
    )
    app._startup_update_gate_pending = True
    app._startup_update_required_by_control = False
    from system_optimizer.ui.update_controller import check_for_updates
    check_for_updates(app, automatic=True, startup_gate=True)
