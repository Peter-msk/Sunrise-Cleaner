from __future__ import annotations

import os
import stat

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


def long_path(path: str | os.PathLike[str]) -> str:
    s = os.path.abspath(os.fspath(path))
    if os.name != "nt" or s.startswith("\\\\?\\"):
        return s
    if s.startswith("\\\\"):
        return "\\\\?\\UNC\\" + s[2:]
    return "\\\\?\\" + s


def format_size(num_bytes: int) -> str:
    value = float(max(0, num_bytes))
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if value < 1024.0 or unit == "TB":
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"


def safe_exists(path: str) -> bool:
    try:
        if os.path.lexists(path):
            return True
        if os.name == "nt":
            return os.path.lexists(long_path(path))
        return False
    except Exception:
        return False


def safe_realpath(path: str) -> str:
    try:
        return os.path.normcase(os.path.normpath(os.path.realpath(path)))
    except Exception:
        return os.path.normcase(os.path.normpath(path))


def is_under_root(path: str, root: str) -> bool:
    if not root:
        return False
    p = safe_realpath(path)
    r = safe_realpath(root)
    return p == r or p.startswith(r + os.sep)


def is_reparse_stat(stat_result) -> bool:
    attrs = getattr(stat_result, "st_file_attributes", 0)
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def is_reparse_or_symlink_stat(stat_result) -> bool:
    """Return whether a no-follow stat result describes a link/reparse point."""
    return stat.S_ISLNK(getattr(stat_result, "st_mode", 0)) or is_reparse_stat(
        stat_result
    )


def stat_no_follow(path: str | os.PathLike[str]) -> os.stat_result:
    """Read path metadata without following links, retrying through long_path.

    The ordinary path is attempted first. The extended Windows path is only
    tried when that lookup fails, so callers can reuse one metadata read for
    link/reparse checks, file type checks, and file attributes.
    """
    raw_path = os.fspath(path)
    candidates = [raw_path]
    try:
        extended_path = long_path(raw_path)
        if extended_path != raw_path:
            candidates.append(extended_path)
    except Exception:
        pass

    last_error: OSError | None = None
    for candidate in candidates:
        try:
            return os.stat(candidate, follow_symlinks=False)
        except OSError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise OSError(f"Unable to read path metadata: {raw_path!r}")


def is_reparse_or_symlink(path: str) -> bool:
    try:
        return is_reparse_or_symlink_stat(stat_no_follow(path))
    except Exception:
        return True
