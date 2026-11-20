from __future__ import annotations

from system_optimizer.core.workflow_profiles import PROFILES

_OPTION_ATTRS = {
    "auto": "opt_auto",
    "space_recovery": "opt_space_recovery",
    "selectable": "opt_selectable",
    "programs": "opt_programs",
    "disk": "opt_disk",
    "disk_health": "opt_disk_health",
    "disk_fragmentation": "opt_disk_fragmentation",
    "security_scan": "opt_security_scan",
    "performance_test": "opt_performance_test",
    "system_diagnostics": "opt_system_diagnostics",
    "file_analysis": "opt_file_analysis",
}


def apply_selected_profile(app, *_args) -> None:  # type: ignore[no-untyped-def]
    name = app.profile_var.get()
    profile = PROFILES.get(name)
    if profile is None:
        app.profile_description_var.set("")
        return
    app._applying_profile = True
    try:
        for key, value in profile.values.items():
            getattr(app, _OPTION_ATTRS[key]).set(bool(value))
        app.profile_description_var.set("")
    finally:
        app._applying_profile = False


def mark_custom_profile(app, *_args) -> None:  # type: ignore[no-untyped-def]
    if getattr(app, "_applying_profile", False):
        return
    if app.profile_var.get() != "사용자 지정":
        app.profile_var.set("사용자 지정")
        app.profile_description_var.set("")


def bind_profile_controls(app) -> None:
    app.profile_var.trace_add("write", lambda *_args: apply_selected_profile(app))
    for attr in _OPTION_ATTRS.values():
        getattr(app, attr).trace_add("write", lambda *_args: mark_custom_profile(app))
