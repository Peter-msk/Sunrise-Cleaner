from __future__ import annotations

import os
import tempfile
from typing import Set

from system_optimizer.config import (
    BROWSER_CACHE_RELATIVE_ROOTS,
    BROWSER_CACHE_SUBDIRS,
    FONT_CACHE_LOCAL_SERVICE_REL,
    PRINT_SPOOL_ALLOWED_EXTENSIONS,
    PACKAGE_TEMP_RELATIVE_DIRS,
    PRINT_SPOOL_ROOT_REL,
    SAFE_LOCALAPPDATA_SUBDIRS,
    SAFE_PROGRAMDATA_SUBDIRS,
    SAFE_SERVICE_CLEANUP_SUBDIRS,
    SAFE_SYSTEM_SUBDIRS,
    SELECTABLE_ALLOWED_ROOT_ENV_KEYS,
    SELECTABLE_BLOCKED_FRAGMENTS,
    WINDOWS_UPDATE_DOWNLOAD_CACHE_REL,
    DRIVE_TEMP_CACHE_DIR_NAMES,
    DRIVE_TEMP_CACHE_BLOCKED_SEGMENTS,
)
from system_optimizer.models import CleanupCandidate
from system_optimizer.core.activex_cleanup import is_safe_activex_unregister_path
from system_optimizer.core.path_safety import inspect_deletion_target
from system_optimizer.utils.filesystem import is_reparse_or_symlink, is_under_root, safe_exists, safe_realpath


def build_protected_roots() -> Set[str]:
    roots: Set[str] = set()
    for key in ["WINDIR", "SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA"]:
        value = os.environ.get(key)
        if value:
            roots.add(safe_realpath(value))
    return roots


def build_allowed_cleanup_roots() -> Set[str]:
    roots: Set[str] = set()
    temp_root = tempfile.gettempdir()
    if temp_root:
        roots.add(safe_realpath(temp_root))
    for env_key, rel in SAFE_SYSTEM_SUBDIRS + SAFE_PROGRAMDATA_SUBDIRS + SAFE_LOCALAPPDATA_SUBDIRS:
        base = os.environ.get(env_key)
        if base:
            roots.add(safe_realpath(os.path.join(base, rel)))
    return roots


def build_selectable_roots() -> Set[str]:
    roots: Set[str] = set()
    for key in SELECTABLE_ALLOWED_ROOT_ENV_KEYS:
        value = os.environ.get(key)
        if value:
            roots.add(safe_realpath(value))
    return roots


def build_service_cleanup_roots() -> Set[str]:
    roots: Set[str] = set()
    for env_key, rel in SAFE_SERVICE_CLEANUP_SUBDIRS:
        base = os.environ.get(env_key)
        if base:
            roots.add(safe_realpath(os.path.join(base, rel)))
    return roots


PROTECTED_SYSTEM_ROOTS = build_protected_roots()
ALLOWED_CLEANUP_ROOTS = build_allowed_cleanup_roots()
SELECTABLE_ROOTS = build_selectable_roots()
SERVICE_CLEANUP_ROOTS = build_service_cleanup_roots()


def is_protected_path(path: str) -> bool:
    real = safe_realpath(path)
    return any(is_under_root(real, root) for root in PROTECTED_SYSTEM_ROOTS)


def is_allowed_cleanup_path(path: str) -> bool:
    real = safe_realpath(path)
    return any(is_under_root(real, root) for root in ALLOWED_CLEANUP_ROOTS)


def is_cleanup_root_itself(path: str) -> bool:
    real = safe_realpath(path)
    # Directory roots are scan boundaries and must not be deleted as a whole.
    # Exact safe file roots such as %LocalAppData%\IconCache.db may be deleted.
    if not os.path.isdir(path):
        return False
    return real in ALLOWED_CLEANUP_ROOTS or real in SELECTABLE_ROOTS or real in SERVICE_CLEANUP_ROOTS


def can_scan_selectable_path(path: str) -> bool:
    if not safe_exists(path) or is_reparse_or_symlink(path):
        return False
    real = safe_realpath(path)
    if not any(is_under_root(real, root) for root in SELECTABLE_ROOTS if root):
        return False
    low = real.lower()
    if any(fragment in low for fragment in SELECTABLE_BLOCKED_FRAGMENTS):
        return False
    return True


def _localappdata_root() -> str:
    return safe_realpath(os.environ.get("LOCALAPPDATA", ""))


def is_allowed_browser_cache_candidate(candidate: CleanupCandidate) -> bool:
    local_root = _localappdata_root()
    if not local_root:
        return False
    real = safe_realpath(candidate.path)
    if not is_under_root(real, local_root):
        return False
    local = os.path.normpath(os.path.relpath(real, local_root)).lower()
    for browser_root in BROWSER_CACHE_RELATIVE_ROOTS:
        root_low = os.path.normpath(browser_root).lower()
        if not (local == root_low or local.startswith(root_low + os.sep)):
            continue
        for subdir in BROWSER_CACHE_SUBDIRS:
            sub_low = os.path.normpath(subdir).lower()
            if local.endswith(os.sep + sub_low) or (os.sep + sub_low + os.sep) in local:
                return True
    return False


def is_allowed_package_temp_candidate(candidate: CleanupCandidate) -> bool:
    """Allow only children of known transient app-container temp folders."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return False
    packages_root = safe_realpath(os.path.join(local, "Packages"))
    real = safe_realpath(candidate.path)
    if not packages_root or not is_under_root(real, packages_root) or real == packages_root:
        return False
    try:
        relative = os.path.relpath(real, packages_root)
    except Exception:
        return False
    parts = [part for part in os.path.normpath(relative).split(os.sep) if part not in {"", "."}]
    if len(parts) < 3:
        return False
    package_name = parts[0]
    if package_name in {"..", "."}:
        return False
    for rel in PACKAGE_TEMP_RELATIVE_DIRS:
        prefix = [part.lower() for part in os.path.normpath(rel).split(os.sep) if part]
        actual = [part.lower() for part in parts[1:1 + len(prefix)]]
        # Candidate must be below the transient container, never the container root.
        if actual == prefix and len(parts) > 1 + len(prefix):
            return True
    return False


def is_allowed_font_cache_candidate(candidate: CleanupCandidate) -> bool:
    real = safe_realpath(candidate.path)
    local_root = _localappdata_root()
    if local_root and is_under_root(real, local_root):
        name = os.path.basename(real).lower()
        if name.startswith("fontcache"):
            return True

    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    if windir:
        service_root = safe_realpath(os.path.join(windir, FONT_CACHE_LOCAL_SERVICE_REL))
        # Do not delete the FontCache root itself. Only delete files/children below it.
        if real != service_root and is_under_root(real, service_root):
            return True
    return False


def is_allowed_service_cleanup_candidate(candidate: CleanupCandidate) -> bool:
    path = candidate.path
    real = safe_realpath(path)
    if not SERVICE_CLEANUP_ROOTS:
        return False
    if real in SERVICE_CLEANUP_ROOTS:
        return False
    if not any(is_under_root(real, root) for root in SERVICE_CLEANUP_ROOTS if root):
        return False

    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    programdata = os.environ.get("PROGRAMDATA")
    if not windir:
        return False
    printers_root = safe_realpath(os.path.join(windir, PRINT_SPOOL_ROOT_REL))
    update_download_root = safe_realpath(os.path.join(windir, WINDOWS_UPDATE_DOWNLOAD_CACHE_REL))
    delivery_roots = []
    if programdata:
        delivery_roots.append(safe_realpath(os.path.join(programdata, "Microsoft", "Windows", "DeliveryOptimization", "Cache")))
    delivery_roots.append(safe_realpath(os.path.join(windir, "ServiceProfiles", "NetworkService", "AppData", "Local", "Microsoft", "Windows", "DeliveryOptimization", "Cache")))

    if is_under_root(real, printers_root):
        if os.path.isdir(path):
            return False
        ext = os.path.splitext(path)[1].lower()
        return ext in PRINT_SPOOL_ALLOWED_EXTENSIONS

    if is_under_root(real, update_download_root):
        # SoftwareDistribution 전체나 DataStore는 금지하고, Download 하위 항목만 허용한다.
        return real != update_download_root

    for delivery_root in delivery_roots:
        if delivery_root and is_under_root(real, delivery_root):
            # DeliveryOptimization Cache 루트 자체는 보존하고 하위 항목만 삭제한다.
            return real != delivery_root

    return False


def is_allowed_drive_temp_cache_candidate(candidate: CleanupCandidate) -> bool:
    """Validate v3.6.0 secondary-drive temp/cache candidates.

    Only aged children below an explicitly named cache/temp directory are
    eligible. The cache root itself is never deleted, and protected Windows /
    application roots remain blocked even on non-system drives.
    """
    source = safe_realpath(str(candidate.source or ""))
    real = safe_realpath(candidate.path)
    if not source or not real or source == real:
        return False
    if os.path.basename(source).lower() not in {str(name).lower() for name in DRIVE_TEMP_CACHE_DIR_NAMES}:
        return False
    source_low = source.replace("/", "\\").lower()
    real_low = real.replace("/", "\\").lower()
    if any(fragment.lower() in source_low or fragment.lower() in real_low for fragment in DRIVE_TEMP_CACHE_BLOCKED_SEGMENTS):
        return False
    if not is_under_root(real, source):
        return False
    try:
        source_drive = os.path.splitdrive(source)[0].upper()
        real_drive = os.path.splitdrive(real)[0].upper()
        if source_drive and real_drive and source_drive != real_drive:
            return False
    except Exception:
        return False
    if is_reparse_or_symlink(source) or is_reparse_or_symlink(candidate.path):
        return False
    return True

def can_delete_candidate(candidate: CleanupCandidate) -> bool:
    path = candidate.path

    if candidate.deletion_scope == "print_job_user":
        if os.name != "nt":
            return False
        from system_optimizer.core.system_maintenance import decode_current_user_print_job
        return decode_current_user_print_job(candidate) is not None
    if candidate.deletion_scope == "dns_cache_flush":
        return os.name == "nt"
    if candidate.deletion_scope == "activex_review_only":
        return False
    if candidate.deletion_scope == "activex_unregister":
        return os.name == "nt" and is_safe_activex_unregister_path(path)

    target_safety = inspect_deletion_target(path)
    if not target_safety.allowed or not safe_exists(path) or is_reparse_or_symlink(path) or is_cleanup_root_itself(path):
        return False

    if is_protected_path(path) and not candidate.allow_under_protected:
        return False

    if candidate.deletion_scope in {"safe", "contents_safe"}:
        return is_allowed_cleanup_path(path)

    if candidate.deletion_scope in {"selectable", "contents_selectable"}:
        return (not is_protected_path(path)) and can_scan_selectable_path(path)

    if candidate.deletion_scope in {"service_safe", "contents_service_safe"}:
        return is_allowed_service_cleanup_candidate(candidate)

    if candidate.deletion_scope == "browser_cache_safe":
        return is_allowed_browser_cache_candidate(candidate)

    if candidate.deletion_scope == "font_cache_safe":
        return is_allowed_font_cache_candidate(candidate)

    if candidate.deletion_scope == "package_temp_safe":
        return is_allowed_package_temp_candidate(candidate)

    if candidate.deletion_scope == "recycle_bin_safe":
        return os.name == "nt"

    if candidate.deletion_scope == "drive_temp_cache_safe":
        return is_allowed_drive_temp_cache_candidate(candidate)

    return False


ADMIN_REQUIRED_SCOPES = {
    "service_safe",
    "contents_service_safe",
    "activex_unregister",
}


def candidate_requires_admin(candidate: CleanupCandidate) -> bool:
    """Mark operations Windows may deny under the current process token.

    Informational only; this does not trigger UAC or suppress an allowed attempt.
    """
    if getattr(candidate, "requires_admin", False):
        return True
    if candidate.requires_services:
        return True
    # These operations target the current user's resolver/recycle-bin context.
    # The DNS path is a display label, never a protected filesystem path.
    if candidate.deletion_scope in {"dns_cache_flush", "recycle_bin_safe"}:
        return False
    if candidate.deletion_scope in ADMIN_REQUIRED_SCOPES:
        return True
    try:
        if is_protected_path(candidate.path):
            return True
    except Exception:
        pass
    return False


def candidate_not_available_reason(candidate: CleanupCandidate) -> str:
    if candidate.deletion_scope == "activex_review_only":
        return "자동 안전 제거 경로 없음: Windows 설정/제어판 또는 공급사 제거 도구로 수동 제거"
    if not can_delete_candidate(candidate):
        return "보호 정책 또는 허용 경로 정책에 의해 삭제 제외"
    return ""


def can_delete_candidate_now(candidate: CleanupCandidate) -> bool:
    return can_delete_candidate(candidate)


def cache_candidate_policy(candidate: CleanupCandidate) -> bool:
    """Cache UI policy state outside the Tk main thread.

    Group candidates are presentation containers. Their members are revalidated
    individually by the delete engine. Permission-sensitive candidates remain
    selectable when their scope passes policy and run under the current token.
    """
    members = tuple(getattr(candidate, "member_paths", ()) or ())
    requires_admin = candidate_requires_admin(candidate)
    candidate.permission_note_cache = (
        "현재 프로그램 권한으로 시도합니다. Windows가 거부하면 실패로 기록하며 관리자 권한을 요청하지 않습니다."
        if requires_admin else ""
    )

    if members:
        allowed = bool(members)
        candidate.deletable_now_cache = allowed
        candidate.unavailable_reason_cache = "" if allowed else "삭제할 하위 항목이 없습니다."
        return allowed

    reason = candidate_not_available_reason(candidate)
    candidate.deletable_now_cache = not bool(reason)
    candidate.unavailable_reason_cache = reason
    return bool(candidate.deletable_now_cache)


def cache_candidate_policies(candidates: list[CleanupCandidate]) -> tuple[int, int]:
    deletable = 0
    locked = 0
    for candidate in candidates:
        if cache_candidate_policy(candidate):
            deletable += 1
        else:
            locked += 1
    return deletable, locked
