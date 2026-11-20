from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from system_optimizer.utils.filesystem import (
    format_size,
    is_reparse_or_symlink,
    is_reparse_or_symlink_stat,
    safe_realpath,
    stat_no_follow,
)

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


def _partial_hash(path: str, size: int, chunk_size: int = 128 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        digest.update(stream.read(chunk_size))
        if size > chunk_size:
            stream.seek(max(0, size - chunk_size))
            digest.update(stream.read(chunk_size))
    digest.update(str(size).encode("ascii"))
    return digest.hexdigest()


def _full_hash(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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

    files: list[AnalyzedFile] = []
    scanned_bytes = 0
    truncated = False
    cancelled = False
    last_progress = started
    for root_index, root in enumerate(normalized_roots, start=1):
        for current, dirs, names in os.walk(root, followlinks=False):
            if cancel_token.is_set():
                truncated = True
                cancelled = True
                break
            if time.monotonic() - started >= max_seconds or len(files) >= max_files:
                truncated = True
                break
            safe_dirs: list[str] = []
            for name in dirs:
                path = os.path.join(current, name)
                try:
                    if not is_reparse_or_symlink(path):
                        safe_dirs.append(name)
                except Exception:
                    continue
            dirs[:] = safe_dirs
            for name in names:
                if cancel_token.is_set() or len(files) >= max_files or time.monotonic() - started >= max_seconds:
                    truncated = True
                    if cancel_token.is_set():
                        cancelled = True
                    break
                path = os.path.join(current, name)
                try:
                    st = stat_no_follow(path)
                    if is_reparse_or_symlink_stat(st) or not stat.S_ISREG(st.st_mode):
                        continue
                    if int(getattr(st, "st_nlink", 1) or 1) > 1:
                        continue
                    size = int(st.st_size)
                    files.append(AnalyzedFile(path, size, float(st.st_mtime)))
                    scanned_bytes += max(0, size)
                except Exception:
                    continue
                now = time.monotonic()
                if progress_cb and now - last_progress >= 0.5:
                    ratio = min(len(files) / max(1, max_files), 0.95)
                    progress_cb(ratio, f"사용자 파일 {len(files):,}개 / {format_size(scanned_bytes)} / 루트 {root_index}/{len(normalized_roots)}")
                    last_progress = now
        if truncated:
            break

    large_files = tuple(
        sorted((item for item in files if item.size >= large_min_bytes), key=lambda item: item.size, reverse=True)[:max_large_results]
    ) if include_large else ()

    age_cutoff = time.time() - max(0, int(old_min_age_days)) * 86400
    old_large_files = tuple(
        sorted(
            (item for item in files if item.size >= old_min_bytes and item.modified_time <= age_cutoff),
            key=lambda item: (item.modified_time, -item.size),
        )[:max_old_results]
    ) if include_old_large else ()

    by_size: dict[int, list[AnalyzedFile]] = {}
    if include_duplicates:
        for item in files:
            if item.size >= duplicate_min_bytes:
                by_size.setdefault(item.size, []).append(item)
    duplicate_groups: list[DuplicateGroup] = []
    duplicate_candidates = sum(len(group) for group in by_size.values() if len(group) >= 2)
    hashed_partial = 0
    hashed_full = 0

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

    for size, same_size in sorted(by_size.items(), reverse=True):
        if len(same_size) < 2:
            continue
        if duplicate_stop_requested():
            break
        partial: dict[str, list[AnalyzedFile]] = {}
        for item in same_size:
            if duplicate_stop_requested():
                break
            try:
                partial.setdefault(_partial_hash(item.path, item.size), []).append(item)
            except OSError:
                continue
            finally:
                hashed_partial += 1
                if progress_cb and duplicate_candidates:
                    ratio = 0.95 + 0.02 * min(1.0, hashed_partial / duplicate_candidates)
                    progress_cb(ratio, f"중복 후보 확인 · 부분 해시 {hashed_partial:,}/{duplicate_candidates:,}")
        if duplicate_stop_requested():
            break
        full_candidates = sum(len(group) for group in partial.values() if len(group) >= 2)
        full_done_in_size = 0
        for partial_group in partial.values():
            if len(partial_group) < 2:
                continue
            full: dict[str, list[AnalyzedFile]] = {}
            for item in partial_group:
                if duplicate_stop_requested():
                    break
                try:
                    full.setdefault(_full_hash(item.path), []).append(item)
                except OSError:
                    continue
                finally:
                    hashed_full += 1
                    full_done_in_size += 1
                    if progress_cb and duplicate_candidates:
                        ratio = 0.97 + 0.02 * min(1.0, hashed_full / duplicate_candidates)
                        progress_cb(ratio, f"중복 정밀 확인 · 전체 SHA-256 {hashed_full:,}/{duplicate_candidates:,}")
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
        f"  - 대상 폴더: {len(normalized_roots)}개 / 파일 {len(files):,}개 / {format_size(scanned_bytes)}",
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
        progress_cb(1.0, f"분석 완료 · 파일 {len(files):,}개 / 중복 {len(duplicate_groups)}그룹")
    return FileAnalysisResult(
        roots=tuple(normalized_roots),
        scanned_files=len(files),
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
    )
