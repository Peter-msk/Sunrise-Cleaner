from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import PureWindowsPath

from system_optimizer.utils.filesystem import is_reparse_stat, long_path, safe_realpath


@dataclass(frozen=True)
class TargetIdentity:
    """Stable identity captured immediately before a destructive operation."""

    real_path: str
    device: int
    inode: int
    link_count: int
    mode: int
    size: int


@dataclass(frozen=True)
class TargetSafety:
    allowed: bool
    reason: str
    identity: TargetIdentity | None = None


def _contains_windows_ads(path: str) -> bool:
    """Return True for an alternate data stream suffix, not for a drive colon."""
    if os.name != "nt":
        return False
    raw = path.replace("/", "\\")
    # Drive-relative paths (C:file) are rejected separately; C:\\file is valid.
    drive, tail = os.path.splitdrive(raw)
    if not drive:
        return ":" in tail
    return ":" in tail


def _has_forbidden_namespace(path: str) -> bool:
    raw = path.replace("/", "\\").strip()
    upper = raw.upper()
    return (
        upper.startswith("\\\\.\\")
        or upper.startswith("\\??\\")
        or upper.startswith("\\\\?\\GLOBALROOT")
        or upper.startswith("\\DEVICE\\")
    )


def _is_unc_path(path: str) -> bool:
    raw = path.replace("/", "\\")
    return raw.startswith("\\\\") and not raw.startswith("\\\\?\\")


def inspect_deletion_target(path: str, *, allow_unc: bool = False) -> TargetSafety:
    """Perform non-following, fail-closed checks for a deletion target.

    The cleaner never deletes through a link, mount point, device namespace,
    alternate data stream, or multiply-linked file. The returned identity can
    be rechecked by the delete layer to reduce search/delete TOCTOU exposure.
    """
    if not path or "\x00" in path:
        return TargetSafety(False, "빈 경로 또는 NUL 문자가 포함된 경로")
    if _has_forbidden_namespace(path):
        return TargetSafety(False, "Windows 장치/GlobalRoot 네임스페이스 경로")
    if _is_unc_path(path) and not allow_unc:
        return TargetSafety(False, "UNC·네트워크 경로는 자동 삭제하지 않음")
    if _contains_windows_ads(path):
        return TargetSafety(False, "NTFS 대체 데이터 스트림 경로")
    if os.name == "nt":
        try:
            win = PureWindowsPath(path)
            if win.drive and not win.root:
                return TargetSafety(False, "드라이브 상대경로는 자동 삭제하지 않음")
        except Exception:
            return TargetSafety(False, "Windows 경로 형식 확인 실패")

    try:
        target = long_path(path)
        st = os.stat(target, follow_symlinks=False)
    except FileNotFoundError:
        return TargetSafety(False, "대상이 존재하지 않음")
    except Exception as exc:
        return TargetSafety(False, f"대상 메타데이터 확인 실패: {exc}")

    try:
        if os.path.islink(target) or is_reparse_stat(st):
            return TargetSafety(False, "심볼릭 링크·junction·mount point·reparse point")
    except Exception:
        return TargetSafety(False, "링크/reparse 확인 실패")

    link_count = int(getattr(st, "st_nlink", 1) or 1)
    if not os.path.isdir(target) and link_count > 1:
        return TargetSafety(False, f"하드링크 파일(link_count={link_count})")

    identity = TargetIdentity(
        real_path=safe_realpath(path),
        device=int(getattr(st, "st_dev", 0) or 0),
        inode=int(getattr(st, "st_ino", 0) or 0),
        link_count=link_count,
        mode=int(getattr(st, "st_mode", 0) or 0),
        size=int(getattr(st, "st_size", 0) or 0),
    )
    return TargetSafety(True, "안전한 직접 파일시스템 대상", identity)


def identity_matches(path: str, expected: TargetIdentity | None) -> tuple[bool, str]:
    if expected is None:
        return False, "기대 대상 식별정보가 없음"
    current = inspect_deletion_target(path)
    if not current.allowed or current.identity is None:
        return False, current.reason
    actual = current.identity
    same = (
        actual.real_path == expected.real_path
        and actual.device == expected.device
        and actual.inode == expected.inode
        and actual.mode == expected.mode
        and actual.link_count == expected.link_count
    )
    if not same:
        return False, "검토 이후 대상 파일/폴더 식별정보가 변경됨"
    return True, "대상 식별정보 일치"
