from __future__ import annotations

import glob
import os
import tempfile
import threading
import time
from typing import Dict, Iterable

from system_optimizer.config import (
    AUTO_DELETE_MIN_AGE_SECONDS,
    BROWSER_CACHE_MIN_AGE_SECONDS,
    DELIVERY_OPTIMIZATION_SERVICES,
    BROWSER_CACHE_PROFILE_DIR_NAMES,
    BROWSER_CACHE_PROFILE_PREFIXES,
    BROWSER_CACHE_RELATIVE_ROOTS,
    BROWSER_CACHE_SUBDIRS,
    FONT_CACHE_LOCAL_SERVICE_REL,
    FONT_CACHE_MIN_AGE_SECONDS,
    FONT_CACHE_SERVICES,
    PACKAGE_TEMP_MAX_PACKAGES,
    PACKAGE_TEMP_MIN_AGE_SECONDS,
    PACKAGE_TEMP_RELATIVE_DIRS,
)
from system_optimizer.core.scanner import directory_size_fast
from system_optimizer.core.delete_special_ops import query_recycle_bin
from system_optimizer.core.disk_health import list_fixed_drives, normalize_drive
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import format_size, is_reparse_or_symlink, safe_exists, safe_realpath


def _too_new(path: str, min_age_seconds: int) -> bool:
    try:
        return (time.time() - os.path.getmtime(path)) < min_age_seconds
    except Exception:
        return False


def _candidate_size(path: str, cancel_token: threading.Event, max_depth: int = 4) -> int:
    try:
        if os.path.isdir(path):
            return directory_size_fast(path, cancel_token, max_depth=max_depth)
        return os.path.getsize(path)
    except Exception:
        return 0


def _add_candidate(
    candidates: Dict[str, CleanupCandidate],
    path: str,
    category: str,
    reason: str,
    source: str,
    min_age: int,
    cancel_token: threading.Event,
    *,
    selected_by_default: bool = True,
    allow_under_protected: bool = True,
    deletion_scope: str = "safe",
    requires_services: tuple[str, ...] = (),
    warning: str = "",
    max_depth: int = 4,
) -> None:
    if cancel_token.is_set() or not safe_exists(path) or is_reparse_or_symlink(path) or _too_new(path, min_age):
        return
    # v2.6.9: recursive size calculation is delayed until after candidate
    # deduplication, then filled in parallel by scanner.fill_candidate_sizes().
    candidates[safe_realpath(path)] = CleanupCandidate(
        category=category,
        path=path,
        size=0,
        reason=reason,
        source=source,
        selected_by_default=selected_by_default,
        allow_under_protected=allow_under_protected,
        deletion_scope=deletion_scope,
        requires_services=requires_services,
        warning=warning,
    )


def _iter_browser_profiles(user_data_root: str) -> Iterable[str]:
    try:
        with os.scandir(user_data_root) as it:
            for entry in it:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                name = entry.name
                if name in BROWSER_CACHE_PROFILE_DIR_NAMES or any(name.startswith(prefix) for prefix in BROWSER_CACHE_PROFILE_PREFIXES):
                    yield entry.path
    except Exception:
        return


def _add_browser_cache_candidates(candidates: Dict[str, CleanupCandidate], cancel_token: threading.Event) -> None:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return
    for rel_root in BROWSER_CACHE_RELATIVE_ROOTS:
        user_data_root = os.path.join(local, rel_root)
        if not safe_exists(user_data_root):
            continue
        for profile_root in _iter_browser_profiles(user_data_root):
            for rel_cache in BROWSER_CACHE_SUBDIRS:
                cache_path = os.path.join(profile_root, rel_cache)
                _add_candidate(
                    candidates,
                    cache_path,
                    "브라우저 캐시",
                    "브라우저 캐시 후보(브라우저 종료 후 삭제 권장)",
                    user_data_root,
                    BROWSER_CACHE_MIN_AGE_SECONDS,
                    cancel_token,
                    selected_by_default=False,
                    allow_under_protected=False,
                    deletion_scope="browser_cache_safe",
                    warning="Chrome/Edge가 실행 중이면 해당 브라우저 캐시는 삭제 제외됩니다.",
                    max_depth=5,
                )


def _add_font_cache_candidates(candidates: Dict[str, CleanupCandidate], cancel_token: threading.Event) -> None:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        for path in glob.glob(os.path.join(local, "FontCache*")):
            _add_candidate(
                candidates,
                path,
                "폰트 캐시",
                "Windows 폰트 캐시 후보",
                local,
                FONT_CACHE_MIN_AGE_SECONDS,
                cancel_token,
                selected_by_default=False,
                allow_under_protected=False,
                deletion_scope="font_cache_safe",
                requires_services=(),
                warning="현재 사용자 폰트 캐시입니다. 사용 중인 파일은 자동으로 제외될 수 있습니다.",
                max_depth=2,
            )

    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    if windir:
        service_root = os.path.join(windir, FONT_CACHE_LOCAL_SERVICE_REL)
        if safe_exists(service_root):
            try:
                with os.scandir(service_root) as it:
                    for entry in it:
                        _add_candidate(
                            candidates,
                            entry.path,
                            "폰트 캐시",
                            "Windows 서비스 프로필 폰트 캐시 후보",
                            service_root,
                            FONT_CACHE_MIN_AGE_SECONDS,
                            cancel_token,
                            selected_by_default=False,
                            allow_under_protected=True,
                            deletion_scope="font_cache_safe",
                            requires_services=tuple(FONT_CACHE_SERVICES),
                            warning="Windows Font Cache Service를 일시 중지했다가 재시작합니다.",
                            max_depth=3,
                        )
            except Exception:
                pass


def _add_package_temp_candidates(candidates: Dict[str, CleanupCandidate], cancel_token: threading.Event) -> None:
    """Collect aged children from explicitly allowed app-container temp folders."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return
    packages_root = os.path.join(local, "Packages")
    if not safe_exists(packages_root) or is_reparse_or_symlink(packages_root):
        return
    package_count = 0
    try:
        with os.scandir(packages_root) as packages:
            for package in packages:
                if cancel_token.is_set() or package_count >= PACKAGE_TEMP_MAX_PACKAGES:
                    break
                try:
                    if package.is_symlink() or not package.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                package_count += 1
                for rel in PACKAGE_TEMP_RELATIVE_DIRS:
                    temp_root = os.path.join(package.path, rel)
                    if not safe_exists(temp_root) or is_reparse_or_symlink(temp_root):
                        continue
                    try:
                        with os.scandir(temp_root) as entries:
                            for entry in entries:
                                _add_candidate(
                                    candidates,
                                    entry.path,
                                    "앱 패키지 임시 캐시",
                                    "Microsoft Store/UWP 앱의 오래된 임시 데이터",
                                    temp_root,
                                    PACKAGE_TEMP_MIN_AGE_SECONDS,
                                    cancel_token,
                                    selected_by_default=True,
                                    allow_under_protected=False,
                                    deletion_scope="package_temp_safe",
                                    warning="앱이 실행 중이면 잠긴 항목은 삭제되지 않을 수 있습니다.",
                                )
                    except OSError:
                        continue
    except OSError:
        return


def _add_recycle_bin_candidate(candidates: Dict[str, CleanupCandidate], cancel_token: threading.Event) -> None:
    """Add only non-empty, drive-scoped recycle-bin candidates.

    Older builds displayed only ``C:\\$Recycle.Bin`` but called the Shell API
    with a NULL root, which could empty every drive.  Query each fixed drive
    first, skip bins that are already empty, and carry the measured size into
    the approval UI.  If the API query is unavailable, preserve a conservative
    system-drive fallback so the feature does not disappear entirely.
    """
    if os.name != "nt" or cancel_token.is_set():
        return

    system_drive = normalize_drive(os.environ.get("SystemDrive") or "C:")
    drives = tuple(dict.fromkeys(list_fixed_drives() or (system_drive,)))
    if system_drive not in drives:
        drives = (system_drive, *drives)

    for drive in drives:
        if cancel_token.is_set():
            break
        query_ok, info, query_message = query_recycle_bin(drive)
        recycle_root = drive + "\\$Recycle.Bin"
        if query_ok and info.empty:
            continue
        if not query_ok:
            # Only retain an unknown-size fallback for the system drive.  This
            # avoids creating speculative candidates for every attached disk.
            if drive != system_drive or not safe_exists(recycle_root) or is_reparse_or_symlink(recycle_root):
                continue
            size = 0
            reason = f"{drive} 휴지통 · 용량 조회 제한 · 선택 시 해당 드라이브만 처리"
            warning = (
                f"{drive} 휴지통만 비웁니다. 휴지통 항목은 되돌리기 어렵습니다. "
                f"사전 조회 제한: {query_message}"
            )
        else:
            size = info.size_bytes
            reason = (
                f"{drive} 휴지통 · {info.item_count:,}개 / {format_size(info.size_bytes)} · "
                "선택 시 해당 드라이브만 처리"
            )
            warning = (
                f"{drive} 휴지통 {info.item_count:,}개 / {format_size(info.size_bytes)}를 비웁니다. "
                "선택 후 실행하면 항목을 되돌리기 어렵습니다."
            )
        candidates[f"__sunrise_recycle_bin_{drive[0]}__"] = CleanupCandidate(
            category=f"휴지통 비우기 ({drive})",
            path=recycle_root,
            size=size,
            reason=reason,
            source=drive,
            selected_by_default=False,
            allow_under_protected=True,
            deletion_scope="recycle_bin_safe",
            warning=warning,
            size_scan_status="measured" if query_ok else "unavailable",
        )


def _add_dns_cache_candidate(candidates: Dict[str, CleanupCandidate]) -> None:
    if os.name != "nt":
        return
    key = "__sunrise_dns_cache_flush__"
    candidates[key] = CleanupCandidate(
        category="DNS 캐시",
        path="Windows DNS Resolver Cache",
        size=0,
        reason="ipconfig /flushdns로 DNS 확인자 캐시를 비우는 수동 작업",
        source="Windows",
        selected_by_default=False,
        allow_under_protected=True,
        deletion_scope="dns_cache_flush",
        warning="파일 삭제가 아니라 Windows DNS 캐시를 비우는 작업입니다.",
    )


def build_auto_cleanup_candidates(cancel_token: threading.Event) -> list[CleanupCandidate]:
    candidates: Dict[str, CleanupCandidate] = {}

    temp_roots = [tempfile.gettempdir(), os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Temp")]
    for folder in temp_roots:
        if safe_exists(folder):
            try:
                with os.scandir(folder) as it:
                    for entry in it:
                        _add_candidate(
                            candidates,
                            entry.path,
                            "임시 파일",
                            "임시 폴더/파일",
                            folder,
                            AUTO_DELETE_MIN_AGE_SECONDS["temp"],
                            cancel_token,
                        )
            except Exception:
                pass

    file_specs = [
        ("LOCALAPPDATA", "IconCache.db", "아이콘 캐시", "사용자 아이콘 캐시", AUTO_DELETE_MIN_AGE_SECONDS["cache"]),
    ]
    for env_key, rel, category, reason, min_age in file_specs:
        base = os.environ.get(env_key)
        if not base:
            continue
        path = os.path.join(base, rel)
        _add_candidate(candidates, path, category, reason, base, min_age, cancel_token)

    special_specs = [
        (("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "Explorer")), ".db", "탐색기 캐시", "Explorer 썸네일/아이콘 캐시", AUTO_DELETE_MIN_AGE_SECONDS["cache"]),
        (("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "WER")), None, "오류 보고 캐시", "사용자 Windows 오류 보고", AUTO_DELETE_MIN_AGE_SECONDS["dump"]),
        (("LOCALAPPDATA", "D3DSCache"), None, "셰이더 캐시", "DirectX 셰이더 캐시", AUTO_DELETE_MIN_AGE_SECONDS["cache"]),
        (("LOCALAPPDATA", "CrashDumps"), None, "오류 덤프", "앱 크래시 덤프", AUTO_DELETE_MIN_AGE_SECONDS["dump"]),
        (("PROGRAMDATA", os.path.join("Microsoft", "Windows", "WER")), None, "오류 보고 캐시", "Windows 오류 보고", AUTO_DELETE_MIN_AGE_SECONDS["dump"]),
        (("PROGRAMDATA", os.path.join("Microsoft", "Windows", "DeliveryOptimization", "Cache")), None, "전송 최적화 캐시", "Delivery Optimization", AUTO_DELETE_MIN_AGE_SECONDS["cache"]),
        (("WINDIR", os.path.join("ServiceProfiles", "NetworkService", "AppData", "Local", "Microsoft", "Windows", "DeliveryOptimization", "Cache")), None, "전송 최적화 캐시", "NetworkService Delivery Optimization", AUTO_DELETE_MIN_AGE_SECONDS["cache"]),
        (("WINDIR", os.path.join("Logs", "CBS")), ".log", "CBS 로그", "오래된 CBS 로그 파일", AUTO_DELETE_MIN_AGE_SECONDS["dump"]),
    ]
    for (env_key, rel), ext_filter, category, reason, min_age in special_specs:
        base = os.environ.get(env_key)
        if not base:
            continue
        folder = os.path.join(base, rel)
        if safe_exists(folder):
            try:
                with os.scandir(folder) as it:
                    for entry in it:
                        if ext_filter and not entry.name.lower().endswith(ext_filter):
                            continue
                        if category == "전송 최적화 캐시":
                            _add_candidate(
                                candidates,
                                entry.path,
                                category,
                                reason,
                                folder,
                                min_age,
                                cancel_token,
                                deletion_scope="contents_service_safe",
                                requires_services=tuple(DELIVERY_OPTIMIZATION_SERVICES),
                                warning="Delivery Optimization 서비스를 일시 중지했다가 재시작합니다.",
                            )
                        else:
                            _add_candidate(candidates, entry.path, category, reason, folder, min_age, cancel_token)
            except Exception:
                pass

    _add_browser_cache_candidates(candidates, cancel_token)
    _add_font_cache_candidates(candidates, cancel_token)
    _add_package_temp_candidates(candidates, cancel_token)
    _add_recycle_bin_candidate(candidates, cancel_token)
    _add_dns_cache_candidate(candidates)

    return list(candidates.values())
