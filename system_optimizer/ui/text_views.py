from __future__ import annotations

from system_optimizer.config import COLORS
from system_optimizer.ui.diagnostic_dashboard import extract_top_issue


def append_log(app, text: str) -> None:
    """Main window no longer owns a live-log Text widget in v3.6.0.

    ``Logger`` already persists the complete session log. Keep this adapter for
    compatibility with existing queue paths without reintroducing hidden Tk
    widgets or duplicate log storage.
    """
    return


def append_log_batch(app, lines: list[str]) -> None:
    return


def set_summary(app, text: str) -> None:
    app.summary_text_cache = text
    issue_text, issue_state = extract_top_issue(text)
    app.issue_summary_var.set(issue_text)
    banner = getattr(app, "issue_banner", None)
    if banner is not None:
        color = {
            "critical": COLORS.get("warning", "#D9480F"),
            "warning": COLORS.get("accent_dark", "#EA580C"),
            "observe": COLORS.get("accent", "#F59E0B"),
            "normal": COLORS.get("header", "#0F5FA8"),
        }.get(issue_state, COLORS.get("header", "#0F5FA8"))
        try:
            banner.configure(fg=color)
        except Exception:
            pass
