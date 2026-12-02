from __future__ import annotations

import queue
import time
import tkinter as tk
import tkinter.messagebox as mb

from system_optimizer.ui.dialogs import show_text_window
from system_optimizer.ui.task_lifecycle import closing, registry
from system_optimizer.ui.progress import apply_delete_progress, apply_search_progress, take_latest_progress
from system_optimizer.ui.text_views import append_log_batch
from system_optimizer.ui.update_controller import handle_notice_display_error, handle_notice_display_result, handle_notice_monitor_error, handle_notice_monitor_result, handle_self_update_download_result, handle_self_update_error, handle_update_error, handle_update_result
from system_optimizer.ui.security_actions import handle_defender_scan_error, handle_defender_scan_progress, handle_defender_scan_result
from system_optimizer.ui.drive_cleanup_actions import handle_drive_cleanup_error, handle_drive_cleanup_result
from system_optimizer.ui.control_controller import finish_startup_update_check, handle_control_error, handle_control_result

# v2.7.3~v2.7.4: UI queue를 한 번에 끝까지 비우면 대량 삭제 로그/진행률이 몰릴 때
# Tk 이벤트 루프가 오래 묶여 Windows가 "응답 없음"으로 표시할 수 있다.
# 짧은 시간 예산 안에서만 처리하고, 진행률은 최신 값만 반영한다.
# v2.7.4에서는 로그 축약 정책과 함께 batch 크기도 낮춰 Text 위젯 부담을 줄인다.
_QUEUE_DRAIN_TIME_BUDGET_SECONDS = 0.030
_QUEUE_DRAIN_MAX_MESSAGES = 120
_LOG_BATCH_MAX_LINES = 40
_IDLE_POLL_MS = 100
_BUSY_POLL_MS = 20


def _flush_deferred(app, log_lines: list[str], latest_summary: str | None, latest_search: dict | None, latest_delete: dict | None) -> None:
    if log_lines:
        append_log_batch(app, log_lines)
        log_lines.clear()
    if latest_summary is not None:
        app._set_summary(latest_summary)
    if latest_search is not None:
        apply_search_progress(app, latest_search)
    if latest_delete is not None:
        apply_delete_progress(app, latest_delete)


def poll_queue(app) -> None:
    start = time.monotonic()
    processed = 0
    latest_search: dict | None = None
    latest_delete: dict | None = None
    latest_summary: str | None = None
    log_lines: list[str] = []

    try:
        while processed < _QUEUE_DRAIN_MAX_MESSAGES and (time.monotonic() - start) < _QUEUE_DRAIN_TIME_BUDGET_SECONDS:
            kind, payload = app.ui_queue.get_nowait()
            processed += 1
            if closing(app) and kind in {"show_deleted", "update_result", "update_error", "control_result", "control_error", "startup_update_gate_result", "notice_monitor_result", "notice_monitor_error", "notice_display_result", "notice_display_error", "self_update_download_result", "self_update_error"}:
                if kind in {"update_result", "update_error"}:
                    registry(app).finish(vars(app).pop("_manual_update_task", None))
                elif kind in {"notice_display_result", "notice_display_error"}:
                    registry(app).finish(vars(app).pop("_notice_display_task", None))
                continue
            if kind == "managed_callback":
                callback, args, producer = payload
                if producer is not None and producer.is_alive():
                    app.ui_queue.put((kind, payload))
                    break
                try:
                    callback(*args)
                except Exception as exc:
                    app.logger.log(f"작업 결과 반영 오류: {exc}", "ERROR")
                continue

            if kind == "log":
                log_lines.append(str(payload))
                if len(log_lines) >= _LOG_BATCH_MAX_LINES:
                    append_log_batch(app, log_lines)
                    log_lines.clear()
            elif kind == "summary":
                latest_summary = str(payload)
            elif kind == "search_progress":
                latest_search = take_latest_progress(app, "search_progress", payload)
            elif kind == "delete_progress":
                latest_delete = take_latest_progress(app, "delete_progress", payload)
            elif kind == "ask_select":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                app._handle_select_request(payload)
            elif kind == "done":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                app._on_workflow_done(bool(payload))
            elif kind == "show_deleted":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                show_text_window(app, "삭제 결과 목록", str(payload))
            elif kind == "update_result":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_update_result(app, payload)
            elif kind == "update_error":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_update_error(app, str(payload))
            elif kind == "control_result":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_control_result(app, payload)
            elif kind == "control_error":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_control_error(app, str(payload))
            elif kind == "startup_update_gate_result":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                data = payload if isinstance(payload, dict) else {}
                finish_startup_update_check(
                    app,
                    update_available=bool(data.get("update_available", False)),
                    error=str(data.get("error", "") or ""),
                )
            elif kind == "notice_monitor_result":
                handle_notice_monitor_result(app, payload)
            elif kind == "notice_monitor_error":
                handle_notice_monitor_error(app, str(payload))
            elif kind == "notice_display_result":
                handle_notice_display_result(app, payload)
            elif kind == "notice_display_error":
                handle_notice_display_error(app, str(payload))
            elif kind == "self_update_download_result":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_self_update_download_result(app, payload)
            elif kind == "self_update_error":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_self_update_error(app, str(payload))
            elif kind == "defender_scan_progress":
                handle_defender_scan_progress(app, payload)
            elif kind == "defender_scan_result":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_defender_scan_result(app, payload)
            elif kind == "drive_cleanup_result":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_drive_cleanup_result(app, payload)
            elif kind == "drive_cleanup_error":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_drive_cleanup_error(app, str(payload))
            elif kind == "defender_scan_error":
                _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
                latest_summary = None
                latest_search = None
                latest_delete = None
                handle_defender_scan_error(app, str(payload))
    except queue.Empty:
        pass
    except tk.TclError:
        if not closing(app):
            return
    except Exception as exc:
        app.logger.log(f"UI 이벤트 처리 오류: {exc}", "ERROR")

    try:
        _flush_deferred(app, log_lines, latest_summary, latest_search, latest_delete)
    except tk.TclError:
        return

    if app.winfo_exists():
        # 아직 큐가 남아 있으면 짧은 간격으로 이어서 처리하되, 한 번의 poll은 짧게 끝내
        # 버튼 클릭/창 이동/닫기 등 기본 UI 이벤트가 끼어들 틈을 보장한다.
        next_delay = _BUSY_POLL_MS if not app.ui_queue.empty() else _IDLE_POLL_MS
        app.after(next_delay, app._poll_queue)
