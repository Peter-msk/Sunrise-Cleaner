from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

from system_optimizer.config import (
    DELETE_LOG_COMPACT_MODE,
    DELETE_LOG_PATH_MAX_CHARS,
    DELETE_LOG_PROGRESS_EVERY_ITEMS,
    DELETE_LOG_PROGRESS_INTERVAL_SECONDS,
)
from system_optimizer.models import CleanupCandidate, DeleteRecord
from system_optimizer.utils.filesystem import format_size


def compact_path(path: str, max_chars: int = DELETE_LOG_PATH_MAX_CHARS) -> str:
    """Return a readable one-line path for live logs.

    The full path is still kept in DeleteRecord and the deleted-result report.
    Live logs only need enough context to identify the affected folder without
    overloading the Tk Text widget during large delete batches.
    """
    text = str(path or "-")
    if len(text) <= max_chars:
        return text
    normalized = text.replace("/", os.sep).replace("\\", os.sep)
    parts = [part for part in normalized.split(os.sep) if part]
    if len(parts) >= 3:
        tail = os.sep.join(parts[-3:])
        drive = ""
        if len(text) >= 2 and text[1] == ":":
            drive = text[:2] + os.sep
        short = f"{drive}…{os.sep}{tail}"
        if len(short) <= max_chars:
            return short
    return "…" + text[-max(16, max_chars - 1):]


@dataclass
class DeleteLogPolicy:
    """Compact live-log policy for the deletion phase.

    v2.7.3 restored deletion speed and queue responsiveness, but successful
    per-candidate logs could still produce noisy UI output. v2.7.4 centralizes
    deletion logging here so the delete engine remains responsible for deletion,
    while the policy decides what should appear in the live log.
    """

    logger: object | None
    total: int
    mode: str
    compact: bool = DELETE_LOG_COMPACT_MODE
    started_at: float = field(default_factory=time.monotonic)
    last_progress_at: float = field(default_factory=time.monotonic)
    processed: int = 0
    deleted: int = 0
    skipped: int = 0
    failed: int = 0
    freed: int = 0
    deleted_by_category: Dict[str, int] = field(default_factory=dict)

    def start(self) -> None:
        if self.logger and self.total:
            self.logger.log(f"삭제 시작: 선택 후보 {self.total}개", "INFO")

    def service_message(self, message: str, ok: bool = True) -> None:
        if self.logger:
            self.logger.log(message, "INFO" if ok else "ERROR")

    def warning(self, message: str) -> None:
        if self.logger:
            self.logger.log(message, "WARN")

    def record(self, record: DeleteRecord) -> None:
        self.processed += 1
        if record.status == "deleted":
            self.deleted += 1
            self.freed += max(0, int(record.size or 0))
            self.deleted_by_category[record.category] = self.deleted_by_category.get(record.category, 0) + 1
            if not self.compact and self.logger:
                self.logger.log(
                    f"삭제 완료: {compact_path(record.path)} ({format_size(record.size)}) - {record.detail_reason}",
                    "SUCCESS",
                )
        elif record.status == "skipped":
            self.skipped += 1
            if self.logger:
                self.logger.log(f"삭제 제외: {compact_path(record.path)} - {record.detail_reason}", "WARN")
        else:
            self.failed += 1
            if self.logger:
                self.logger.log(f"삭제 실패: {compact_path(record.path)} - {record.detail_reason}", "ERROR")

        self._maybe_progress()

    def _maybe_progress(self) -> None:
        if not self.logger or not self.compact or self.total <= 0:
            return
        now = time.monotonic()
        is_boundary = self.processed in {1, self.total}
        by_count = self.processed % max(1, DELETE_LOG_PROGRESS_EVERY_ITEMS) == 0
        by_time = now - self.last_progress_at >= DELETE_LOG_PROGRESS_INTERVAL_SECONDS
        if is_boundary or by_count or by_time:
            self.logger.log(
                "삭제 진행: "
                f"{self.processed}/{self.total} | "
                f"완료 {self.deleted}개, 제외 {self.skipped}개, 실패 {self.failed}개 | "
                f"예상 확보 {format_size(self.freed)}",
                "INFO",
            )
            self.last_progress_at = now

    def finish(self) -> None:
        if not self.logger:
            return
        elapsed = max(0.0, time.monotonic() - self.started_at)
        if self.deleted_by_category:
            top_categories = sorted(self.deleted_by_category.items(), key=lambda x: x[1], reverse=True)[:3]
            category_text = ", ".join(f"{name} {count}개" for name, count in top_categories)
        else:
            category_text = "삭제 항목 없음"
        level = "SUCCESS" if self.failed == 0 else "WARN"
        self.logger.log(
            "삭제 요약: "
            f"완료 {self.deleted}개 / 제외 {self.skipped}개 / 실패 {self.failed}개 / "
            f"예상 확보 {format_size(self.freed)} / 소요 {elapsed:.1f}초 / {category_text}",
            level,
        )
