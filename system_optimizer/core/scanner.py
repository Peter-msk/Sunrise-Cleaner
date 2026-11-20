from __future__ import annotations

import os
import stat
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from system_optimizer.config import (
    MAX_DIRECTORY_ITEMS_FOR_SIZE,
    SIZE_SCAN_GLOBAL_MAX_SECONDS,
    SIZE_SCAN_HEARTBEAT_SECONDS,
    SIZE_SCAN_MAX_WORKERS,
    SIZE_SCAN_PROGRESS_EVERY_ITEMS,
    SIZE_SCAN_PER_CANDIDATE_MAX_SECONDS,
    SIZE_SCAN_SKIP_SCOPES,
    SKIP_DIR_NAMES,
)
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import (
    is_reparse_or_symlink_stat,
    safe_exists,
    stat_no_follow,
)

SizeProgressCB = Callable[[int, int, str, int, str], None]
DirectoryHeartbeatCB = Callable[[str, int, int], None]


@dataclass(frozen=True)
class DirectorySizeResult:
    size: int
    items: int
    limited: bool
    elapsed: float
    last_path: str


def _cancelled(cancel_token: Optional[threading.Event]) -> bool:
    return bool(cancel_token and cancel_token.is_set())


def directory_size_bounded(
    start_path: str | os.PathLike[str],
    cancel_token: Optional[threading.Event] = None,
    max_depth: Optional[int] = None,
    max_items: int = MAX_DIRECTORY_ITEMS_FOR_SIZE,
    max_seconds: Optional[float] = None,
    stop_when_bytes: Optional[int] = None,
    heartbeat_cb: Optional[DirectoryHeartbeatCB] = None,
    heartbeat_seconds: float = SIZE_SCAN_HEARTBEAT_SECONDS,
    *,
    _start_stat: os.stat_result | None = None,
) -> DirectorySizeResult:
    """Measure a directory with cancellation, item and time limits.

    The result is exact only when ``limited`` is False. Reparse points and
    symlinks are never followed. ``stop_when_bytes`` supports quick threshold
    checks during candidate discovery without performing a second full walk.
    """
    started = time.monotonic()
    deadline = started + max_seconds if max_seconds and max_seconds > 0 else None
    total = 0
    count = 0
    last_path = os.fspath(start_path)
    limited = False
    last_heartbeat = started

    try:
        path = os.fspath(start_path)
        try:
            root_stat = _start_stat if _start_stat is not None else stat_no_follow(path)
        except OSError:
            return DirectorySizeResult(0, 0, False, time.monotonic() - started, path)
        if is_reparse_or_symlink_stat(root_stat):
            return DirectorySizeResult(0, 0, False, time.monotonic() - started, path)
        if stat.S_ISREG(root_stat.st_mode):
            size = int(root_stat.st_size)
            return DirectorySizeResult(size, 1, False, time.monotonic() - started, path)
        if not stat.S_ISDIR(root_stat.st_mode):
            return DirectorySizeResult(0, 0, False, time.monotonic() - started, path)

        stack: List[Tuple[str, int]] = [(path, 0)]
        while stack:
            if _cancelled(cancel_token):
                limited = True
                break
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                limited = True
                break
            current, depth = stack.pop()
            last_path = current
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        if _cancelled(cancel_token):
                            limited = True
                            break
                        now = time.monotonic()
                        if deadline is not None and now >= deadline:
                            limited = True
                            break
                        try:
                            entry_stat = entry.stat(follow_symlinks=False)
                            if is_reparse_or_symlink_stat(entry_stat):
                                continue
                            if stat.S_ISDIR(entry_stat.st_mode):
                                if entry.name.lower() in SKIP_DIR_NAMES:
                                    continue
                                if max_depth is None or depth < max_depth:
                                    stack.append((entry.path, depth + 1))
                            elif stat.S_ISREG(entry_stat.st_mode):
                                total += int(entry_stat.st_size)
                                count += 1
                                last_path = entry.path
                                if stop_when_bytes is not None and total >= stop_when_bytes:
                                    limited = True
                                    return DirectorySizeResult(total, count, limited, time.monotonic() - started, last_path)
                                if count >= max_items:
                                    limited = True
                                    return DirectorySizeResult(total, count, limited, time.monotonic() - started, last_path)
                        except OSError:
                            continue

                        now = time.monotonic()
                        if heartbeat_cb and now - last_heartbeat >= heartbeat_seconds:
                            heartbeat_cb(last_path, total, count)
                            last_heartbeat = now
            except OSError:
                continue
            except Exception:
                continue
    except Exception:
        limited = True

    return DirectorySizeResult(total, count, limited, time.monotonic() - started, last_path)


def directory_size_fast(
    start_path: str | os.PathLike[str],
    cancel_token: Optional[threading.Event] = None,
    max_depth: Optional[int] = None,
    max_items: int = MAX_DIRECTORY_ITEMS_FOR_SIZE,
) -> int:
    """Backward-compatible bounded directory size helper."""
    return directory_size_bounded(
        start_path,
        cancel_token,
        max_depth=max_depth,
        max_items=max_items,
    ).size


def fill_candidate_sizes(
    candidates: List[CleanupCandidate],
    cancel_token: Optional[threading.Event] = None,
    max_workers: Optional[int] = None,
    progress_cb: Optional[SizeProgressCB] = None,
    per_candidate_max_seconds: float = SIZE_SCAN_PER_CANDIDATE_MAX_SECONDS,
    global_max_seconds: float = SIZE_SCAN_GLOBAL_MAX_SECONDS,
) -> Dict[str, int | float]:
    """Fill candidate sizes without flooding either the disk or Tk event queue.

    v2.8.1 adds three important guarantees:
    - grouped candidates are measured as a bounded member set rather than one
      Future/stat event per leaf file;
    - progress is coalesced by time and item-count boundaries, never forced for
      every file or completed directory;
    - the global deadline stops waiting for outstanding futures and signals the
      workers to leave their bounded walks promptly.
    """
    started = time.monotonic()
    global_deadline = started + max(1.0, float(global_max_seconds))
    targets: List[CleanupCandidate] = []
    target_stats: Dict[int, os.stat_result | None] = {}
    for candidate in candidates:
        if candidate.deletion_scope in SIZE_SCAN_SKIP_SCOPES or not (
            candidate.size <= 0 or bool(getattr(candidate, "size_is_estimate", False))
        ):
            continue
        if bool(getattr(candidate, "member_paths", ())):
            targets.append(candidate)
            continue
        try:
            target_stats[id(candidate)] = stat_no_follow(candidate.path)
        except OSError:
            # Keep the old missing-path filter on failures only. The successful
            # path reuses this single metadata read instead of lexists + isfile
            # + stat lookups.
            if not safe_exists(candidate.path):
                continue
            target_stats[id(candidate)] = None
        targets.append(candidate)
    total_targets = len(targets)
    if not targets or _cancelled(cancel_token):
        return {
            "targets": total_targets,
            "completed": 0,
            "limited": 0,
            "elapsed": time.monotonic() - started,
            "workers": 0,
            "groups": 0,
        }

    completed = 0
    limited_count = 0
    group_count = sum(1 for item in targets if bool(getattr(item, "member_paths", ())))
    lock = threading.Lock()
    last_emit_at = 0.0
    last_emit_path = "-"
    last_emit_size = 0

    def emit(path: str, size: int, status: str, *, final: bool = False) -> None:
        nonlocal last_emit_at, last_emit_path, last_emit_size
        if not progress_cb:
            return
        now = time.monotonic()
        with lock:
            done = completed
            due_by_count = done > 0 and done % max(1, SIZE_SCAN_PROGRESS_EVERY_ITEMS) == 0
            due_by_time = now - last_emit_at >= SIZE_SCAN_HEARTBEAT_SECONDS
            if not (final or due_by_count or due_by_time or done >= total_targets):
                last_emit_path = path
                last_emit_size = max(0, int(size))
                return
            last_emit_at = now
            last_emit_path = path
            last_emit_size = max(0, int(size))
        progress_cb(done, total_targets, path, max(0, int(size)), status)

    worker_stop = threading.Event()

    class CombinedCancel:
        def is_set(self) -> bool:
            return worker_stop.is_set() or _cancelled(cancel_token)

    combined_cancel = CombinedCancel()

    def measure_group(candidate: CleanupCandidate, time_limit: float) -> DirectorySizeResult:
        group_started = time.monotonic()
        deadline = group_started + max(0.25, time_limit)
        total = 0
        items = 0
        limited = False
        last_path = candidate.path
        members = tuple(getattr(candidate, "member_paths", ()) or ())
        old_sizes = tuple(max(0, int(value or 0)) for value in (getattr(candidate, "member_sizes", ()) or ()))
        measured_sizes = [old_sizes[index] if index < len(old_sizes) else 0 for index in range(len(members))]
        for member_index, member_path in enumerate(members):
            if combined_cancel.is_set() or time.monotonic() >= deadline:
                limited = True
                break
            last_path = member_path
            member_size = measured_sizes[member_index]
            try:
                member_stat = stat_no_follow(member_path)
                if is_reparse_or_symlink_stat(member_stat):
                    member_size = 0
                elif stat.S_ISREG(member_stat.st_mode):
                    member_size = max(0, int(member_stat.st_size))
                    items += 1
                elif stat.S_ISDIR(member_stat.st_mode):
                    remaining = max(0.05, deadline - time.monotonic())
                    result = directory_size_bounded(
                        member_path,
                        combined_cancel,  # type: ignore[arg-type]
                        max_items=max(1, MAX_DIRECTORY_ITEMS_FOR_SIZE - items),
                        max_seconds=remaining,
                        heartbeat_cb=lambda path, size, _count: emit(path, total + size, "그룹 용량 계산 중"),
                        _start_stat=member_stat,
                    )
                    member_size = max(0, int(result.size))
                    items += result.items
                    if result.limited:
                        limited = True
                measured_sizes[member_index] = member_size
                total += member_size
                if limited:
                    break
            except OSError:
                # Retain the previously known leaf size when stat/scan fails.
                total += member_size
            emit(last_path, total, "그룹 용량 계산 중")
            if items >= MAX_DIRECTORY_ITEMS_FOR_SIZE:
                limited = True
                break
        # Preserve per-leaf sizes so result reports and deletion path selection do
        # not divide the aggregate group size equally.
        candidate.member_sizes = tuple(measured_sizes)
        return DirectorySizeResult(total, items, limited, time.monotonic() - group_started, last_path)

    deferred: List[CleanupCandidate] = []
    for candidate in targets:
        if _cancelled(cancel_token):
            break
        members = tuple(getattr(candidate, "member_paths", ()) or ())
        if members:
            deferred.append(candidate)
            continue
        try:
            candidate_stat = target_stats.get(id(candidate))
            if candidate_stat is None:
                candidate.size_scan_status = "stat-failed"
                with lock:
                    completed += 1
                emit(candidate.path, candidate.size, "파일 정보 확인 실패")
            elif is_reparse_or_symlink_stat(candidate_stat) or not (
                stat.S_ISREG(candidate_stat.st_mode) or stat.S_ISDIR(candidate_stat.st_mode)
            ):
                candidate.size_scan_status = "not-regular"
                with lock:
                    completed += 1
                emit(candidate.path, candidate.size, "대상 형식 확인")
            elif stat.S_ISREG(candidate_stat.st_mode):
                candidate.size = max(0, int(candidate_stat.st_size))
                candidate.size_is_estimate = False
                candidate.size_scan_status = "exact-file"
                with lock:
                    completed += 1
                emit(candidate.path, candidate.size, "파일 크기 확인")
            elif stat.S_ISDIR(candidate_stat.st_mode):
                deferred.append(candidate)
        except OSError:
            candidate.size_scan_status = "stat-failed"
            with lock:
                completed += 1
            emit(candidate.path, candidate.size, "파일 정보 확인 실패")

    if not deferred or _cancelled(cancel_token):
        emit(last_emit_path, last_emit_size, "용량 계산 완료", final=True)
        return {
            "targets": total_targets,
            "completed": completed,
            "limited": limited_count,
            "elapsed": time.monotonic() - started,
            "workers": 0,
            "groups": group_count,
        }

    worker_count = max(1, min(int(max_workers or SIZE_SCAN_MAX_WORKERS), SIZE_SCAN_MAX_WORKERS, len(deferred)))

    def work(candidate: CleanupCandidate) -> DirectorySizeResult:
        remaining = global_deadline - time.monotonic()
        if remaining <= 0 or combined_cancel.is_set():
            return DirectorySizeResult(max(0, candidate.size), 0, True, 0.0, candidate.path)
        time_limit = min(max(0.25, float(per_candidate_max_seconds)), remaining)
        if candidate.member_paths:
            return measure_group(candidate, time_limit)

        def heartbeat(path: str, size: int, _items: int) -> None:
            emit(path, size, "폴더 용량 계산 중")

        return directory_size_bounded(
            candidate.path,
            combined_cancel,  # type: ignore[arg-type]
            max_items=MAX_DIRECTORY_ITEMS_FOR_SIZE,
            max_seconds=time_limit,
            heartbeat_cb=heartbeat,
            _start_stat=target_stats.get(id(candidate)),
        )

    futures: Dict[Future[DirectorySizeResult], CleanupCandidate] = {}
    executor = ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="SunriseSize")
    pending: set[Future[DirectorySizeResult]] = set()
    try:
        for candidate in deferred:
            if time.monotonic() >= global_deadline or _cancelled(cancel_token):
                candidate.size_is_estimate = True
                candidate.size_scan_status = "global-time-limit"
                with lock:
                    completed += 1
                    limited_count += 1
                continue
            future = executor.submit(work, candidate)
            futures[future] = candidate
            pending.add(future)

        while pending and not _cancelled(cancel_token):
            remaining = global_deadline - time.monotonic()
            if remaining <= 0:
                break
            done_set, pending = wait(
                pending,
                timeout=min(0.25, remaining),
                return_when=FIRST_COMPLETED,
            )
            if not done_set:
                emit(last_emit_path, last_emit_size, "용량 계산 계속 진행 중")
                continue
            for future in done_set:
                candidate = futures[future]
                try:
                    result = future.result()
                except Exception:
                    result = DirectorySizeResult(max(0, candidate.size), 0, True, 0.0, candidate.path)
                candidate.size = max(0, int(result.size))
                candidate.size_is_estimate = bool(result.limited)
                if candidate.member_paths:
                    candidate.size_scan_status = "group-limited" if result.limited else "group-exact"
                else:
                    candidate.size_scan_status = "limited" if result.limited else "exact-directory"
                with lock:
                    completed += 1
                    if result.limited:
                        limited_count += 1
                emit(
                    candidate.display_path or candidate.path,
                    candidate.size,
                    "제한 내 추정 완료" if result.limited else "용량 계산 완료",
                )

        if pending:
            worker_stop.set()
            for future in pending:
                candidate = futures[future]
                future.cancel()
                candidate.size_is_estimate = True
                candidate.size_scan_status = "global-time-limit"
                with lock:
                    completed += 1
                    limited_count += 1
    finally:
        worker_stop.set()
        for future in futures:
            if not future.done():
                future.cancel()
        # Do not block the Tk workflow after the global deadline. Every worker
        # observes worker_stop and exits its bounded scandir loop promptly.
        executor.shutdown(wait=False, cancel_futures=True)

    emit(last_emit_path, last_emit_size, "용량 계산 완료", final=True)
    return {
        "targets": total_targets,
        "completed": completed,
        "limited": limited_count,
        "elapsed": time.monotonic() - started,
        "workers": worker_count,
        "groups": group_count,
    }
