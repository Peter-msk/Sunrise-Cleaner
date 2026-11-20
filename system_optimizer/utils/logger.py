from __future__ import annotations

import os
import queue
import threading
from datetime import datetime
from typing import List, Tuple

from system_optimizer.utils.paths import get_app_log_dir


class Logger:
    """Thread-safe runtime logger with an in-memory buffer and session file.

    v3.6.0 removes the permanent live-log widget from the main window. Runtime
    detail therefore remains inspectable through the existing [로그 폴더] action
    and report export instead of being discarded with the UI surface.
    """

    def __init__(self, ui_queue: "queue.Queue[Tuple[str, object]]") -> None:
        self.ui_queue = ui_queue
        self.buffer: List[str] = []
        self.lock = threading.Lock()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.session_log_path = os.path.join(get_app_log_dir(), f"Sunrise_Cleaner_session_{stamp}.log")

    def log(self, message: str, level: str = "INFO") -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        prefix = {
            "INFO": "ℹ️",
            "WARN": "⚠️",
            "ERROR": "❌",
            "SUCCESS": "✅",
        }.get(level, "ℹ️")
        line = f"[{timestamp}] {prefix} {message}"
        with self.lock:
            self.buffer.append(line)
            try:
                with open(self.session_log_path, "a", encoding="utf-8") as stream:
                    stream.write(line + "\n")
            except OSError:
                pass
        self.ui_queue.put(("log", line))

    def snapshot(self) -> str:
        with self.lock:
            return "\n".join(self.buffer)
