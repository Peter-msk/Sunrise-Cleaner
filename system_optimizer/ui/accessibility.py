from __future__ import annotations

import os


FONT_SCALE_VALUES = ("100%", "125%", "150%")


def enable_windows_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        try:
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        return


def apply_font_scale(app, *_args) -> None:  # type: ignore[no-untyped-def]
    raw = str(app.font_scale_var.get()).strip().rstrip("%")
    try:
        factor = max(1.0, min(float(raw) / 100.0, 1.5))
    except ValueError:
        factor = 1.0
    base = float(getattr(app, "_base_tk_scaling", app.tk.call("tk", "scaling")))
    target_scaling = base * factor
    current_scaling = float(app.tk.call("tk", "scaling"))
    if abs(current_scaling - target_scaling) > 0.001:
        app.tk.call("tk", "scaling", target_scaling)
    app.accessibility_status_var.set(f"배율 {int(factor * 100)}% · Ctrl+Enter 실행 / Esc 중지 / Ctrl+S 저장")


def configure_accessibility(app) -> None:
    if getattr(app, "_accessibility_configured", False):
        return
    app._base_tk_scaling = float(app.tk.call("tk", "scaling"))
    app.bind_all("<Control-Return>", lambda _event: app.start_workflow())
    app.bind_all("<Escape>", lambda _event: app.stop_workflow())
    app.bind_all("<Control-s>", lambda _event: app.save_report())
    app.bind_all("<F1>", lambda _event: app.show_usage_guide())
    app.font_scale_var.trace_add("write", lambda *_args: apply_font_scale(app))
    app._accessibility_configured = True
    apply_font_scale(app)
