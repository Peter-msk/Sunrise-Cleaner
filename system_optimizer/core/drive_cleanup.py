from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from system_optimizer.config import (
    AUTO_DELETE_MIN_AGE_SECONDS,
    DRIVE_TEMP_CACHE_BLOCKED_SEGMENTS,
    DRIVE_TEMP_CACHE_DIR_NAMES,
    DRIVE_TEMP_CACHE_MAX_CANDIDATES,
    DRIVE_TEMP_CACHE_MAX_DEPTH,
    DRIVE_TEMP_CACHE_MAX_DIRS,
    DRIVE_TEMP_CACHE_MAX_SECONDS,
)
from system_optimizer.core.auto_cleanup import build_auto_cleanup_candidates
from system_optimizer.core.disk_health import normalize_drive
from system_optimizer.core.scanner import fill_candidate_sizes
from system_optimizer.core.windows_query import run_cancellable, system32_tool
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import is_reparse_or_symlink, safe_exists, safe_realpath


@dataclass(frozen=True)
class DriveOptimizeResult:
    drive: str
    status: str
    summary: str
    detail: str = ""


def _path_drive(path: str, fallback: str) -> str:
    drive, _ = os.path.splitdrive(str(path))
    return normalize_drive(drive or fallback)


def _is_old_enough(path: str) -> bool:
    try:
        policy_age = max(
            int(AUTO_DELETE_MIN_AGE_SECONDS.get("temp", 6 * 60 * 60)),
            int(AUTO_DELETE_MIN_AGE_SECONDS.get("cache", 24 * 60 * 60)),
        )
        return (time.time() - os.path.getmtime(path)) >= max(3600, policy_age)
    except OSError:
        return False


def _blocked(path: str) -> bool:
    low = safe_realpath(path).replace("/", "\\").lower()
    return any(fragment.lower() in low for fragment in DRIVE_TEMP_CACHE_BLOCKED_SEGMENTS)


def _candidate_from_child(drive: str, cache_root: str, child_path: str) -> CleanupCandidate | None:
    if not safe_exists(child_path) or is_reparse_or_symlink(child_path) or not _is_old_enough(child_path):
        return None
    return CleanupCandidate(
        category="드라이브 임시·캐시",
        path=child_path,
        size=0,
        reason=f"{drive}의 재생성 가능한 임시·캐시 항목",
        source=cache_root,
        selected_by_default=False,
        allow_under_protected=False,
        deletion_scope="drive_temp_cache_safe",
        warning="드라이브별 정리에서 사용자가 최종 선택한 임시·캐시 항목만 삭제합니다.",
    )


def _discover_named_cache_roots(
    drive: str,
    cancel_token: threading.Event,
    *,
    root_override: str | None = None,
) -> list[str]:
    root = root_override or (normalize_drive(drive) + "\\")
    deadline = time.monotonic() + float(DRIVE_TEMP_CACHE_MAX_SECONDS)
    queue: list[tuple[str, int]] = [(root, 0)]
    seen = 0
    roots: list[str] = []
    names = {str(name).lower() for name in DRIVE_TEMP_CACHE_DIR_NAMES}

    while queue and not cancel_token.is_set() and seen < DRIVE_TEMP_CACHE_MAX_DIRS and time.monotonic() < deadline:
        current, depth = queue.pop(0)
        if depth > DRIVE_TEMP_CACHE_MAX_DEPTH or _blocked(current):
            continue
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if cancel_token.is_set() or seen >= DRIVE_TEMP_CACHE_MAX_DIRS or time.monotonic() >= deadline:
                        break
                    seen += 1
                    try:
                        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False) or is_reparse_or_symlink(entry.path):
                            continue
                    except OSError:
                        continue
                    if _blocked(entry.path):
                        continue
                    if entry.name.lower() in names:
                        roots.append(entry.path)
                        if len(roots) >= 64:
                            return roots
                        continue
                    if depth < DRIVE_TEMP_CACHE_MAX_DEPTH:
                        queue.append((entry.path, depth + 1))
        except OSError:
            continue
    return roots


def collect_drive_temp_cache_candidates(
    drive: str,
    cancel_token: threading.Event,
    *,
    root_override: str | None = None,
) -> list[CleanupCandidate]:
    drive = normalize_drive(drive)
    result: dict[str, CleanupCandidate] = {}

    # Reuse the product's already-approved cache/temp producers only during
    # the real Windows drive workflow. ``root_override`` is reserved for
    # isolated source tests and must never inherit unrelated host candidates.
    if root_override is None:
        try:
            for item in build_auto_cleanup_candidates(cancel_token):
                if cancel_token.is_set():
                    break
                category = str(item.category).lower()
                if "캐시" not in category and "임시" not in category and "temp" not in category:
                    continue
                if _path_drive(item.path, drive) != drive:
                    continue
                result[safe_realpath(item.path)] = item
        except Exception:
            pass

    # For secondary drives, find only explicitly named cache/temp directories
    # in a bounded shallow scan. Never delete the cache directory itself;
    # candidates are only its aged direct children and remain unselected until
    # the user approves them in the standard candidate dialog.
    for cache_root in _discover_named_cache_roots(drive, cancel_token, root_override=root_override):
        if cancel_token.is_set() or len(result) >= DRIVE_TEMP_CACHE_MAX_CANDIDATES:
            break
        try:
            with os.scandir(cache_root) as entries:
                for entry in entries:
                    if cancel_token.is_set() or len(result) >= DRIVE_TEMP_CACHE_MAX_CANDIDATES:
                        break
                    candidate = _candidate_from_child(drive, cache_root, entry.path)
                    if candidate is not None:
                        result[safe_realpath(candidate.path)] = candidate
        except OSError:
            continue

    candidates = list(result.values())
    try:
        fill_candidate_sizes(candidates, cancel_token)
    except Exception:
        pass
    candidates.sort(key=lambda item: max(0, int(item.size or 0)), reverse=True)
    return candidates


def run_drive_optimization(drive: str, cancel_token: threading.Event) -> DriveOptimizeResult:
    drive = normalize_drive(drive)
    if os.name != "nt":
        return DriveOptimizeResult(drive, "unsupported", f"{drive} 최적화는 Windows에서만 실행됩니다.")
    result = run_cancellable(
        [system32_tool("defrag.exe"), drive, "/O"],
        cancel_token,
        timeout_seconds=1800,
        label=f"{drive} 최적화 진행 중",
    )
    low = result.output.casefold()
    denied = result.return_code in {5, 740} or any(token in low for token in ("access is denied", "access denied", "requires elevation", "액세스가 거부", "winerror 5", "winerror 740"))
    status = "permission_denied" if denied else "completed" if result.return_code == 0 and result.status == "completed" else result.status
    if denied:
        summary = f"{drive} 최적화를 시도했지만 Windows가 현재 권한으로 거부했습니다. 관리자 권한을 요청하지 않았습니다."
    else:
        summary = f"{drive} 조각화/매체 최적화 완료" if status == "completed" else f"{drive} 최적화 {status}"
    return DriveOptimizeResult(drive, status, summary, result.output)
