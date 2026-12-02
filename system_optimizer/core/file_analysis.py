from __future__ import annotations

import hashlib
import heapq
import os
import stat
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, TypeVar

from system_optimizer.utils.filesystem import (
    format_size,
    is_reparse_or_symlink,
    is_reparse_or_symlink_stat,
    safe_realpath,
    stat_no_follow,
)
from system_optimizer.core.native_hash_helper import run_native_duplicate_hash

ProgressCB = Callable[[float, str], None]


@dataclass(frozen=True)
class AnalyzedFile:
    path: str
    size: int
    modified_time: float


@dataclass(frozen=True)
class DuplicateGroup:
    sha256: str
    size_each: int
    paths: tuple[str, ...]

    @property
    def reclaimable_bytes(self) -> int:
        return max(0, len(self.paths) - 1) * max(0, self.size_each)


@dataclass(frozen=True)
class FileAnalysisResult:
    roots: tuple[str, ...]
    scanned_files: int
    scanned_bytes: int
    large_files: tuple[AnalyzedFile, ...]
    duplicate_groups: tuple[DuplicateGroup, ...]
    truncated: bool
    elapsed_seconds: float
    summary_lines: tuple[str, ...]
    old_large_files: tuple[AnalyzedFile, ...] = ()
    cancelled: bool = False
    # Preserve which modes actually ran: an unrequested analysis is not a 0-result analysis.
    performed_large: bool = True
    performed_duplicates: bool = True
    performed_old: bool = True
    # Internal provenance for diagnostics; no change to UI or delete eligibility.
    hash_backend: str = "none"


def default_user_roots() -> tuple[str, ...]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    candidates = [home / name for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos")]
    roots: list[str] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            if not path.exists() or not path.is_dir() or is_reparse_or_symlink(str(path)):
                continue
            real = safe_realpath(str(path))
            if real in seen:
                continue
            seen.add(real)
            roots.append(str(path))
        except Exception:
            continue
    return tuple(roots)


def _hash_stamp(st: os.stat_result) -> tuple[int, int, int, int]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _eligible_hash_stat(st: os.stat_result, item: AnalyzedFile) -> bool:
    return (stat.S_ISREG(st.st_mode) and not is_reparse_or_symlink_stat(st)
            and st.st_nlink == 1 and st.st_size == item.size
            and st.st_mtime == item.modified_time)


@contextmanager
def _open_hash_file(item: AnalyzedFile):
    # Never read a file whose path or opened handle no longer agrees with the
    # inventory. O_NOFOLLOW is available on POSIX, not on Windows; the latter
    # still compares no-follow path metadata with the opened handle before read.
    before = stat_no_follow(item.path)
    if not _eligible_hash_stat(before, item):
        raise OSError("File changed since inventory")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with open(item.path, "rb", opener=lambda path, _: os.open(path, flags)) as stream:
        opened = os.fstat(stream.fileno())
        if not _eligible_hash_stat(opened, item) or _hash_stamp(opened) != _hash_stamp(before):
            raise OSError("Opened file identity changed")
        yield stream
        after = os.fstat(stream.fileno())
        current = stat_no_follow(item.path)
        if any(not _eligible_hash_stat(st, item) or _hash_stamp(st) != _hash_stamp(opened)
               for st in (after, current)):
            raise OSError("File changed during hashing")


def _partial_hash(item: AnalyzedFile, stop: Callable[[], bool], chunk_size: int = 128 * 1024) -> str:
    digest = hashlib.sha256()
    with _open_hash_file(item) as stream:
        if stop():
            raise OSError("Hash stopped")
        take = min(item.size, chunk_size)
        head = stream.read(take)
        if len(head) != take:
            raise OSError("Short read")
        digest.update(head)
        if item.size > chunk_size:
            if stop():
                raise OSError("Hash stopped")
            stream.seek(item.size - chunk_size)
            tail = stream.read(chunk_size)
            if len(tail) != chunk_size:
                raise OSError("Short read")
            digest.update(tail)
        if stop():
            raise OSError("Hash stopped")
    digest.update(str(item.size).encode("ascii"))
    return digest.hexdigest()


def _full_hash(item: AnalyzedFile, stop: Callable[[], bool]) -> str:
    digest = hashlib.sha256()
    total = 0
    with _open_hash_file(item) as stream:
        while True:
            if stop():
                raise OSError("Hash stopped")
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > item.size:
                raise OSError("File grew during hashing")
            digest.update(chunk)
        if total != item.size or stop():
            raise OSError("Incomplete hash")
    return digest.hexdigest()


_CandidateKey = TypeVar("_CandidateKey", int, str)


def _add_candidate(groups: dict[_CandidateKey, AnalyzedFile | list[AnalyzedFile]],
                   key: _CandidateKey, item: AnalyzedFile) -> None:
    """Allocate a group list only on the second matching candidate."""
    previous = groups.get(key)
    if previous is None:
        groups[key] = item
    elif isinstance(previous, list):
        previous.append(item)
    else:
        groups[key] = [previous, item]


def analyze_file_roots(
    roots: Iterable[str],
    cancel_token: threading.Event,
    progress_cb: ProgressCB | None = None,
    *,
    large_min_bytes: int = 500 * 1024 * 1024,
    duplicate_min_bytes: int = 10 * 1024 * 1024,
    max_files: int = 75_000,
    max_seconds: float = 120.0,
    max_large_results: int = 80,
    max_duplicate_groups: int = 80,
    old_min_bytes: int = 100 * 1024 * 1024,
    old_min_age_days: int = 180,
    max_old_results: int = 80,
    include_large: bool = True,
    include_duplicates: bool = True,
    include_old_large: bool = True,
) -> FileAnalysisResult:
    """Bounded, analysis-only large and duplicate file scan.

    The function never returns CleanupCandidate objects and therefore cannot be
    routed into the delete engine. Reparse points and links are excluded.
    """
    started = time.monotonic()
    normalized_roots: list[str] = []
    seen_roots: set[str] = set()
    for raw in roots:
        try:
            if not raw or not os.path.isdir(raw) or is_reparse_or_symlink(raw):
                continue
            real = safe_realpath(raw)
            if real in seen_roots:
                continue
            seen_roots.add(real)
            normalized_roots.append(os.path.abspath(raw))
        except Exception:
            continue

    scanned_files = 0
    # Keep only UI top results and duplicate-eligible inventory. Heap keys
    # include inverse enumeration order so equal-ranked files stay stable.
    large_top: list = []
    old_top: list = []
    size_candidates: dict[int, AnalyzedFile | list[AnalyzedFile]] = {}
    seen_paths: set[str] = set()

    def retain(top, limit, entry):
        # Only admitted entries reach this function. Equal ranks keep the
        # earlier enumeration order; the negative sequence makes keys unique.
        if limit < 0:
            top.append(entry)
        elif len(top) < limit:
            heapq.heappush(top, entry)
        else:
            heapq.heapreplace(top, entry)

    def ranked_results(top, limit, *, cutoff=None):
        # Age is evaluated after inventory, as in the previous implementation.
        # The oldest-first ranking makes it safe to filter a bounded heap then.
        ranked = [entry[-1] for entry in sorted(top, reverse=True)
                  if cutoff is None or entry[-1].modified_time <= cutoff]
        return tuple(ranked[:limit] if limit < 0 else ranked)
    scanned_bytes = 0
    truncated = False
    cancelled = False
    last_progress = started

    def scan_stop_requested() -> bool:
        nonlocal truncated, cancelled
        if cancel_token.is_set():
            truncated = True
            cancelled = True
            return True
        if time.monotonic() - started >= max_seconds or scanned_files >= max_files:
            truncated = True
            return True
        return False

    for root_index, root in enumerate(normalized_roots, start=1):
        stack = [root]
        while stack:
            if scan_stop_requested():
                break
            current = stack.pop()
            # Recheck queued directories just before opening them. Never rely on
            # cached DirEntry metadata for the Windows hardlink exclusion.
            if is_reparse_or_symlink(current):
                continue
            children: list[str] = []
            try:
                entries = os.scandir(current)
            except OSError:
                continue
            with entries:
                while True:
                    if cancel_token.is_set() or time.monotonic() - started >= max_seconds:
                        scan_stop_requested()
                        break
                    try:
                        entry = next(entries)
                    except (StopIteration, OSError):
                        break
                    if scan_stop_requested():
                        break
                    path = entry.path
                    try:
                        # Directory classification can use cached enumeration
                        # data; full no-follow validation occurs at descent.
                        if entry.is_dir(follow_symlinks=False):
                            children.append(path)
                            continue
                        st = stat_no_follow(path)
                        if is_reparse_or_symlink_stat(st):
                            continue
                        if stat.S_ISDIR(st.st_mode):
                            children.append(path)
                            continue
                        if not stat.S_ISREG(st.st_mode):
                            continue
                        if int(getattr(st, "st_nlink", 1) or 1) > 1:
                            continue
                        size = int(st.st_size)
                        scanned_files += 1
                        scanned_bytes += max(0, size)
                        # Compare scalar rank before allocating a file object or
                        # heap tuple. A new equal-ranked item cannot displace an
                        # earlier one. Negative limits keep legacy slice semantics.
                        large_eligible = (
                            include_large and max_large_results != 0 and size >= large_min_bytes
                            and (max_large_results < 0 or len(large_top) < max_large_results
                                 or size > large_top[0][0])
                        )
                        old_eligible = include_old_large and max_old_results != 0 and size >= old_min_bytes
                        duplicate_eligible = include_duplicates and size >= duplicate_min_bytes
                        if large_eligible or old_eligible or duplicate_eligible:
                            modified_time = float(st.st_mtime)
                            if old_eligible and max_old_results > 0 and len(old_top) >= max_old_results:
                                oldest = old_top[0]
                                old_eligible = (modified_time < -oldest[0]
                                                or (modified_time == -oldest[0] and size > oldest[1]))
                            if duplicate_eligible:
                                # Overlapping roots must not create self-matches.
                                key = os.path.normcase(os.path.normpath(path))
                                duplicate_eligible = key not in seen_paths
                                if duplicate_eligible:
                                    seen_paths.add(key)
                            if large_eligible or old_eligible or duplicate_eligible:
                                item = AnalyzedFile(path, size, modified_time)
                                if large_eligible:
                                    retain(large_top, max_large_results, (size, -scanned_files, item))
                                if old_eligible:
                                    retain(old_top, max_old_results, (-modified_time, size, -scanned_files, item))
                                if duplicate_eligible:
                                    _add_candidate(size_candidates, size, item)
                    except OSError:
                        continue
                    now = time.monotonic()
                    if progress_cb and now - last_progress >= 0.5:
                        ratio = min(scanned_files / max(1, max_files), 0.95)
                        progress_cb(ratio, f"사용자 파일 {scanned_files:,}개 / {format_size(scanned_bytes)} / 루트 {root_index}/{len(normalized_roots)}")
                        last_progress = now
            if truncated:
                break
            # Same top-down DFS and sibling order as os.walk. Scan files before
            # descending, without buffering all filenames of a wide directory.
            stack.extend(reversed(children))
        if truncated:
            break

    large_files = ranked_results(large_top, max_large_results)
    age_cutoff = time.time() - max(0, int(old_min_age_days)) * 86400
    old_large_files = ranked_results(old_top, max_old_results, cutoff=age_cutoff)
    # Drop singleton sizes and dedup index before hashing, which only needs
    # groups of two or more. Keep original insertion order within each group.
    by_size = {size: group for size, group in size_candidates.items() if isinstance(group, list)}
    size_candidates.clear()
    seen_paths.clear()
    large_top.clear()
    old_top.clear()
    duplicate_groups: list[DuplicateGroup] = []
    duplicate_candidates = sum(map(len, by_size.values()))
    hashed_partial = 0
    hashed_full = 0

    if cancel_token.is_set():
        truncated = cancelled = True

    native_result = run_native_duplicate_hash(
        by_size,
        cancel_token=cancel_token,
        progress_cb=progress_cb,
        started=started,
        max_seconds=max_seconds,
        max_duplicate_groups=max_duplicate_groups,
    ) if duplicate_candidates and not cancelled else None
    if native_result is not None:
        duplicate_groups = [
            DuplicateGroup(group.sha256, group.size_each, group.paths)
            for group in native_result.groups
        ]
        hashed_partial = native_result.hashed_partial
        hashed_full = native_result.hashed_full
        truncated = truncated or native_result.truncated
        cancelled = cancelled or native_result.cancelled

    def duplicate_stop_requested() -> bool:
        nonlocal truncated, cancelled
        if cancel_token.is_set():
            truncated = True
            cancelled = True
            return True
        if time.monotonic() - started >= max_seconds:
            truncated = True
            return True
        return False

    last_hash_progress = started
    last_hash_count = 0
    last_hash_ratio = 0.95
    reported_phases: set[str] = set()

    def report_hash_progress(phase, count, ratio, label):
        nonlocal last_hash_progress, last_hash_count, last_hash_ratio
        if progress_cb is None:
            return
        now = time.monotonic()
        total = hashed_partial + hashed_full
        if (phase not in reported_phases or total - last_hash_count >= 250
                or now - last_hash_progress >= 0.25 or count == duplicate_candidates):
            last_hash_ratio = max(last_hash_ratio, ratio)
            progress_cb(last_hash_ratio, f"{label} {count:,}/{duplicate_candidates:,}")
            reported_phases.add(phase)
            last_hash_progress = now
            last_hash_count = total

    if native_result is None:
        for size, same_size in sorted(by_size.items(), reverse=True):
            if len(same_size) < 2:
                continue
            if duplicate_stop_requested():
                break
            partial: dict[str, AnalyzedFile | list[AnalyzedFile]] = {}
            for item in same_size:
                if duplicate_stop_requested():
                    break
                try:
                    _add_candidate(partial, _partial_hash(item, duplicate_stop_requested), item)
                except OSError:
                    continue
                finally:
                    hashed_partial += 1
                    if progress_cb and duplicate_candidates:
                        ratio = 0.95 + 0.02 * min(1.0, hashed_partial / duplicate_candidates)
                        report_hash_progress("partial", hashed_partial, ratio, "중복 후보 확인 · 부분 해시")
            if duplicate_stop_requested():
                break
            for partial_group in partial.values():
                if not isinstance(partial_group, list):
                    continue
                full: dict[str, list[AnalyzedFile]] = {}
                for item in partial_group:
                    if duplicate_stop_requested():
                        break
                    try:
                        full.setdefault(_full_hash(item, duplicate_stop_requested), []).append(item)
                    except OSError:
                        continue
                    finally:
                        hashed_full += 1
                        if progress_cb and duplicate_candidates:
                            ratio = 0.97 + 0.02 * min(1.0, hashed_full / duplicate_candidates)
                            report_hash_progress("full", hashed_full, ratio, "중복 정밀 확인 · 전체 SHA-256")
                if duplicate_stop_requested():
                    break
                for digest, matches in full.items():
                    if len(matches) >= 2:
                        duplicate_groups.append(DuplicateGroup(digest, size, tuple(item.path for item in matches)))
                        if len(duplicate_groups) >= max_duplicate_groups:
                            truncated = True
                            break
                if len(duplicate_groups) >= max_duplicate_groups or duplicate_stop_requested():
                    break
            if len(duplicate_groups) >= max_duplicate_groups or duplicate_stop_requested():
                break

    duplicate_groups.sort(key=lambda group: group.reclaimable_bytes, reverse=True)
    elapsed = time.monotonic() - started
    duplicate_bytes = sum(group.reclaimable_bytes for group in duplicate_groups)
    summary = [
        "📁 [사용자 폴더 대용량·중복 파일 분석] 분석 전용·자동삭제 없음",
        f"  - 대상 폴더: {len(normalized_roots)}개 / 파일 {scanned_files:,}개 / {format_size(scanned_bytes)}",
        f"  - 대용량 파일: {len(large_files)}개 (기준 {format_size(large_min_bytes)} 이상)",
        f"  - 중복 그룹: {len(duplicate_groups)}개 / 중복 추정 {format_size(duplicate_bytes)}",
        f"  - 오래된 대용량 파일: {len(old_large_files)}개 (기준 {format_size(old_min_bytes)} 이상 / {old_min_age_days}일 이상)",
    ]
    for item in large_files[:10]:
        summary.append(f"      [대용량] {item.path} · {format_size(item.size)}")
    for group in duplicate_groups[:10]:
        summary.append(f"      [중복] {len(group.paths)}개 · 각 {format_size(group.size_each)} · 절감 가능 {format_size(group.reclaimable_bytes)}")
        for path in group.paths[:4]:
            summary.append(f"          - {path}")
    for item in old_large_files[:10]:
        summary.append(f"      [오래된 대용량] {item.path} · {format_size(item.size)}")
    if cancelled:
        summary.append("  - 사용자가 작업 중지를 요청해 현재까지의 결과만 보존했습니다.")
    elif truncated:
        summary.append("  - 시간·파일 수·결과 수 제한에 도달해 일부만 분석했습니다.")
    summary.extend(("  - 결과는 삭제 후보로 전달되지 않습니다. 사용자가 파일을 직접 확인해야 합니다.", ""))
    if progress_cb:
        progress_cb(1.0, f"분석 완료 · 파일 {scanned_files:,}개 / 중복 {len(duplicate_groups)}그룹")
    return FileAnalysisResult(
        roots=tuple(normalized_roots),
        scanned_files=scanned_files,
        scanned_bytes=scanned_bytes,
        large_files=large_files,
        duplicate_groups=tuple(duplicate_groups),
        truncated=truncated,
        elapsed_seconds=elapsed,
        summary_lines=tuple(summary),
        old_large_files=old_large_files,
        cancelled=cancelled,
        performed_large=include_large,
        performed_duplicates=include_duplicates,
        performed_old=include_old_large,
        hash_backend=("rust" if native_result is not None and (hashed_partial or hashed_full)
                      else "python" if native_result is None and (hashed_partial or hashed_full)
                      else "none"),
    )
