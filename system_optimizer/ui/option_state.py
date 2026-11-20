from __future__ import annotations

from collections.abc import Iterable


def selected_health_drives(app) -> tuple[str, ...]:
    return tuple(
        drive
        for drive, variable in getattr(app, "disk_health_drive_vars", {}).items()
        if bool(variable.get())
    )


def enabled_option_count(app) -> int:
    variables: Iterable[object] = (
        app.opt_auto,
        app.opt_space_recovery,
        app.opt_selectable,
        app.opt_programs,
        app.opt_disk,
        app.opt_disk_health,
        app.opt_system_diagnostics,
        app.opt_file_analysis,
        app.opt_print_queue,
        app.opt_update_residue,
        app.opt_security_scan,
        app.opt_performance_test,
    )
    return sum(int(bool(variable.get())) for variable in variables)


def update_option_summary(app, *_args) -> None:  # type: ignore[no-untyped-def]
    pending_id = getattr(app, "_option_summary_after_id", None)
    if pending_id is not None:
        try:
            app.after_cancel(pending_id)
        except Exception:
            pass
        app._option_summary_after_id = None
    count = enabled_option_count(app)
    drives = selected_health_drives(app)
    drive_text = ", ".join(drives) if drives else "드라이브 미선택"
    text = f"선택 작업 {count}개 · 진단 {drive_text} · 삭제는 승인 항목만 수행"
    if app.selection_summary_var.get() != text:
        app.selection_summary_var.set(text)


def schedule_option_summary(app, *_args) -> None:  # type: ignore[no-untyped-def]
    """Coalesce a burst of variable writes into one idle refresh."""
    if getattr(app, "_option_summary_after_id", None) is not None:
        return
    try:
        app._option_summary_after_id = app.after_idle(lambda: update_option_summary(app))
    except Exception:
        update_option_summary(app)


def bind_option_summary(app) -> None:
    variables = [
        app.opt_auto,
        app.opt_space_recovery,
        app.opt_selectable,
        app.opt_programs,
        app.opt_disk,
        app.opt_disk_health,
        app.opt_disk_fragmentation,
        app.opt_security_scan,
        app.opt_performance_test,
        app.opt_system_diagnostics,
        app.opt_file_analysis,
        app.opt_print_queue,
        app.opt_update_residue,
        *getattr(app, "disk_health_drive_vars", {}).values(),
    ]
    for variable in variables:
        variable.trace_add("write", lambda *_args, _app=app: schedule_option_summary(_app))
    update_option_summary(app)
