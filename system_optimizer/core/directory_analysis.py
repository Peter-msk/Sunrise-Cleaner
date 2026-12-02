from __future__ import annotations

"""Bounded directory inventory and extension summary for drive analysis."""

import heapq
import os
import stat
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from system_optimizer.config import EXT_GROUPS, SKIP_DIR_NAMES
from system_optimizer.utils.filesystem import is_reparse_or_symlink_stat, stat_no_follow

ProgressCB = Callable[[str, int, int, int, int, int], None]


@dataclass(frozen=True)
class DriveDirectorySummary:
    """Read-only, per-drive inventory returned to the UI after a scan."""

    drive: str
    scanned_bytes: int
    file_count: int
    directory_count: int
    bytes_by_type: tuple[tuple[str, int], ...]
    top_items: tuple[tuple[str, int], ...] = ()


def scan_directory_detailed(start_path: str, cancel_token: threading.Event, progress_cb: Optional[ProgressCB] = None):
    total_size = 0
    total_files = 0
    total_dirs = 0
    grouped_stats: Dict[str, int] = {}
    top_heap: list[tuple[int, int, str]] = []
    processed = 0
    last_emit = time.monotonic()
    last_emitted_count = 0
    processed_roots = 0
    top_level_entries: List[Tuple[str, bool, int]] = []

    def safe_directory(path: str) -> bool:
        try:
            st = stat_no_follow(path)
            return stat.S_ISDIR(st.st_mode) and not is_reparse_or_symlink_stat(st)
        except OSError:
            return False

    def record_top(path: str, size: int) -> None:
        # Keep only the ten largest roots; earlier enumeration wins size ties.
        item = (size, -processed_roots, path)
        if len(top_heap) < 10:
            heapq.heappush(top_heap, item)
        elif item > top_heap[0]:
            heapq.heapreplace(top_heap, item)

    def record_type(name: str, size: int) -> None:
        label = EXT_GROUPS.get(os.path.splitext(name)[1].lower(), "기타")
        grouped_stats[label] = grouped_stats.get(label, 0) + size

    if cancel_token.is_set() or not safe_directory(start_path):
        if progress_cb:
            progress_cb(start_path, 0, 0, 0, 0, 0)
        return 0, 0, 0, {}, []

    try:
        with os.scandir(start_path) as it:
            for entry in it:
                if cancel_token.is_set():
                    break
                try:
                    st = entry.stat(follow_symlinks=False)
                    if is_reparse_or_symlink_stat(st):
                        continue
                    is_dir = stat.S_ISDIR(st.st_mode)
                    is_file = stat.S_ISREG(st.st_mode)
                    if not (is_dir or is_file):
                        continue
                    if is_dir and entry.name.lower() in SKIP_DIR_NAMES:
                        continue
                    top_level_entries.append((entry.path, is_dir, int(st.st_size)))
                except Exception:
                    pass
    except Exception:
        pass
    total_roots = len(top_level_entries)

    def emit_progress(current_path: str) -> None:
        nonlocal last_emit, last_emitted_count
        if not progress_cb:
            return
        now = time.monotonic()
        if processed - last_emitted_count >= 250 or now - last_emit >= 0.25:
            progress_cb(current_path, total_size, total_files, total_dirs, processed_roots, total_roots)
            last_emit = now
            last_emitted_count = processed

    for root_path, is_dir, root_size in top_level_entries:
        if cancel_token.is_set():
            break
        if is_dir:
            root_size_before = total_size
            stack: List[str] = [root_path]
            while stack:
                if cancel_token.is_set():
                    break
                current = stack.pop()
                # A queued directory may have become a link/reparse point.
                if not safe_directory(current):
                    continue
                try:
                    with os.scandir(current) as it:
                        for entry in it:
                            if cancel_token.is_set():
                                break
                            try:
                                st = entry.stat(follow_symlinks=False)
                                if is_reparse_or_symlink_stat(st):
                                    continue
                                if stat.S_ISDIR(st.st_mode):
                                    if entry.name.lower() in SKIP_DIR_NAMES:
                                        continue
                                    stack.append(entry.path)
                                    total_dirs += 1
                                    processed += 1
                                    emit_progress(entry.path)
                                elif stat.S_ISREG(st.st_mode):
                                    total_size += st.st_size
                                    total_files += 1
                                    processed += 1
                                    record_type(entry.name, st.st_size)
                                    emit_progress(entry.path)
                            except Exception:
                                pass
                except Exception:
                    pass
            record_top(root_path, max(0, total_size - root_size_before))
        else:
            size = root_size
            total_size += size
            total_files += 1
            processed += 1
            record_top(root_path, size)
            record_type(root_path, size)
        processed_roots += 1
        emit_progress(root_path)

    if progress_cb:
        progress_cb(start_path, total_size, total_files, total_dirs, processed_roots, total_roots)

    top_items = [(path, size) for size, _order, path in sorted(top_heap, reverse=True)]
    return total_size, total_files, total_dirs, grouped_stats, top_items
