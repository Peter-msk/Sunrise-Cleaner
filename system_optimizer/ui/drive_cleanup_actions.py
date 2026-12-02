from __future__ import annotations

import threading
import tkinter.messagebox as mb
from dataclasses import dataclass

from system_optimizer.core.delete_engine import delete_candidates
from system_optimizer.core.drive_cleanup import collect_drive_temp_cache_candidates
from system_optimizer.models import DeleteRecord
from system_optimizer.ui.selection_controller import SelectionResult
from system_optimizer.ui.state import operation_running
from system_optimizer.ui.task_lifecycle import closing, registry, start_worker


@dataclass(frozen=True)
class DriveCleanupRunResult:
    drives: tuple[str, ...]
    records: tuple[DeleteRecord, ...]
    optimize_results: tuple[object, ...]
    cancelled: bool = False


def run_selected_drive_cleanup(app) -> None:
    if closing(app):
        return
    panel = getattr(app, "drive_analysis_panel", None)
    if panel is None:
        return
    drives = tuple(panel.cleanup_drives())
    if not drives:
        mb.showwarning("드라이브 정리", "정리 대상으로 선택한 드라이브가 없습니다.", parent=app)
        return
    if operation_running(app):
        mb.showwarning("작업 실행 중", "현재 검색·검토 작업이 끝난 뒤 드라이브 정리를 실행하세요.", parent=app)
        return
    message = (
        "선택한 드라이브를 정리합니다.\n\n"
        "허용 범위\n"
        "• 명확한 Temp/Cache 계열의 오래된 하위 항목만 후보로 검색\n\n"
        "실행하지 않는 작업\n"
        "• Windows 서비스 제어, CHKDSK 복구, SFC, 드라이브 최적화, 휴지통 비우기\n"
        "• 문서·사진·일반 사용자 파일 삭제\n\n"
        "임시·캐시 항목은 다음 선택창에서 한 번 더 확인합니다. 계속하시겠습니까?"
    )
    if not mb.askyesno("선택 드라이브 정리 확인", message, parent=app):
        return

    if operation_running(app):
        return
    cancel_token = threading.Event()
    app.cancel_token = cancel_token
    app.drive_cleanup_running = True
    app.btn_stop.configure(state="normal")
    app.workflow_status_var.set("드라이브 정리 중 · 선택한 임시·캐시 후보만 처리")
    panel.run_cleanup_button.configure(state="disabled", text="정리 준비 중...")
    for drive in drives:
        panel.set_cleanup_status(drive, "정리 후보 확인 중", "observe")

    def worker() -> None:
        records: list[DeleteRecord] = []
        try:
            all_candidates = []
            for drive in drives:
                if cancel_token.is_set():
                    break
                app.logger.log(f"[드라이브 정리] {drive} 임시·캐시 후보 검색 시작", "INFO")
                all_candidates.extend(collect_drive_temp_cache_candidates(drive, cancel_token))

            chosen = SelectionResult([], "cancel")
            if all_candidates and not cancel_token.is_set():
                chosen = app._ask_select(all_candidates)
                if getattr(chosen, "action", "cancel") not in {"delete", "cancel"}:
                    app.logger.log("드라이브 정리는 영구삭제 승인만 허용합니다. 다른 작업은 취소했습니다.", "WARN")
                    chosen = SelectionResult([], "cancel")
            if getattr(chosen, "action", "cancel") == "delete" and chosen and not cancel_token.is_set():
                records.extend(
                    delete_candidates(
                        list(chosen),
                        cancel_token,
                        logger=app.logger,
                        mode="드라이브 임시·캐시 정리",
                    )
                )

            app.ui_queue.put(
                (
                    "drive_cleanup_result",
                    DriveCleanupRunResult(drives, tuple(records), (), bool(cancel_token.is_set())),
                )
            )
        except Exception as exc:
            app.ui_queue.put(("drive_cleanup_error", str(exc)))

    app.drive_cleanup_worker = threading.Thread(target=worker, daemon=False)
    try:
        app._drive_cleanup_task = start_worker(app, app.drive_cleanup_worker, "드라이브 정리", cancel=cancel_token, pending_ui=True)
    except Exception as exc:
        handle_drive_cleanup_error(app, str(exc))


def handle_drive_cleanup_result(app, payload: object) -> None:
    try:
        if not getattr(app, "drive_cleanup_running", True):
            return
        if not isinstance(payload, DriveCleanupRunResult):
            handle_drive_cleanup_error(app, "드라이브 정리 결과 형식 오류")
            return
        result = payload
        panel = getattr(app, "drive_analysis_panel", None)
        app.drive_cleanup_running = False
        app.btn_stop.configure(state="disabled")
        app.workflow_status_var.set("드라이브 정리 중지됨 · 현재까지 결과를 확인하세요" if result.cancelled else "드라이브 정리 완료 · 결과 버튼 또는 로그 폴더에서 세부 내용을 확인하세요")
        app.last_records.extend(result.records)
        deleted = sum(1 for item in result.records if item.status == "deleted")
        failed = sum(1 for item in result.records if item.status == "failed")
        if panel is None:
            return
        panel.run_cleanup_button.configure(text="선택 드라이브 정리 실행")
        for drive in result.drives:
            panel.set_cleanup_status(drive, "정리 완료" if not result.cancelled else "정리 중지", "normal" if not failed and not result.cancelled else "warning")
            panel.set_cleanup_choice(drive, False)
        panel.run_cleanup_button.configure(state="disabled")
        detail = f"임시·캐시 삭제 {deleted}건"
        if failed:
            detail += f" / 실패 {failed}건"
        if closing(app):
            return
        mb.showinfo("드라이브 정리 중지" if result.cancelled else "드라이브 정리 완료", detail, parent=app)
    finally:
        registry(app).finish(vars(app).pop("_drive_cleanup_task", None))


def handle_drive_cleanup_error(app, message: str) -> None:
    try:
        if not getattr(app, "drive_cleanup_running", True):
            return
        app.drive_cleanup_running = False
        try:
            app.btn_stop.configure(state="disabled")
        except Exception:
            pass
        app.workflow_status_var.set("드라이브 정리 오류 · 로그를 확인하세요")
        panel = getattr(app, "drive_analysis_panel", None)
        if panel is not None:
            panel.run_cleanup_button.configure(text="선택 드라이브 정리 실행", state="normal" if panel.cleanup_drives() else "disabled")
            for drive in panel.cleanup_drives():
                panel.set_cleanup_status(drive, "정리 오류", "warning")
        app.logger.log(f"드라이브 정리 오류: {message}", "ERROR")
        if not closing(app):
            mb.showerror("드라이브 정리 오류", message, parent=app)
    finally:
        registry(app).finish(vars(app).pop("_drive_cleanup_task", None))
