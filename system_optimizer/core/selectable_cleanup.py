from __future__ import annotations

import os
import threading
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

from system_optimizer.config import (
    CACHE_DIR_NAMES,
    ORPHAN_ALLOWED_ROOT_ENV_KEYS,
    ORPHAN_MAX_ITEMS,
    ORPHAN_MAX_SIZE_BYTES,
    ORPHAN_MIN_AGE_DAYS,
    ORPHAN_RISKY_EXTENSIONS,
    SELECTABLE_SCAN_MAX_DIRS,
    SELECTABLE_SCAN_MAX_SECONDS,
    SELECTABLE_CACHE_MIN_BYTES,
    SELECTABLE_CACHE_QUICK_SCAN_MAX_ITEMS,
    SELECTABLE_CACHE_QUICK_SCAN_MAX_SECONDS,
)
from system_optimizer.core.scanner import directory_size_bounded
from system_optimizer.core.security import can_scan_selectable_path
from system_optimizer.models import CleanupCandidate, ProgramInfo
from system_optimizer.utils.filesystem import is_reparse_stat, safe_exists, safe_realpath
from system_optimizer.utils.processes import get_running_process_tokens, name_to_tokens

SearchCB = Callable[[str, int, int, float], None]


def is_running_related(path: str, running_tokens: Set[str]) -> bool:
    """Return True when a candidate path appears related to a running app.

    v2.6.6 checks both the basename and meaningful path fragments. This keeps
    browser cache folders such as ``.../Google/Chrome/.../Cache`` from being
    deleted while chrome.exe/msedge.exe is still running.
    """
    if not running_tokens:
        return False
    low_path = os.path.normpath(path).lower()
    tokens = name_to_tokens(os.path.basename(low_path)) | name_to_tokens(low_path)
    if tokens & running_tokens:
        return True
    browser_hints = (
        ("google" + os.sep + "chrome", {"chrome"}),
        ("microsoft" + os.sep + "edge", {"msedge", "edge"}),
        ("mozilla" + os.sep + "firefox", {"firefox"}),
    )
    return any(fragment in low_path and bool(names & running_tokens) for fragment, names in browser_hints)


def collect_installed_tokens(programs: List[ProgramInfo]) -> Set[str]:
    tokens: Set[str] = set()
    for info in programs:
        tokens |= name_to_tokens(info.name)
        if info.publisher:
            tokens |= name_to_tokens(info.publisher)
    return tokens


def scan_junk_profile(path: str, cancel_token: threading.Event) -> Tuple[bool, int, int, bool]:
    total_size = 0
    total_items = 0
    risky_found = False
    junk_only = True
    stack: List[Tuple[str, int]] = [(path, 0)]
    while stack:
        if cancel_token.is_set():
            break
        current, depth = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if cancel_token.is_set():
                        break
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if is_reparse_stat(st):
                            continue
                        total_items += 1
                        if total_items > ORPHAN_MAX_ITEMS:
                            return False, total_size, total_items, False
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() not in CACHE_DIR_NAMES:
                                junk_only = False
                            if depth < 2:
                                stack.append((entry.path, depth + 1))
                        elif entry.is_file(follow_symlinks=False):
                            total_size += st.st_size
                            ext = os.path.splitext(entry.name)[1].lower()
                            if ext in ORPHAN_RISKY_EXTENSIONS:
                                risky_found = True
                            if ext not in {"", ".tmp", ".log", ".dmp", ".old", ".cache", ".dat"} and entry.name.lower() not in {"thumbs.db"}:
                                junk_only = False
                            if total_size > ORPHAN_MAX_SIZE_BYTES:
                                return False, total_size, total_items, risky_found
                    except Exception:
                        pass
        except Exception:
            pass
    return junk_only, total_size, total_items, risky_found


def detect_selectable_cleanup_candidates(
    cancel_token: threading.Event,
    installed_programs: List[ProgramInfo],
    progress_cb: Optional[SearchCB] = None,
) -> List[CleanupCandidate]:
    roots = []
    for key in ORPHAN_ALLOWED_ROOT_ENV_KEYS:
        value = os.environ.get(key)
        if value and safe_exists(value):
            roots.append(value)

    installed_tokens = collect_installed_tokens(installed_programs)
    running_tokens = get_running_process_tokens()
    candidates: Dict[str, CleanupCandidate] = {}
    started = time.time()
    visited_dirs = 0

    def add_candidate(candidate: CleanupCandidate) -> None:
        key = safe_realpath(candidate.path)
        if key not in candidates:
            candidates[key] = candidate

    for root in roots:
        stack: List[Tuple[str, int]] = [(root, 0)]
        while stack:
            if cancel_token.is_set() or visited_dirs >= SELECTABLE_SCAN_MAX_DIRS or (time.time() - started) > SELECTABLE_SCAN_MAX_SECONDS:
                break
            current, depth = stack.pop()
            visited_dirs += 1
            if progress_cb:
                progress_cb(current, visited_dirs, SELECTABLE_SCAN_MAX_DIRS, min((time.time() - started) / max(1.0, SELECTABLE_SCAN_MAX_SECONDS), 1.0))
            if not can_scan_selectable_path(current):
                continue
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        if cancel_token.is_set():
                            break
                        try:
                            st = entry.stat(follow_symlinks=False)
                            if is_reparse_stat(st):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if not can_scan_selectable_path(entry.path):
                                    continue
                                name_low = entry.name.lower()
                                if name_low in CACHE_DIR_NAMES and not is_running_related(entry.path, running_tokens):
                                    quick = directory_size_bounded(
                                        entry.path,
                                        cancel_token,
                                        max_depth=5,
                                        max_items=SELECTABLE_CACHE_QUICK_SCAN_MAX_ITEMS,
                                        max_seconds=SELECTABLE_CACHE_QUICK_SCAN_MAX_SECONDS,
                                        stop_when_bytes=SELECTABLE_CACHE_MIN_BYTES,
                                    )
                                    # A known cache/log directory is kept when it reaches the
                                    # threshold, or when the quick pass was time/item limited
                                    # after finding data. The final low-contention pass refines it.
                                    if quick.size >= SELECTABLE_CACHE_MIN_BYTES or (quick.limited and quick.size > 0):
                                        add_candidate(CleanupCandidate(
                                            category="선택형 앱 캐시/로그",
                                            path=entry.path,
                                            size=quick.size,
                                            reason="프로그램 캐시/로그 추정 폴더",
                                            source=root,
                                            selected_by_default=False,
                                            deletion_scope="selectable",
                                            size_is_estimate=quick.limited,
                                            size_scan_status="quick-threshold" if quick.limited else "exact-quick",
                                        ))
                                if depth < 4:
                                    stack.append((entry.path, depth + 1))
                        except Exception:
                            pass
            except Exception:
                pass

        try:
            with os.scandir(root) as it:
                for entry in it:
                    if cancel_token.is_set():
                        break
                    if progress_cb:
                        progress_cb(entry.path, visited_dirs, SELECTABLE_SCAN_MAX_DIRS, min((time.time() - started) / max(1.0, SELECTABLE_SCAN_MAX_SECONDS), 1.0))
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if is_reparse_stat(st) or not entry.is_dir(follow_symlinks=False):
                            continue
                        tokens = name_to_tokens(entry.name)
                        if tokens & installed_tokens:
                            continue
                        if is_running_related(entry.path, running_tokens):
                            continue
                        age_days = (time.time() - st.st_mtime) / 86400.0
                        if age_days < ORPHAN_MIN_AGE_DAYS:
                            continue

                        try:
                            with os.scandir(entry.path) as child_it:
                                is_empty = next(child_it, None) is None
                        except Exception:
                            is_empty = False

                        if is_empty:
                            add_candidate(CleanupCandidate(
                                category="삭제된 앱 빈 폴더",
                                path=entry.path,
                                size=0,
                                reason="설치된 앱과 매칭되지 않는 오래된 빈 폴더",
                                source=root,
                                selected_by_default=True,
                                deletion_scope="selectable",
                            ))
                            continue

                        junk_only, total_size, total_items, risky_found = scan_junk_profile(entry.path, cancel_token)
                        if risky_found or total_items > ORPHAN_MAX_ITEMS or total_size > ORPHAN_MAX_SIZE_BYTES:
                            continue
                        if junk_only:
                            add_candidate(CleanupCandidate(
                                category="삭제된 앱 잔여 데이터",
                                path=entry.path,
                                size=total_size,
                                reason="설치된 앱과 매칭되지 않는 오래된 캐시/로그 위주 폴더",
                                source=root,
                                selected_by_default=False,
                                deletion_scope="selectable",
                            ))
                    except Exception:
                        pass
        except Exception:
            pass

    result = list(candidates.values())
    result.sort(key=lambda x: (x.size, x.category), reverse=True)
    return result[:150]
