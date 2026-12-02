from __future__ import annotations

import threading
import time
import tkinter.messagebox as mb

from system_optimizer.core.workflow import WorkflowManager
from system_optimizer.core.activity_history import record_activity_run
from system_optimizer.core.workflow_contracts import WorkflowOptions
from system_optimizer.ui.theme import set_progress_style
from system_optimizer.ui.state import operation_running
from system_optimizer.ui.task_lifecycle import closing, registry, start_worker, request_shutdown
from system_optimizer.ui.drive_recommendations import show_drive_recommendations, update_drive_recommendation_button
from system_optimizer.utils.notifications import show_windows_notification
from system_optimizer.core.settings_store import save_settings, settings_for_app


def start_workflow(app, *, options_override: WorkflowOptions | None = None) -> None:
    if closing(app):
        return
    if getattr(app, "defender_scan_running", False):
        mb.showwarning("작업 실행 중", "Defender 빠른 검사가 끝난 뒤 다른 작업을 시작하세요.")
        return
    if operation_running(app):
        mb.showwarning("작업 실행 중", "현재 작업이 끝난 뒤 다시 실행하세요.", parent=app)
        return
    options = WorkflowOptions.normalize(options_override) if options_override is not None else WorkflowOptions(
        auto_cleanup=bool(app.opt_auto.get()),
        space_recovery=bool(app.opt_space_recovery.get()),
        programs=bool(app.opt_programs.get()),
        disk=bool(app.opt_disk.get()),
        disk_health=bool(app.opt_disk_health.get()),
        disk_fragmentation_analysis=bool(app.opt_disk_fragmentation.get()),
        security_scan=bool(app.opt_security_scan.get()),
        performance_test=bool(app.opt_performance_test.get()),
        system_diagnostics=bool(app.opt_system_diagnostics.get()),
        file_analysis=bool(app.opt_file_analysis.get()),
        disk_health_drives=tuple(
            drive for drive, variable in getattr(app, "disk_health_drive_vars", {}).items() if variable.get()
        ),
        selectable=bool(app.opt_selectable.get()),
        print_queue=bool(app.opt_print_queue.get()),
        update_residue=bool(app.opt_update_residue.get()),
    )
    if not options.any_enabled():
        mb.showwarning("옵션 선택", "수행할 작업을 하나 이상 선택하세요.")
        return
    if options.disk_health and not options.disk_health_drives:
        mb.showwarning("드라이브 선택", "읽기 전용 건강 진단을 실행할 드라이브를 하나 이상 선택하세요.", parent=app)
        return
    if options.performance_test and not mb.askyesno(
        "드라이브 성능 샘플 검사 확인",
        "선택한 드라이브에 최대 64MiB의 임시 파일을 쓰고 읽어 비파괴 성능 샘플을 측정합니다.\n"
        "측정 파일은 작업 후 삭제되며, 전체 스트레스 테스트·장애 확정 진단은 수행하지 않습니다.\n\n"
        "성능 샘플 검사를 시작하시겠습니까?",
        parent=app,
    ):
        return
    # Freeze the exact run contract before UI state can change during the worker lifecycle.
    if operation_running(app):
        return
    app.current_workflow_options = options
    app.cancel_token = threading.Event()
    app.workflow_status_var.set("실행 중 · 검색과 검토 단계에서는 삭제하지 않습니다")
    progress_bar = getattr(app, "dashboard_workflow_progress", None)
    if progress_bar is not None:
        progress_bar["value"] = 0.0
        set_progress_style(progress_bar, "run")
    progress_title = getattr(app, "dashboard_progress_title_var", None)
    progress_phase = getattr(app, "dashboard_progress_phase_var", None)
    progress_percent = getattr(app, "dashboard_progress_percent_var", None)
    if progress_title is not None:
        progress_title.set("검사 진행률")
    if progress_phase is not None:
        progress_phase.set("검사 준비 중")
    if progress_percent is not None:
        progress_percent.set("0%")
    app.last_storage_diagnostics = None
    app.last_space_recovery = None
    app.last_security_scan = None
    app.last_performance_result = None
    app.last_system_diagnostics = None
    app.last_file_analysis = None
    app.last_directory_analysis = {}
    app.last_space_delta = None
    if getattr(app, "drive_analysis_panel", None) is not None:
        app.drive_analysis_panel.set_selected_drives(options.disk_health_drives, user_activated=bool(options.disk_health_drives))
        app.drive_analysis_panel.clear_results()
    app.drive_recommendations = []
    app.last_run_had_disk_health = bool(options.disk_health)
    if getattr(app, "btn_drive_recommendations", None) is not None:
        app.btn_drive_recommendations.configure(
            text="드라이브 진단 중..." if options.disk_health else "드라이브 작업 센터",
            state="disabled",
        )
    app.last_records = []
    if hasattr(app, "refresh_dashboard"):
        try:
            app.refresh_dashboard(refresh_disk_usage=False)
        except Exception:
            pass
    app.btn_start.configure(state="disabled")
    if getattr(app, "dashboard_right_start", None) is not None:
        app.dashboard_right_start.configure(state="disabled")
    app.btn_stop.configure(state="normal")
    focus_analyze = getattr(app, "dashboard_focus_analyze_button", None)
    if focus_analyze is not None:
        focus_analyze.configure(state="disabled")
    app._set_summary("작업 준비 중...\n")
    app.search_progress["value"] = 0
    app.delete_progress["value"] = 0
    app.search_started_at = time.monotonic()
    app.search_finished_at = None
    app.delete_started_at = None
    app.delete_finished_at = None
    app.search_phase_var.set("검색·검토 준비 중")
    app.search_percent_var.set("0.0%")
    app.search_path_var.set("현재 위치: -")
    app.drive_var.set("-")
    app.scan_var.set("-")
    app.search_metric_task_var.set("준비 중")
    app.search_metric_items_var.set("0개")
    app.search_metric_size_var.set("-")
    app.search_metric_elapsed_var.set("00:00:00")
    app.delete_phase_var.set("대기 · 검색 완료 후 사용자가 승인한 항목만 삭제합니다")
    app.delete_percent_var.set("0.0%")
    app.delete_path_var.set("검색·검토 완료 후 항목 검토 및 승인 대기")
    app.delete_count_var.set("진행: 0/0")
    app.delete_metric_pending_var.set("0개")
    app.delete_metric_size_var.set("선택 후 계산")
    app.delete_metric_processed_var.set("0 / 0")
    app.delete_metric_elapsed_var.set("00:00:00")
    set_progress_style(app.search_progress, "run")
    set_progress_style(app.delete_progress, "idle")

    app.workflow = WorkflowManager(
        logger=app.logger,
        cancel_token=app.cancel_token,
        search_progress_cb=app._emit_search_progress,
        delete_progress_cb=app._emit_delete_progress,
        summary_cb=lambda text: app.ui_queue.put(("summary", text)),
        ask_select_cb=app._ask_select,
        show_deleted_cb=app._show_deleted,
        done_cb=app._done,
    )

    manager = app.workflow

    def run() -> None:
        try:
            manager.run(options)
        except Exception as exc:
            # Covers failures before the core workflow enters its own try/finally.
            manager.had_fatal_error = True
            app.logger.log(f"작업 실행 오류: {exc}", "ERROR")
            app._done(manager.cancel_token.is_set())

    app.worker = threading.Thread(target=run, daemon=False)
    app.workflow_running = True
    try:
        app._workflow_task = start_worker(app, app.worker, "검색·정리", cancel=app.cancel_token, pending_ui=True)
    except Exception as exc:
        app.workflow.had_fatal_error = True
        app.logger.log(f"작업 스레드 시작 실패: {exc}", "ERROR")
        on_workflow_done(app, False)



def _enabled_feature_labels(options: WorkflowOptions | None) -> list[str]:
    mapping = (
        ("자동 안전 정리", "opt_auto"),
        ("용량 확보", "opt_space_recovery"),
        ("프로그램/ActiveX", "opt_programs"),
        ("드라이브 정리", "opt_disk"),
        ("저장장치 진단", "opt_disk_health"),
        ("조각화 진단", "opt_disk_fragmentation"),
        ("보안 노출", "opt_security_scan"),
        ("성능 샘플", "opt_performance_test"),
        ("Windows 진단", "opt_system_diagnostics"),
        ("파일 분석", "opt_file_analysis"),
        ("선택형 정리", "opt_selectable"),
    )
    labels: list[str] = []
    if options is None:
        return labels
    option_attrs = {
        "opt_auto": "auto_cleanup",
        "opt_space_recovery": "space_recovery",
        "opt_programs": "programs",
        "opt_disk": "disk",
        "opt_disk_health": "disk_health",
        "opt_disk_fragmentation": "disk_fragmentation_analysis",
        "opt_security_scan": "security_scan",
        "opt_performance_test": "performance_test",
        "opt_system_diagnostics": "system_diagnostics",
        "opt_file_analysis": "file_analysis",
        "opt_selectable": "selectable",
    }
    for label, ui_attr in mapping:
        option_attr = option_attrs[ui_attr]
        if bool(getattr(options, option_attr, False)):
            labels.append(label)
    return labels


def _record_persistent_activity(app, interrupted: bool) -> None:
    try:
        options = getattr(app, "current_workflow_options", None)
        selected_drives = tuple(getattr(options, "disk_health_drives", ()) or ())
        if closing(app):
            return
        failed = bool(getattr(getattr(app, "workflow", None), "had_fatal_error", False))
        created = record_activity_run(
            status="failed" if failed else "cancelled" if interrupted else "completed",
            enabled_features=_enabled_feature_labels(options),
            selected_drives=selected_drives,
            records=list(getattr(app, "last_records", []) or []),
            file_analysis=getattr(app, "last_file_analysis", None),
            security_scan=getattr(app, "last_security_scan", None),
            system_diagnostics=getattr(app, "last_system_diagnostics", None),
            storage_diagnostics=getattr(app, "last_storage_diagnostics", None),
        )
        app.logger.log(f"최근 작업 요약 이력 저장: {created}", "INFO")
    except Exception as exc:
        app.logger.log(f"최근 작업 요약 이력 저장 실패: {exc}", "WARN")


def stop_workflow(app) -> None:
    for task in registry(app).active():
        if task.exclusive and task.cancel is not None:
            task.cancel.set()
    cleanup_worker = getattr(app, "drive_cleanup_worker", None)
    if cleanup_worker is not None and cleanup_worker.is_alive():
        app.cancel_token.set()
        app.workflow_status_var.set("드라이브 정리 중지 요청 · 안전한 경계에서 마칩니다")
        app.btn_stop.configure(state="disabled")
        return
    if getattr(app, "defender_scan_running", False):
        token = getattr(app, "defender_cancel_token", None)
        if token is not None:
            token.set()
            app.logger.log("사용자에 의해 Defender 빠른 검사 중지 요청", "WARN")
            app.workflow_status_var.set("Defender 중지 요청 · Windows 보안 도구가 종료되는 중")
            app.btn_stop.configure(state="disabled")
        return
    if app.worker and app.worker.is_alive():
        app.cancel_token.set()
        app.logger.log("사용자에 의해 작업 중지 요청", "WARN")
        app.workflow_status_var.set("중지 요청 · 현재 안전한 경계에서 작업을 마칩니다")
        app.btn_stop.configure(state="disabled")
        set_progress_style(app.search_progress, "warn")
        set_progress_style(app.delete_progress, "warn")



def _finish_dashboard_progress(app, phase: str, state: str, *, keep_value: bool) -> None:
    bar = getattr(app, "dashboard_workflow_progress", None)
    if bar is None:
        return
    if not keep_value:
        bar["value"] = 100.0
    title = getattr(app, "dashboard_progress_title_var", None)
    phase_var = getattr(app, "dashboard_progress_phase_var", None)
    percent = getattr(app, "dashboard_progress_percent_var", None)
    if title is not None:
        title.set("작업 진행률")
    if phase_var is not None:
        phase_var.set(phase)
    if percent is not None:
        percent.set(f"{float(bar['value']):.0f}%")
    set_progress_style(bar, state)

def on_workflow_done(app, interrupted: bool) -> None:
    if not getattr(app, "workflow_running", True):
        return
    try:
        now = time.monotonic()
        if app.search_started_at and app.search_finished_at is None:
            app.search_finished_at = now
        if app.delete_started_at and app.delete_finished_at is None:
            app.delete_finished_at = now
        app.btn_start.configure(state="normal")
        focus_analyze = getattr(app, "dashboard_focus_analyze_button", None)
        if focus_analyze is not None:
            focus_analyze.configure(state="normal")
        if getattr(app, "dashboard_right_start", None) is not None:
            app.dashboard_right_start.configure(state="normal", text="선택 항목 정리 시작")
        app.btn_stop.configure(state="disabled")
        if app.workflow:
            app.last_records = list(app.workflow.last_records)
            app.last_storage_diagnostics = getattr(app.workflow, "last_storage_diagnostics", None)
            app.last_space_recovery = getattr(app.workflow, "last_space_recovery", None)
            app.last_security_scan = getattr(app.workflow, "last_security_scan", None)
            app.last_performance_result = getattr(app.workflow, "last_performance_result", None)
            app.last_system_diagnostics = getattr(app.workflow, "last_system_diagnostics", None)
            app.last_file_analysis = getattr(app.workflow, "last_file_analysis", None)
            app.last_directory_analysis = dict(getattr(app.workflow, "last_directory_analysis", {}) or {})
            app.last_space_delta = getattr(app.workflow, "last_space_delta", None)
            _record_persistent_activity(app, interrupted)
            if getattr(app, "drive_analysis_panel", None) is not None:
                app.drive_analysis_panel.set_results(app.last_storage_diagnostics, app.last_space_recovery)
            app.drive_recommendations = []
            update_drive_recommendation_button(app)
            if hasattr(app, "refresh_dashboard"):
                try:
                    app.refresh_dashboard()
                except Exception:
                    pass
        if closing(app):
            return
        failed = bool(getattr(getattr(app, "workflow", None), "had_fatal_error", False))
        if failed:
            app.workflow_status_var.set("실패 · 작업 요약과 오류 로그를 확인하세요")
            _finish_dashboard_progress(app, "작업 실패", "warn", keep_value=True)
            mb.showerror("작업 오류", "작업 중 오류가 발생했습니다. 작업 요약과 오류 로그를 확인하세요.")
        elif interrupted:
            app.workflow_status_var.set("중지됨 · 삭제 결과 또는 로그 폴더에서 세부 내용을 확인하세요")
            _finish_dashboard_progress(app, "작업 중지됨", "warn", keep_value=True)
            mb.showinfo("작업 중지", "작업이 중지되었습니다.")
        else:
            _finish_dashboard_progress(app, "검사 · 정리 완료", "done", keep_value=False)
            status = "완료 · 삭제 결과와 선택 드라이브 분석을 확인하세요"
            message = "검색/검토 및 선택 삭제 흐름이 완료되었습니다.\n삭제 결과와 선택 드라이브 분석을 확인하세요."
            meaningful = []
            if getattr(app, "last_run_had_disk_health", False):
                status += " · 드라이브 작업 센터 사용 가능"
                message += "\n\n드라이브 분석 결과에서 대용량·중복·오래된 파일 찾기, 상위 사용처, 탐색기 열기, 임시·캐시 정리를 바로 실행할 수 있습니다."
            if any((getattr(app, "last_security_scan", None), getattr(app, "last_system_diagnostics", None), getattr(app, "last_storage_diagnostics", None))):
                status += " · 진단 결과 준비됨"
                message += "\n\n보안·Windows 시스템·저장장치 상세 결과는 실행 기록의 ‘진단 결과’에서 검색·필터·CSV/JSON 내보내기로 확인할 수 있습니다."
            if getattr(app, "last_file_analysis", None) is not None:
                status += " · 파일 분석 결과 준비됨"
                message += "\n\n대용량·중복 파일 분석 결과는 실행 기록의 ‘파일 분석 결과’에서 검색·정렬·CSV 내보내기로 확인할 수 있습니다."
            app.workflow_status_var.set(status)
            if getattr(app, "last_run_had_disk_health", False):
                if mb.askyesno("작업 완료", message + "\n\n지금 드라이브 작업 센터를 열까요?"):
                    app.after(80, lambda: show_drive_recommendations(app))
            else:
                mb.showinfo("작업 완료", message)
            notifications_var = getattr(app, "notifications_var", None)
            if notifications_var is not None and bool(notifications_var.get()):
                try:
                    show_windows_notification(
                        "Sunrise Cleaner 작업 완료",
                        "검색·검토 및 사용자 승인 작업이 완료되었습니다.",
                        getattr(app, "winfo_id", lambda: None)(),
                    )
                except Exception:
                    pass
    finally:
        # UI owns terminal consumption. Do not admit another run before
        # its results/history/status and modal completion have been handled.
        app.workflow_running = False
        app.workflow = None
        app.worker = None
        registry(app).finish(vars(app).pop("_workflow_task", None))


def close_app(app) -> None:
    if closing(app):
        return
    if operation_running(app) and not mb.askyesno(
        "종료 확인", "작업을 중지 요청하고 안전하게 종료될 때까지 기다립니다. 종료하시겠습니까?", parent=app,
    ):
        return
    request_shutdown(app)
