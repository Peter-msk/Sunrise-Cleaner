from __future__ import annotations

import queue
import threading
import os
import tkinter as tk

from system_optimizer.core.disk_health import list_fixed_drives, normalize_drive
from typing import Optional

from system_optimizer.core.workflow import WorkflowManager
from system_optimizer.models import DeleteRecord
from system_optimizer.utils.logger import Logger
from system_optimizer.core.settings_store import load_settings
from system_optimizer.ui.localization import normalize_language


from system_optimizer.ui.task_lifecycle import registry, closing


def operation_running(app) -> bool:
    return closing(app) or bool(vars(app).get("_mandatory_gate_pending", False)) or actual_operation_running(app)


def actual_operation_running(app) -> bool:
    """Main operation remains busy until its terminal UI event is consumed."""
    return registry(app).busy() or any(bool(getattr(app, name, False)) for name in (
        "workflow_running", "drive_cleanup_running", "defender_scan_running",
    )) or any(worker is not None and worker.is_alive() for worker in (
        getattr(app, "worker", None), getattr(app, "drive_cleanup_worker", None),
    ))


def ensure_operation_idle(app, parent=None) -> bool:
    if closing(app):
        return False
    if not operation_running(app):
        return True
    from tkinter import messagebox
    messagebox.showinfo("작업 실행 중", "현재 작업이 안전하게 끝난 뒤 다시 실행하세요.", parent=parent or app)
    return False


def initialize_app_state(app) -> None:
    registry(app)
    saved_settings = load_settings()
    app.ui_queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
    app.logger = Logger(app.ui_queue)
    app.cancel_token = threading.Event()
    app.worker: Optional[threading.Thread] = None
    app.workflow: Optional[WorkflowManager] = None
    app.workflow_running = False
    app.last_records: list[DeleteRecord] = []
    app.run_mode_var = tk.StringVar(value="기본 실행")
    app.selection_summary_var = tk.StringVar(value="선택 작업 계산 중")
    # v3.7.0 dashboard summary state. These are presentation-only mirrors of
    # existing workflow/drive state and do not create a second domain source.
    app.dashboard_reclaim_var = tk.StringVar(value="분석 전")
    app.dashboard_reclaim_detail_var = tk.StringVar(value="검색·검토 후 계산")
    app.dashboard_system_status_var = tk.StringVar(value="양호")
    app.dashboard_system_detail_var = tk.StringVar(value="추가 정리 권장")
    app.dashboard_drive_count_var = tk.StringVar(value="0 개")
    app.dashboard_drive_detail_var = tk.StringVar(value="드라이브 미선택")
    app.dashboard_recent_var = tk.StringVar(value="기록 없음")
    app.dashboard_recent_detail_var = tk.StringVar(value="최근 정리 기록")
    app.workflow_status_var = tk.StringVar(value="대기 · 작업 선택 후 시작하세요")
    app.update_status_var = tk.StringVar(value="공지·업데이트 자동 확인 준비")
    app.runtime_update_status_var = tk.StringVar(value="공지·업데이트 자동 확인 준비")
    app.issue_summary_var = tk.StringVar(value="")
    app.profile_var = tk.StringVar(value=str(saved_settings.get("profile", "사용자 지정")))
    app.profile_description_var = tk.StringVar(value="")
    app.font_scale_var = tk.StringVar(value=str(saved_settings.get("font_scale", "100%")))
    app.language_var = tk.StringVar(value=normalize_language(str(saved_settings.get("language", "ko"))))
    app.notifications_var = tk.BooleanVar(value=bool(saved_settings.get("notifications", True)))
    app.saved_settings = saved_settings
    app.accessibility_status_var = tk.StringVar(value="배율 100% · 단축키 준비")
    app._applying_profile = False
    app._option_summary_after_id = None

    app.drive_recommendations = []
    app.last_storage_diagnostics = None
    app.last_space_recovery = None
    app.last_security_scan = None
    app.last_performance_result = None
    app.last_system_diagnostics = None
    app.last_file_analysis = None
    app.last_directory_analysis = {}
    app.last_space_delta = None
    app.last_run_had_disk_health = False
    app.current_workflow_options = None
    app.drive_cleanup_worker = None
    app.drive_cleanup_running = False
    app.defender_scan_running = False
    app.defender_cancel_token = None

    app.opt_auto = tk.BooleanVar(value=True)
    app.opt_space_recovery = tk.BooleanVar(value=False)
    app.opt_programs = tk.BooleanVar(value=True)
    app.opt_disk = tk.BooleanVar(value=True)
    app.opt_disk_health = tk.BooleanVar(value=True)
    app.opt_disk_fragmentation = tk.BooleanVar(value=False)
    app.opt_security_scan = tk.BooleanVar(value=True)
    app.opt_performance_test = tk.BooleanVar(value=False)
    app.opt_system_diagnostics = tk.BooleanVar(value=False)
    app.opt_file_analysis = tk.BooleanVar(value=False)
    app.opt_print_queue = tk.BooleanVar(value=False)
    app.opt_update_residue = tk.BooleanVar(value=False)
    # 드라이브 건강진단 대상은 사용자가 명시적으로 선택한다. 최초 실행에서는 모두 해제 상태다.
    # 비Windows/열거 실패 시에도 암묵적 시스템 드라이브 선택을 만들지 않는다.
    _system_drive = normalize_drive(os.environ.get("SystemDrive", "C:"))
    app.disk_health_drive_vars = {}
    for _drive in (list_fixed_drives() or (_system_drive,)):
        app.disk_health_drive_vars[_drive] = tk.BooleanVar(value=False)
    _dashboard_drives = tuple(app.disk_health_drive_vars.keys())
    app.dashboard_focus_drive_var = tk.StringVar(value=(_dashboard_drives[0] if _dashboard_drives else _system_drive))
    app.opt_selectable = tk.BooleanVar(value=True)

    saved_options = saved_settings.get("options", {}) if isinstance(saved_settings.get("options", {}), dict) else {}
    for _key, _attr in {
        "auto": "opt_auto",
        "space_recovery": "opt_space_recovery",
        "programs": "opt_programs",
        "disk": "opt_disk",
        "disk_health": "opt_disk_health",
        "disk_fragmentation": "opt_disk_fragmentation",
        "security_scan": "opt_security_scan",
        "performance_test": "opt_performance_test",
        "system_diagnostics": "opt_system_diagnostics",
        "file_analysis": "opt_file_analysis",
        "selectable": "opt_selectable",
        "print_queue": "opt_print_queue",
        "update_residue": "opt_update_residue",
    }.items():
        if _key in saved_options:
            getattr(app, _attr).set(bool(saved_options[_key]))
    # These options run under the current user token. Windows may deny an
    # individual operation; the app never requests elevation.
    # v3.6.0: drive analysis/cleanup is session-explicit. Even when older
    # settings contain selected_drives, startup keeps every drive unchecked so
    # the lower analysis workspace cannot appear or become actionable without
    # a fresh user selection in the current session.

    app.search_phase_var = tk.StringVar(value="대기 · 작업 선택 후 검색·검토를 시작하세요")
    app.search_percent_var = tk.StringVar(value="0.0%")
    app.search_path_var = tk.StringVar(value="현재 위치: -")
    app.drive_var = tk.StringVar(value="-")
    app.scan_var = tk.StringVar(value="-")
    app.search_metric_task_var = tk.StringVar(value="대기")
    app.search_metric_items_var = tk.StringVar(value="0개")
    app.search_metric_size_var = tk.StringVar(value="-")
    app.search_metric_elapsed_var = tk.StringVar(value="00:00:00")

    app.delete_phase_var = tk.StringVar(value="대기 · 검색 완료 후 사용자가 승인한 항목만 삭제합니다")
    app.delete_percent_var = tk.StringVar(value="0.0%")
    app.delete_path_var = tk.StringVar(value="검색·검토 완료 후 항목 검토 및 승인 대기")
    app.delete_count_var = tk.StringVar(value="-")
    app.delete_metric_pending_var = tk.StringVar(value="0개")
    app.delete_metric_size_var = tk.StringVar(value="선택 후 계산")
    app.delete_metric_processed_var = tk.StringVar(value="0 / 0")
    app.delete_metric_elapsed_var = tk.StringVar(value="00:00:00")

    app.search_started_at = None
    app.search_finished_at = None
    app.delete_started_at = None
    app.delete_finished_at = None

    app.summary_text_cache = (
        "작업을 시작하려면 [선택 항목 정리 시작]을 클릭하세요.\n"
        "모든 검사 항목은 일반 실행에서 선택할 수 있으며, 실제 실행 직전 안전정책과 Windows 권한을 다시 확인합니다.\n"
    )
