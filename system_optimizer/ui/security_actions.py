from __future__ import annotations

import threading
import tkinter.messagebox as mb

from system_optimizer.core.security_scan import DefenderScanResult, defender_command, run_windows_defender_quick_scan
from system_optimizer.ui.dialogs import show_text_window
from system_optimizer.ui.state import operation_running
from system_optimizer.ui.task_lifecycle import closing, registry, start_worker


def run_defender_quick_scan(app) -> None:
    """Start the vendor Defender scan only after an explicit user decision."""
    if closing(app):
        return
    if getattr(app, "defender_scan_running", False):
        mb.showinfo("Defender 빠른 검사", "이미 Defender 빠른 검사가 실행 중입니다.")
        return
    if operation_running(app):
        mb.showwarning("작업 실행 중", "현재 최적화 작업이 끝난 뒤 Defender 빠른 검사를 시작하세요.")
        return
    if not defender_command():
        mb.showwarning(
            "Defender 빠른 검사",
            "Microsoft Defender 명령 도구(MpCmdRun.exe)를 찾지 못했습니다.\nWindows 보안 앱에서 직접 검사 상태를 확인하세요.",
        )
        return
    if not mb.askyesno(
        "Defender 빠른 검사 확인",
        "Microsoft Defender 공식 도구로 현재 PC의 빠른 검사를 시작합니다.\n"
        "검사 시간은 시스템 상태에 따라 달라지며, 검사 중에는 일부 디스크 사용량이 증가할 수 있습니다.\n\n"
        "빠른 검사를 시작하시겠습니까?",
        parent=app,
    ):
        return

    if operation_running(app):
        return
    app.defender_scan_running = True
    if getattr(app, "btn_stop", None) is not None:
        app.btn_stop.configure(state="normal")
    app.workflow_status_var.set("Defender 빠른 검사 실행 중 · Windows 보안 결과를 확인하세요")
    app.logger.log("사용자 승인으로 Microsoft Defender 빠른 검사를 시작합니다.", "INFO")
    cancel_token = threading.Event()
    app.defender_cancel_token = cancel_token

    def progress(elapsed: float, label: str) -> None:
        app.ui_queue.put(("defender_scan_progress", (elapsed, label)))

    def worker() -> None:
        try:
            result = run_windows_defender_quick_scan(cancel_token, progress)
            app.ui_queue.put(("defender_scan_result", result))
        except Exception as exc:
            app.ui_queue.put(("defender_scan_error", str(exc)))

    try:
        app._defender_task = start_worker(app, threading.Thread(target=worker, name="SunriseDefenderQuickScan", daemon=False), "Defender 검사", cancel=cancel_token, pending_ui=True)
    except Exception as exc:
        handle_defender_scan_error(app, str(exc))


def handle_defender_scan_progress(app, payload: object) -> None:
    try:
        elapsed, label = payload  # type: ignore[misc]
        app.workflow_status_var.set(f"{label} · 경과 {float(elapsed):.0f}초")
    except Exception:
        app.workflow_status_var.set("Defender 빠른 검사 실행 중")


def handle_defender_scan_result(app, result: object) -> None:
    try:
        if not getattr(app, "defender_scan_running", True):
            return
        app.defender_scan_running = False
        app.defender_cancel_token = None
        if getattr(app, "btn_stop", None) is not None and not (getattr(app, "worker", None) and app.worker.is_alive()):
            app.btn_stop.configure(state="disabled")
        if closing(app):
            return
        if not isinstance(result, DefenderScanResult):
            app.workflow_status_var.set("Defender 검사 결과 형식 오류")
            mb.showerror("Defender 빠른 검사", "검사 결과 형식을 확인하지 못했습니다.")
            return
        app.workflow_status_var.set("Defender 빠른 검사 완료 · Windows 보안에서 상세 결과 확인")
        app.logger.log(result.message, "SUCCESS" if result.ok else "WARN")
        lines = [
            result.message,
            f"상태: {result.status} / 반환 코드: {result.return_code} / 경과: {result.elapsed_seconds:.1f}초",
            "",
            "이 기능은 Microsoft Defender의 공식 빠른 검사만 실행하며, Sunrise Cleaner가 악성코드 판정을 대신하지 않습니다.",
        ]
        if result.output.strip():
            lines.extend(["", "[MpCmdRun 출력 일부]", result.output])
        show_text_window(app, "Defender 빠른 검사 결과", "\n".join(lines))
    finally:
        registry(app).finish(vars(app).pop("_defender_task", None))


def handle_defender_scan_error(app, message: str) -> None:
    try:
        if not getattr(app, "defender_scan_running", True):
            return
        app.defender_scan_running = False
        app.defender_cancel_token = None
        if getattr(app, "btn_stop", None) is not None and not (getattr(app, "worker", None) and app.worker.is_alive()):
            app.btn_stop.configure(state="disabled")
        app.workflow_status_var.set("Defender 빠른 검사 실패 · 로그 확인")
        app.logger.log(f"Defender 빠른 검사 실패: {message}", "ERROR")
        if not closing(app):
            mb.showerror("Defender 빠른 검사 실패", message)
    finally:
        registry(app).finish(vars(app).pop("_defender_task", None))
