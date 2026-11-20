from __future__ import annotations

import threading
from typing import Any, List

from system_optimizer.models import CleanupCandidate
from system_optimizer.ui.dialogs import SelectableCandidatesDialog


class SelectionResult(list):
    """Backward-compatible list carrying the user's chosen destructive action."""

    def __init__(self, candidates: List[CleanupCandidate], action: str = "cancel") -> None:
        super().__init__(candidates)
        self.action = action


def ask_select(app, candidates: List[CleanupCandidate]) -> SelectionResult:
    if threading.current_thread() is threading.main_thread():
        dialog = SelectableCandidatesDialog(app, candidates)
        app.wait_window(dialog)
        return SelectionResult(dialog.result, dialog.result_action)

    event = threading.Event()
    response: dict[str, Any] = {"result": []}
    app.ui_queue.put(("ask_select", {"candidates": candidates, "event": event, "response": response}))
    while not event.wait(0.1):
        if app.cancel_token.is_set():
            return SelectionResult([], "cancel")
    value = response.get("result", SelectionResult([], "cancel"))
    return value if isinstance(value, SelectionResult) else SelectionResult(list(value or []), "delete")


def handle_select_request(app, payload: object) -> None:
    data = payload if isinstance(payload, dict) else {}
    event = data.get("event")
    response = data.get("response")
    candidates = data.get("candidates", [])
    result: SelectionResult = SelectionResult([], "cancel")
    try:
        app.deiconify()
        app.lift()
        app.focus_force()
        dialog = SelectableCandidatesDialog(app, list(candidates))
        app.wait_window(dialog)
        result = SelectionResult(dialog.result, dialog.result_action)
    except Exception as exc:
        app.logger.log(f"선택 창 처리 오류: {exc}", "ERROR")
        result = SelectionResult([], "cancel")
    finally:
        if isinstance(response, dict):
            response["result"] = result
        if isinstance(event, threading.Event):
            event.set()
