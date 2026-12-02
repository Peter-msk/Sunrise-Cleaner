from __future__ import annotations

import sys
import traceback
import json
import os
import threading
import time
import tkinter.messagebox as mb
from pathlib import Path
from datetime import datetime

from system_optimizer.config import APP_DISPLAY_NAME, APP_VERSION, SOURCE_REVISION, RUST_PORT_CHECKPOINT
from system_optimizer.ui.main_window import ModernApp
from system_optimizer.ui.accessibility import enable_windows_dpi_awareness
from system_optimizer.utils.platform import is_windows, show_fatal_error
from system_optimizer.utils.paths import write_crash_log
from system_optimizer.core.self_update import (
    cleanup_stale_update_artifacts,
    cleanup_temp_update_arg,
    run_self_update_mode,
)
from system_optimizer.utils.notifications import show_windows_notification


SMOKE_TEST_ARG = "--sunrise-smoke-test"
HASH_BACKEND_SMOKE_ARG = "--sunrise-hash-backend"
HASH_BACKEND_REPORT_ARG = "--sunrise-hash-report"
UI_SMOKE_TEST_ARG = "--sunrise-ui-smoke-test"
UI_SMOKE_REPORT_ARG = "--sunrise-ui-smoke-report"
DRIVE_UI_SMOKE_TEST_ARG = "--sunrise-drive-ui-smoke"
DRIVE_UI_SMOKE_REPORT_ARG = "--sunrise-drive-ui-smoke-report"
SCHEDULED_REVIEW_ARG = "--sunrise-scheduled-review"
UI_SMOKE_ARGS = frozenset({UI_SMOKE_TEST_ARG, DRIVE_UI_SMOKE_TEST_ARG})
UI_SMOKE_PUMP_MS = 450
UI_SMOKE_INTERNAL_WATCHDOG_SECONDS = 20.0


def _run_headless_smoke() -> int:
    import json

    from system_optimizer import __version__
    from system_optimizer.config import APP_EXE_NAME, OFFICIAL_RELEASE_EXE_NAME
    from system_optimizer.core.notice_monitor import parse_notice_document
    from system_optimizer.core.update import _validate_manifest, parse_version
    from system_optimizer.utils.resources import resource_path

    if __version__ != APP_VERSION:
        raise RuntimeError(f"version mismatch: {__version__} != {APP_VERSION}")
    if APP_EXE_NAME != "Sunrise_cleaner" or OFFICIAL_RELEASE_EXE_NAME != "Sunrise_cleaner.exe":
        raise RuntimeError("official executable naming contract mismatch")

    latest_path = resource_path("latest.json")
    notice_path = resource_path("notice.txt")
    with open(latest_path, "r", encoding="utf-8-sig") as stream:
        manifest = _validate_manifest(json.load(stream))
    published_version = str(manifest.get("version", "")).strip().lstrip("vV")
    if parse_version(published_version) > parse_version(APP_VERSION):
        raise RuntimeError(
            f"embedded latest.json is newer than this build: {published_version} > {APP_VERSION}"
        )
    with open(notice_path, "r", encoding="utf-8-sig", errors="replace") as stream:
        notice = parse_notice_document(stream.read())
    if not notice.applies_to_current_app():
        raise RuntimeError("embedded notice does not apply to Sunrise Cleaner")
    if f"v{published_version}" not in notice.display_text():
        raise RuntimeError(
            f"embedded notice/latest fallback version mismatch: notice != v{published_version}"
        )
    args = sys.argv[1:]
    if HASH_BACKEND_SMOKE_ARG in args:
        if args.count(HASH_BACKEND_SMOKE_ARG) != 1:
            raise ValueError("Repeated hash backend smoke argument")
        index = args.index(HASH_BACKEND_SMOKE_ARG)
        if index + 1 >= len(args):
            raise ValueError("Missing hash backend smoke argument")
        if args.count(HASH_BACKEND_REPORT_ARG) != 1 or args.index(HASH_BACKEND_REPORT_ARG) + 1 >= len(args):
            raise ValueError("Missing or repeated hash backend report argument")
        from system_optimizer.core.hash_smoke import verify_hash_backend, write_hash_smoke_report
        expected = args[index + 1]
        verify_hash_backend(expected)
        write_hash_smoke_report(Path(args[args.index(HASH_BACKEND_REPORT_ARG) + 1]), expected)
    return 0


def _ui_smoke_report_path(args: list[str]) -> str | None:
    if UI_SMOKE_REPORT_ARG not in args:
        return None
    try:
        index = args.index(UI_SMOKE_REPORT_ARG)
        value = str(args[index + 1]).strip()
        return value or None
    except Exception:
        return None


def _write_ui_smoke_stage(path: str | None, stage: str, **fields: object) -> None:
    """Write the current smoke stage while preserving the full stage history.

    R01 overwrote the JSON on every stage, so an internal watchdog timeout
    erased the last successful point and made a Windows-only hang impossible
    to localize.  Keep a compact chronological history and expose the latest
    stage at top level for existing build tooling.
    """
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().isoformat(timespec="milliseconds")
    history: list[dict[str, object]] = []
    try:
        if target.exists():
            previous = json.loads(target.read_text(encoding="utf-8", errors="replace"))
            previous_history = previous.get("history", []) if isinstance(previous, dict) else []
            if isinstance(previous_history, list):
                history = [item for item in previous_history if isinstance(item, dict)][-24:]
            elif isinstance(previous, dict) and previous.get("stage"):
                history = [{
                    "stage": str(previous.get("stage")),
                    "timestamp": str(previous.get("timestamp", "")),
                }]
    except Exception:
        history = []

    event: dict[str, object] = {
        "stage": stage,
        "timestamp": timestamp,
    }
    event.update(fields)
    history.append(event)
    payload: dict[str, object] = {
        "stage": stage,
        "timestamp": timestamp,
        "pid": os.getpid(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "history": history[-25:],
        "version": APP_VERSION,
        "source_revision": SOURCE_REVISION,
        "checkpoint": RUST_PORT_CHECKPOINT,
    }
    payload.update(fields)
    try:
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def _run_ui_smoke(report_path: str | None = None) -> int:
    """Bounded production-UI startup smoke without a long-lived Tk mainloop.

    Windows R01 showed that ``mainloop()`` plus an ``after()`` self-close can
    stall even though the exact same ModernApp successfully survives explicit
    ``update_idletasks()/update()`` in the minimum-size UI contract.  The
    startup gate only needs to prove construction, realization, event pumping,
    and clean destruction; it must not depend on a timer being serviced by the
    same event loop it is testing.

    A daemon watchdog remains as a hard fail-safe.  The finite pump loop makes
    the test deterministic on Windows and onefile builds while still executing
    Configure/idle/queue callbacks on the real production widget tree.
    """
    app: ModernApp | None = None
    callback_errors: list[str] = []
    finished = threading.Event()

    def watchdog() -> None:
        if finished.wait(UI_SMOKE_INTERNAL_WATCHDOG_SECONDS):
            return
        _write_ui_smoke_stage(
            report_path,
            "internal_watchdog_timeout",
            timeout_seconds=UI_SMOKE_INTERNAL_WATCHDOG_SECONDS,
        )
        os._exit(98)

    def report_callback_exception(exc_type, exc_value, exc_traceback) -> None:
        detail = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        callback_errors.append(detail)
        _write_ui_smoke_stage(report_path, "callback_error", error=str(exc_value))

    try:
        _write_ui_smoke_stage(report_path, "python_entry")
        threading.Thread(target=watchdog, name="SunriseUISmokeWatchdog", daemon=True).start()

        enable_windows_dpi_awareness()
        _write_ui_smoke_stage(report_path, "dpi_ready")

        app = ModernApp(start_background_services=False)
        app.report_callback_exception = report_callback_exception
        _write_ui_smoke_stage(
            report_path,
            "constructed",
            requested_geometry=app.geometry(),
        )

        # Realize the production widget tree before entering the bounded pump.
        app.update_idletasks()
        _write_ui_smoke_stage(
            report_path,
            "idle_flushed",
            width=int(app.winfo_width()),
            height=int(app.winfo_height()),
        )

        # Pump a short, finite window.  Sleeping outside Tcl allows scheduled
        # 100 ms queue callbacks and Configure/idle work to become due without
        # making test completion depend on Tk's after() timer to destroy root.
        deadline = time.monotonic() + (UI_SMOKE_PUMP_MS / 1000.0)
        pump_count = 0
        while True:
            app.update()
            pump_count += 1
            if callback_errors:
                raise RuntimeError("UI callback error")
            now = time.monotonic()
            if now >= deadline:
                break
            time.sleep(min(0.04, max(0.0, deadline - now)))

        width = int(app.winfo_width())
        height = int(app.winfo_height())
        if width <= 1 or height <= 1:
            raise RuntimeError(f"UI did not realize: {width}x{height}")
        _write_ui_smoke_stage(
            report_path,
            "ui_pumped",
            width=width,
            height=height,
            pump_count=pump_count,
        )

        app.destroy()
        app = None
        _write_ui_smoke_stage(report_path, "destroyed")

        if callback_errors:
            raise RuntimeError("UI startup callback failed:\n" + "\n".join(callback_errors))
        _write_ui_smoke_stage(report_path, "passed")
        return 0
    except Exception as exc:
        _write_ui_smoke_stage(report_path, "failed", error=str(exc))
        raise
    finally:
        finished.set()
        if app is not None:
            try:
                if app.winfo_exists():
                    app.destroy()
            except Exception:
                pass


def _drive_ui_smoke_scale(args: list[str]) -> str:
    if DRIVE_UI_SMOKE_TEST_ARG not in args:
        return "100%"
    index = args.index(DRIVE_UI_SMOKE_TEST_ARG)
    if index + 1 < len(args) and args[index + 1] in {"100%", "125%", "150%"}:
        return args[index + 1]
    return "100%"


def _drive_ui_smoke_report_path(args: list[str]) -> str | None:
    if DRIVE_UI_SMOKE_REPORT_ARG not in args:
        return None
    index = args.index(DRIVE_UI_SMOKE_REPORT_ARG)
    if index + 1 >= len(args):
        return None
    value = str(args[index + 1]).strip()
    return value or None


def _write_drive_ui_smoke_report(path: str | None, payload: dict) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_drive_ui_smoke(scale: str, report_path: str | None = None) -> int:
    """Validate the packaged production dashboard with a deterministic drive set.

    Source UI contracts use a synthetic five-drive fixture so validation does
    not depend on whichever disks happen to be attached to the build PC.  The
    packaged smoke uses the same deterministic inventory but keeps the target
    machine's real Windows work area/DPI.  This separates data determinism from
    the actual Windows rendering evidence we want from the signed EXE.
    """
    import tkinter as tk
    from types import SimpleNamespace

    import system_optimizer.ui.state as state_module
    from system_optimizer.ui.drive_action_center import DriveActionCenterDialog
    from system_optimizer.ui.layout_task_cards import _drive_checks
    from system_optimizer.ui.progress import apply_search_progress
    from system_optimizer.ui.responsive_layout import apply_responsive_layout
    from system_optimizer.ui.current_ui_contract import PROGRESS_DETAIL_LINES

    enable_windows_dpi_awareness()
    fixed_drives = ("C:", "D:", "F:", "G:", "H:")
    original_list_fixed_drives = state_module.list_fixed_drives
    state_module.list_fixed_drives = lambda: fixed_drives
    try:
        app = ModernApp(start_background_services=False)
    finally:
        state_module.list_fixed_drives = original_list_fixed_drives

    dialog = None
    try:
        app.font_scale_var.set(scale)
        for _ in range(5):
            app.update_idletasks()
            apply_responsive_layout(app)
            app.update_idletasks()
            app.update()
        # Font/DPI changes can alter the production page requirement. Re-run
        # the same production many-drive expansion using the *real* work area.
        app._expand_for_drive_inventory()
        app.update_idletasks()
        app.update()

        errors: list[str] = []

        def descends_from(widget: tk.Widget, ancestor: tk.Widget) -> bool:
            current = widget
            while current is not None:
                if current is ancestor:
                    return True
                current = getattr(current, "master", None)
            return False

        # Current Home ownership/first-paint contract on the packaged EXE.
        app.show_dashboard_tab("home")
        app.update_idletasks()
        app.update()
        if not descends_from(app.dashboard_right_start, app.home_quick_card):
            errors.append("home-primary-owner")
        if descends_from(app.dashboard_right_start, app.dashboard_detail_shell):
            errors.append("detail-primary-owner")
        if not app.dashboard_right_start.winfo_ismapped():
            errors.append("home-primary-hidden")
        if descends_from(app.dashboard_workflow_progress, app.home_quick_card):
            errors.append("workflow-progress-owned-by-home")
        if not descends_from(app.dashboard_workflow_progress, app.dashboard_drive_actions_outer):
            errors.append("workflow-progress-not-owned-by-drive-analysis")
        notice_body = str(getattr(app, "home_notice_var", None).get() if getattr(app, "home_notice_var", None) else "")
        if not notice_body or "표시할 공지사항이 없습니다" in notice_body:
            errors.append("packaged-notice-missing")
        if hasattr(app, "home_release_notes_var") or hasattr(app, "home_release_label"):
            errors.append("home-update-board-not-retired")

        # Current Drive page: deterministic five-drive fixture, file-type
        # treemap, and the four active non-service findings without compression.
        app.show_dashboard_tab("drives")
        for _ in range(3):
            app.update_idletasks()
            apply_responsive_layout(app)
            app.update()
        if not app.dashboard_workflow_progress.winfo_ismapped():
            errors.append("drive-progress-not-visible")
        if len(getattr(app, "dashboard_drive_rows", {})) != len(fixed_drives):
            errors.append(f"dashboard-drive-count:{len(getattr(app, 'dashboard_drive_rows', {}))}")
        if not app.dashboard_file_type_canvas.winfo_ismapped():
            errors.append("file-type-treemap-hidden")
        app.update_idletasks()
        if int(getattr(app.dashboard_file_type_canvas, "render_count", 0) or 0) < 1:
            errors.append("file-type-treemap-not-rendered")
        finding_frames = list(getattr(app, "dashboard_finding_frames", ()))
        finding_heights = [int(frame.winfo_height()) for frame in finding_frames]
        if len(finding_frames) != 4:
            errors.append(f"finding-count:{len(finding_frames)}")
        elif min(finding_heights) < 32 or max(finding_heights) - min(finding_heights) > 2:
            errors.append(f"finding-heights:{finding_heights}")
        if finding_frames:
            findings_outer = app.dashboard_findings_outer
            bottom_edge = finding_frames[-1].winfo_rooty() + finding_frames[-1].winfo_height()
            card_edge = findings_outer.winfo_rooty() + findings_outer.winfo_height()
            if bottom_edge > card_edge:
                errors.append(f"finding-overflow:{bottom_edge}>{card_edge}")

        # Preserve long-path/progress wrapping and validate the active practical
        # Drive Action Center rather than the retired admin recommendation UI.
        long_path = (
            r"C:\Users\SunriseUser\AppData\Local\VeryLongVendorName\VeryLongApplicationName"
            r"\Cache\Nested\MoreNested\FinalImportantFileName.cache"
        )
        apply_search_progress(
            app,
            {
                "pct": 55.0,
                "phase": "매우 긴 저장장치 및 응용프로그램 캐시 정밀 검색 작업을 수행하고 있습니다",
                "path": long_path,
                "drive": "드라이브 C:",
                "scan": "후보 125개 / 1.25 GB",
                "state": "run",
            },
        )
        app.update_idletasks()
        if int(app.search_progress_card.detail_label.cget("height")) < PROGRESS_DETAIL_LINES:
            errors.append(f"detail-height<{PROGRESS_DETAIL_LINES}")
        if app.search_path_var.get().count("\n") < PROGRESS_DETAIL_LINES - 1:
            errors.append("long-path-wrap")
        detail_full = str(app.search_progress_card.detail_full_var.get())
        if long_path not in detail_full:
            errors.append("long-path-tooltip-full-text")
        progress_bottom = (
            app.progress_grid.winfo_y()
            + app.search_progress_card.winfo_y()
            + app.search_progress_card.winfo_height()
        )
        if progress_bottom > app.workspace_panel.winfo_height() + 1:
            errors.append("progress-overflow")
        if app.status_bar.winfo_y() + app.status_bar.winfo_height() > app.main_root.winfo_height():
            errors.append("status-overflow")

        fake = SimpleNamespace()
        fake.opt_disk_fragmentation = tk.BooleanVar(master=app, value=False)
        fake.disk_health_drive_vars = {f"{letter}:": tk.BooleanVar(master=app, value=True) for letter in "CDEFGHIJK"}
        holder = tk.Frame(app)
        holder.pack()
        drive_frame = _drive_checks(fake, holder)
        drive_frame.pack()
        app.update_idletasks()
        rows = {int(check.grid_info().get("row", 0)) for check in fake.disk_health_drive_checks}
        if len(rows) < 3:
            errors.append("drive-wrap")
        holder.destroy()

        action_dialog = DriveActionCenterDialog(app)
        dialog = action_dialog.window
        dialog.update_idletasks()
        dialog.update()
        expected_actions = {
            "대용량 파일 찾기",
            "중복 파일 찾기",
            "오래된 대용량 찾기",
            "폴더 선택 분석",
            "상위 사용처 보기",
            "탐색기에서 드라이브 열기",
            "임시·캐시 정리",
            "최근 파일 분석 결과",
        }
        if set(action_dialog.action_buttons) != expected_actions:
            errors.append(f"drive-action-set:{sorted(action_dialog.action_buttons)}")
        if len(action_dialog.action_buttons) != 8:
            errors.append(f"drive-action-count:{len(action_dialog.action_buttons)}")
        if dialog.winfo_width() < 800 or dialog.winfo_height() < 540:
            errors.append("drive-action-geometry")
        dialog_bottom = dialog.winfo_rooty() + dialog.winfo_height()
        for title, button in action_dialog.action_buttons.items():
            button.update_idletasks()
            if not button.winfo_ismapped():
                errors.append(f"drive-action-hidden:{title}")
                continue
            if button.winfo_rooty() + button.winfo_height() > dialog_bottom:
                errors.append(f"drive-action-overflow:{title}")

        payload = {
            "status": "FAIL" if errors else "PASS",
            "version": APP_VERSION,
            "source_revision": SOURCE_REVISION,
            "checkpoint": RUST_PORT_CHECKPOINT,
            "frozen": bool(getattr(sys, "frozen", False)),
            "scale": scale,
            "contract": "CLEANER-v3.7.6-R01-DRIVE-ACTION-CENTER",
            "synthetic_drives": list(fixed_drives),
            "work_area": list(getattr(app, "_screen_envelope", {}).get("work_area", ())),
            "preferred_height": int(getattr(app, "_drive_inventory_preferred_height", 0) or 0),
            "finding_heights": finding_heights,
            "detail_lines": int(app.search_progress_card.detail_label.cget("height")),
            "main_geometry": f"{app.winfo_width()}x{app.winfo_height()}",
            "dialog_geometry": f"{dialog.winfo_width()}x{dialog.winfo_height()}",
            "drive_actions": 8,
            "drive_rows": len(rows),
            "errors": errors,
        }
        _write_drive_ui_smoke_report(report_path, payload)
        if errors:
            return 1
        print(
            f"DRIVE_UI_SMOKE_OK scale={scale} main={app.winfo_width()}x{app.winfo_height()} "
            f"findings={finding_heights} dialog={dialog.winfo_width()}x{dialog.winfo_height()} drive_rows={len(rows)}"
        )
        return 0
    finally:
        if dialog is not None:
            try:
                dialog.destroy()
            except Exception:
                pass
        try:
            app.destroy()
        except Exception:
            pass

def _write_startup_crash(exc: BaseException) -> str:
    content = "\n".join([
        f"{APP_DISPLAY_NAME} v{APP_VERSION} startup crash",
        f"Time: {datetime.now().isoformat(timespec='seconds')}",
        "",
        "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
    ])
    return write_crash_log(content)


def _show_scheduled_review(app) -> None:
    """Open a visible, user-approved review reminder from Task Scheduler."""
    app.workflow_status_var.set("예약 검토 도착 · 작업을 확인한 뒤 직접 검색·승인하세요")
    notifications_var = getattr(app, "notifications_var", None)
    notifications_enabled = notifications_var is not None and bool(notifications_var.get())
    if notifications_enabled:
        try:
            show_windows_notification(
                "Sunrise Cleaner 예약 검토",
                "예약된 검토 시간입니다. 자동 삭제 없이 사용자가 직접 승인합니다.",
                getattr(app, "winfo_id", lambda: None)(),
            )
        except Exception:
            pass
    try:
        mb.showinfo(
            "예약 검토",
            "예약된 검토 시간입니다.\n\n읽기 전용 저장장치·보안 진단을 시작합니다. 자동 삭제는 수행되지 않습니다.",
            parent=app,
        )
    except Exception:
        pass
    # A scheduled session performs bounded read-only diagnostics after the
    # reminder is dismissed. It never enters the candidate-delete dialog or
    # invokes the quarantine/restore path automatically.
    app.after(120, lambda: _start_scheduled_review(app) if app.winfo_exists() else None)


def _start_scheduled_review(app) -> None:
    app.opt_auto.set(False)
    app.opt_space_recovery.set(False)
    app.opt_programs.set(False)
    app.opt_disk.set(False)
    app.opt_disk_health.set(True)
    app.opt_disk_fragmentation.set(False)
    app.opt_security_scan.set(True)
    app.opt_performance_test.set(False)
    app.opt_system_diagnostics.set(True)
    app.opt_file_analysis.set(False)
    app.opt_selectable.set(False)
    app.opt_print_queue.set(False)
    app.opt_update_residue.set(False)
    app.start_workflow()


def main() -> int:
    try:
        update_mode_rc = run_self_update_mode(sys.argv[1:])
        if update_mode_rc is not None:
            return int(update_mode_rc)

        if SMOKE_TEST_ARG in sys.argv[1:]:
            return _run_headless_smoke()
        if UI_SMOKE_TEST_ARG in sys.argv[1:]:
            return _run_ui_smoke(_ui_smoke_report_path(sys.argv[1:]))
        if DRIVE_UI_SMOKE_TEST_ARG in sys.argv[1:]:
            return _run_drive_ui_smoke(
                _drive_ui_smoke_scale(sys.argv[1:]),
                _drive_ui_smoke_report_path(sys.argv[1:]),
            )

        if not is_windows():
            show_fatal_error(APP_DISPLAY_NAME, "Sunrise Cleaner는 Windows 전용 프로그램입니다.")
            return 1

        # v3.7.7 group-managed path contract. Migrate legacy user data before
        # any logger/settings owner can create a fresh tree, then place a
        # downloaded onefile EXE below LocalAppData\Programs\Sunrise Group\
        # Sunrise Cleaner and relaunch the managed copy.
        from system_optimizer.utils.path_migration import migrate_legacy_user_data
        migrate_legacy_user_data()
        from system_optimizer.utils.managed_install import ensure_managed_runtime_location
        managed = ensure_managed_runtime_location(sys.argv[1:])
        if managed.relaunched:
            return 0

        enable_windows_dpi_awareness()
        app = ModernApp(start_background_services=False)
        # The production widget tree must be healthy before previous-update
        # cleanup, but normal application entry stays hidden until Sunrise
        # Control and the startup update gate are resolved.
        app.withdraw()
        app.update_idletasks()
        app.update()
        cleanup_temp_update_arg(sys.argv[1:])
        cleanup_stale_update_artifacts()

        from system_optimizer.ui.control_controller import start_startup_control
        ready_callback = None
        if SCHEDULED_REVIEW_ARG in sys.argv[1:]:
            ready_callback = lambda: _show_scheduled_review(app)
        start_startup_control(app, ready_callback=ready_callback)
        app.mainloop()
        return 0
    except SystemExit:
        raise
    except Exception as exc:
        # Packaged UI smoke is intentionally non-interactive.  A modal error
        # dialog would keep a windowed EXE alive until build_release.py times
        # out with 124, hiding the real startup exception from the build log.
        if SMOKE_TEST_ARG in sys.argv[1:] or any(argument in sys.argv[1:] for argument in UI_SMOKE_ARGS):
            try:
                crash_path = _write_startup_crash(exc)
                smoke_kind = "headless" if SMOKE_TEST_ARG in sys.argv[1:] else "UI"
                print(
                    f"[ERROR] {smoke_kind} startup smoke failed: {exc}; log={crash_path}",
                    file=sys.stderr,
                    flush=True,
                )
            except Exception:
                smoke_kind = "headless" if SMOKE_TEST_ARG in sys.argv[1:] else "UI"
                print(f"[ERROR] {smoke_kind} startup smoke failed: {exc}", file=sys.stderr, flush=True)
            return 1
        try:
            crash_path = _write_startup_crash(exc)
            show_fatal_error(
                f"{APP_DISPLAY_NAME} 시작 중 오류",
                f"실행 중 오류가 발생했습니다.\n\n오류: {exc}\n\n로그: {crash_path}",
            )
        except Exception:
            show_fatal_error(f"{APP_DISPLAY_NAME} 시작 중 오류", str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
