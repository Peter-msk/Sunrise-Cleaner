from __future__ import annotations

import os
import threading
from typing import Dict, Iterable, Optional

from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import is_reparse_or_symlink, safe_exists, safe_realpath


def _local_appdata() -> Optional[str]:
    value = os.environ.get("LOCALAPPDATA")
    if value and safe_exists(value):
        return value
    return None


def _windows_dir() -> str:
    return os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT") or r"C:\Windows"


def _iter_children(path: str) -> Iterable[str]:
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if entry.is_symlink() or is_reparse_or_symlink(entry.path):
                        continue
                    yield entry.path
                except Exception:
                    continue
    except Exception:
        return


def _add_candidate_once(candidates: Dict[str, CleanupCandidate], candidate: CleanupCandidate) -> None:
    key = safe_realpath(candidate.path)
    old = candidates.get(key)
    if old is None:
        candidates[key] = candidate
    else:
        old.category = old.category if old.category == candidate.category else f"{old.category} / {candidate.category}"
        old.selected_by_default = old.selected_by_default or candidate.selected_by_default
        old.allow_under_protected = old.allow_under_protected or candidate.allow_under_protected
        old.warning = old.warning or candidate.warning


def _make_candidate(
    category: str,
    label: str,
    path: str,
    *,
    source: str,
    selected_by_default: bool = False,
    allow_under_protected: bool = False,
    warning: str = "",
    deletion_scope: str = "contents_safe",
) -> CleanupCandidate:
    return CleanupCandidate(
        category=category,
        path=path,
        size=0,
        reason=label,
        source=source,
        selected_by_default=selected_by_default,
        allow_under_protected=allow_under_protected,
        deletion_scope=deletion_scope,
        warning=warning,
    )


def build_extra_cleanup_candidates(cancel_token: threading.Event) -> list[CleanupCandidate]:
    """Collect additional safe cache/dump candidates added in v2.6.9.

    Scope is limited to user/regenerable caches and Windows Minidump. Prefetch,
    WinSxS, Installer, Windows.old, and broad ProgramData/Roaming scans remain
    excluded by policy.
    """
    candidates: Dict[str, CleanupCandidate] = {}
    local = _local_appdata()
    windir = _windows_dir()

    if local and not cancel_token.is_set():
        fixed_specs = [
            ("사용자 캐시", "INetCache", os.path.join(local, "Microsoft", "Windows", "INetCache"), "Internet Explorer/Windows 웹 캐시 후보"),
            ("GPU 캐시", "DirectX Shader Cache", os.path.join(local, "D3DSCache"), "DirectX 셰이더 캐시 후보"),
            ("GPU 캐시", "NVIDIA DXCache", os.path.join(local, "NVIDIA", "DXCache"), "NVIDIA DirectX 셰이더 캐시 후보"),
            ("GPU 캐시", "NVIDIA GLCache", os.path.join(local, "NVIDIA", "GLCache"), "NVIDIA OpenGL 셰이더 캐시 후보"),
            ("GPU 캐시", "AMD DXCache", os.path.join(local, "AMD", "DXCache"), "AMD DirectX 셰이더 캐시 후보"),
            ("GPU 캐시", "AMD GLCache", os.path.join(local, "AMD", "GLCache"), "AMD OpenGL 셰이더 캐시 후보"),
        ]
        for category, label, path, reason in fixed_specs:
            if cancel_token.is_set():
                break
            if safe_exists(path) and not is_reparse_or_symlink(path):
                _add_candidate_once(
                    candidates,
                    _make_candidate(category, reason, path, source=local, selected_by_default=False),
                )

        firefox_profiles = os.path.join(local, "Mozilla", "Firefox", "Profiles")
        if safe_exists(firefox_profiles) and not is_reparse_or_symlink(firefox_profiles):
            for profile in _iter_children(firefox_profiles):
                if cancel_token.is_set():
                    break
                try:
                    if not os.path.isdir(profile):
                        continue
                    cache2 = os.path.join(profile, "cache2")
                    if safe_exists(cache2) and not is_reparse_or_symlink(cache2):
                        _add_candidate_once(
                            candidates,
                            _make_candidate(
                                "브라우저 캐시",
                                f"Firefox {os.path.basename(profile)} cache2 후보",
                                cache2,
                                source=firefox_profiles,
                                selected_by_default=False,
                                warning="Firefox가 실행 중이면 해당 캐시는 삭제 제외될 수 있습니다.",
                            ),
                        )
                except Exception:
                    continue

    minidump = os.path.join(windir, "Minidump")
    if not cancel_token.is_set() and safe_exists(minidump) and not is_reparse_or_symlink(minidump):
        _add_candidate_once(
            candidates,
            _make_candidate(
                "시스템 리포트",
                "Windows Minidump 후보(시스템 권한 제한 가능)",
                minidump,
                source=windir,
                selected_by_default=False,
                allow_under_protected=True,
            ),
        )

    result = list(candidates.values())
    result.sort(key=lambda x: (x.category, x.path.lower()))
    return result


def scan_extra_candidates(cancel_token: threading.Event) -> list[CleanupCandidate]:
    """Compatibility wrapper for the v2.6.9 extra cleanup scanner name."""
    return build_extra_cleanup_candidates(cancel_token)
