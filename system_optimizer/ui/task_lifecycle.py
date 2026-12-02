"""Application-owned worker lifetime; all registry access is on the Tk thread.
Workers may only send data/callbacks via the queue, never call Tk directly.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass(eq=False)
class Task:
    label: str
    thread: threading.Thread
    cancel: threading.Event | None
    exclusive: bool
    pending_ui: bool = False


class TaskRegistry:
    def __init__(self):
        self.tasks: list[Task] = []
        self.closing = False

    def active(self):
        self.tasks[:] = [t for t in self.tasks if t.pending_ui or t.thread.is_alive()]
        return tuple(self.tasks)

    def busy(self):
        return any(t.exclusive for t in self.active())

    def start(self, label, thread, *, cancel=None, exclusive=True, pending_ui=False):
        if self.closing or (exclusive and self.busy()):
            raise RuntimeError("다른 작업이 진행 중이거나 프로그램을 종료하고 있습니다.")
        task = Task(label, thread, cancel, exclusive, pending_ui)
        self.tasks.append(task)
        try:
            thread.start()
        except BaseException:
            self.tasks.remove(task)
            raise
        return task

    def finish(self, task):
        if task is not None:
            task.pending_ui = False
        self.active()

    def begin_shutdown(self):
        self.closing = True
        for task in self.active():
            if task.cancel is not None:
                task.cancel.set()


def registry(app):
    # Explicit instance storage also supports legacy test fixtures.
    current = vars(app).get("task_registry")
    if current is None:
        current = app.task_registry = TaskRegistry()
    return current


def closing(app):
    current = vars(app).get("task_registry")
    return bool(current is not None and current.closing)


def start_worker(app, thread, label, *, cancel=None, exclusive=True, pending_ui=False):
    return registry(app).start(label, thread, cancel=cancel, exclusive=exclusive, pending_ui=pending_ui)


def start_background(app, target, label):
    if closing(app):
        return None
    return start_worker(app, threading.Thread(target=target, name=label, daemon=False), label, exclusive=False)


def post_ui(app, callback, *args, terminal=False):
    # Terminal handlers must not destroy a popup while its worker is alive.
    producer = threading.current_thread() if terminal else None
    app.ui_queue.put(("managed_callback", (callback, args, producer)))


# These internal read-only/cleanup workers can outlive their caller's bounded
# timeout. Do not wait for unrelated libraries, nor kill an active OS call.
_CHILD_NAMES = {"SunrisePrintQueueScan", "SunriseUpdatePostStartCleanup", "sunrise-hash-output", "SunriseChkdskOutput", "SunriseNotificationCleanup"}


def remaining_children():
    return tuple(t for t in threading.enumerate() if t.is_alive() and
                 (t.name in _CHILD_NAMES or t.name.startswith(("SunriseSize_", "SunriseSpecial-"))))


def request_shutdown(app, *, before_exit=None):
    """Idempotent asynchronous shutdown. Never join on the Tk event thread."""
    from system_optimizer.core.settings_store import save_settings, settings_for_app
    tasks = registry(app)
    if tasks.closing:
        return
    tasks.begin_shutdown()
    for name in ("cancel_token", "defender_cancel_token"):
        token = getattr(app, name, None)
        if token is not None:
            token.set()
    dialog = vars(app).get("_active_selection_dialog")
    if dialog is not None:
        try:
            dialog.cancel()
        except Exception:
            pass
    # Keep the visible workspace responsive and give mandatory-update/withdrawn
    # startup paths a visible wait indicator, without a nested modal event loop.
    started = time.monotonic()
    wait_window = None
    wait_text = None
    def check():
        nonlocal wait_window, wait_text
        active = tasks.active()
        children = remaining_children()
        legacy = any(bool(getattr(app, name, False)) for name in
                     ("workflow_running", "drive_cleanup_running", "defender_scan_running"))
        if active or children or legacy or not app.ui_queue.empty():
            labels = ", ".join(dict.fromkeys(t.label for t in active)) or "작업 종료 및 결과 정리"
            message = f"안전한 종료 대기 중 · {labels} · {time.monotonic()-started:.0f}초\n현재 작업이 끝나면 자동으로 종료합니다."
            app.workflow_status_var.set(message)
            if wait_window is None:
                import tkinter as tk
                from tkinter import ttk
                wait_window = tk.Toplevel(app)
                wait_window.title("Sunrise Cleaner 종료 대기")
                wait_window.protocol("WM_DELETE_WINDOW", lambda: None)
                wait_text = tk.StringVar(master=wait_window)
                ttk.Label(wait_window, textvariable=wait_text, wraplength=440, padding=18).pack()
                wait_window.lift()
                # Do not steal a live messagebox grab: its callback may be
                # the very terminal event that shutdown is waiting for.
            wait_text.set(message)
            try:
                if app.grab_current() is None:
                    wait_window.grab_set()
            except Exception:
                pass
            app.after(80, check)
            return
        try:
            save_settings(settings_for_app(app))
        except Exception:
            pass
        if before_exit is not None:
            # An update helper has a finite PID-exit timeout. Launch only
            # after all app work is drained, then exit immediately.
            if wait_window is not None:
                wait_window.destroy()
                wait_window = None
            try:
                allowed = bool(before_exit())
            except Exception as exc:
                app.logger.log(f"종료 직전 처리 실패: {exc}", "ERROR")
                allowed = False
            if not allowed:
                tasks.closing = False
                app.workflow_status_var.set("종료 보류 · 업데이트 적용 실패")
                return
        # Cancel remaining Tk timers without deleting another widget's Tcl
        # command; normal widget destruction owns command cleanup.
        for timer in app.tk.splitlist(app.tk.call("after", "info")):
            app.tk.call("after", "cancel", timer)
        app.destroy()
    app.after(0, check)
