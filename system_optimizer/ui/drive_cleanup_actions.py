from __future__ import annotations

import threading
import tkinter.messagebox as mb
from dataclasses import dataclass

from system_optimizer.core.delete_engine import delete_candidates
from system_optimizer.core.drive_cleanup import collect_drive_temp_cache_candidates
from system_optimizer.models import DeleteRecord
from system_optimizer.ui.selection_controller import SelectionResult


@dataclass(frozen=True)
class DriveCleanupRunResult:
    drives: tuple[str, ...]
    records: tuple[DeleteRecord, ...]
    optimize_results: tuple[object, ...]
    cancelled: bool = False


def run_selected_drive_cleanup(app) -> None:
    panel = getattr(app, "drive_analysis_panel", None)
    if panel is None:
        return
    drives = tuple(panel.cleanup_drives())
    if not drives:
        mb.showwarning("드라이브 정리", "정리 대상으로 선택한 드라이브가 없습니다.", parent=app)
        return
    if getattr(app, "worker", None) is not None and app.worker.is_alive():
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

    app.cancel_token.clear()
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
                if app.cancel_token.is_set():
                    break
                app.logger.log(f"[드라이브 정리] {drive} 임시·캐시 후보 검색 시작", "INFO")
                all_candidates.extend(collect_drive_temp_cache_candidates(drive, app.cancel_token))

            chosen = SelectionResult([], "cancel")
            if all_candidates and not app.cancel_token.is_set():
                chosen = app._ask_select(all_candidates)
                if getattr(chosen, "action", "cancel") not in {"delete", "cancel"}:
                    app.logger.log("드라이브 정리는 영구삭제 승인만 허용합니다. 다른 작업은 취소했습니다.", "WARN")
                    chosen = SelectionResult([], "cancel")
            if getattr(chosen, "action", "cancel") == "delete" and chosen:
                records.extend(
                    delete_candidates(
                        list(chosen),
                        app.cancel_token,
                        logger=app.logger,
                        mode="드라이브 임시·캐시 정리",
                    )
                )

            app.ui_queue.put(
                (
                    "drive_cleanup_result",
                    DriveCleanupRunResult(drives, tuple(records), (), bool(app.cancel_token.is_set())),
                )
            )
        except Exception as exc:
            app.ui_queue.put(("drive_cleanup_error", str(exc)))

    app.drive_cleanup_worker = threading.Thread(target=worker, daemon=True)
    app.drive_cleanup_worker.start()


def handle_drive_cleanup_result(app, payload: object) -> None:
    result = payload if isinstance(payload, DriveCleanupRunResult) else None
    panel = getattr(app, "drive_analysis_panel", None)
    if panel is None:
        return
    panel.run_cleanup_button.configure(text="선택 드라이브 정리 실행")
    if result is None:
        panel.run_cleanup_button.configure(state="normal" if panel.cleanup_drives() else "disabled")
        return
    app.drive_cleanup_running = False
    app.btn_stop.configure(state="disabled")
    app.workflow_status_var.set("드라이브 정리 완료 · 결과 버튼 또는 로그 폴더에서 세부 내용을 확인하세요")
    app.last_records.extend(result.records)
    deleted = sum(1 for item in result.records if item.status == "deleted")
    failed = sum(1 for item in result.records if item.status == "failed")
    for drive in result.drives:
        panel.set_cleanup_status(drive, "정리 완료" if not result.cancelled else "정리 중지", "normal" if not failed else "warning")
        panel.set_cleanup_choice(drive, False)
    panel.run_cleanup_button.configure(state="disabled")
    detail = f"임시·캐시 삭제 {deleted}건"
    if failed:
        detail += f" / 실패 {failed}건"
    mb.showinfo("드라이브 정리 완료", detail, parent=app)


def handle_drive_cleanup_error(app, message: str) -> None:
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
    mb.showerror("드라이브 정리 오류", message, parent=app)
