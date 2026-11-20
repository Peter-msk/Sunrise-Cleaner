from __future__ import annotations

"""Bounded directory inventory and extension summary for drive analysis."""

import os
import stat
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from system_optimizer.config import EXT_GROUPS, SKIP_DIR_NAMES
from system_optimizer.utils.filesystem import is_reparse_stat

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
    ext_stats: Dict[str, int] = {}
    top_level_sizes: Dict[str, int] = {}
    processed = 0
    last_emit = time.time()
    processed_roots = 0
    top_level_entries: List[Tuple[str, bool, int]] = []

    try:
        with os.scandir(start_path) as it:
            for entry in it:
                try:
                    st = entry.stat(follow_symlinks=False)
                    if is_reparse_stat(st):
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
        nonlocal last_emit
        if not progress_cb:
            return
        if processed % 250 == 0 or time.time() - last_emit > 0.25:
            progress_cb(current_path, total_size, total_files, total_dirs, processed_roots, total_roots)
            last_emit = time.time()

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
                try:
                    with os.scandir(current) as it:
                        for entry in it:
                            if cancel_token.is_set():
                                break
                            try:
                                st = entry.stat(follow_symlinks=False)
                                if is_reparse_stat(st):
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
                                    ext = os.path.splitext(entry.name)[1].lower()
                                    ext_stats[ext] = ext_stats.get(ext, 0) + st.st_size
                                    emit_progress(entry.path)
                            except Exception:
                                pass
                except Exception:
                    pass
            top_level_sizes[root_path] = max(0, total_size - root_size_before)
        else:
            size = root_size
            total_size += size
            total_files += 1
            processed += 1
            top_level_sizes[root_path] = size
            ext = os.path.splitext(root_path)[1].lower()
            ext_stats[ext] = ext_stats.get(ext, 0) + size
            emit_progress(root_path)
        processed_roots += 1
        if progress_cb:
            progress_cb(root_path, total_size, total_files, total_dirs, processed_roots, total_roots)

    if progress_cb:
        progress_cb(start_path, total_size, total_files, total_dirs, processed_roots, total_roots)

    grouped_stats: Dict[str, int] = {}
    for ext, size in ext_stats.items():
        label = EXT_GROUPS.get(ext, "기타")
        grouped_stats[label] = grouped_stats.get(label, 0) + size
    top_items = sorted(top_level_sizes.items(), key=lambda x: x[1], reverse=True)[:10]
    return total_size, total_files, total_dirs, grouped_stats, top_items
