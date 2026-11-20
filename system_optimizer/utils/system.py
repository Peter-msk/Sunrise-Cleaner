from __future__ import annotations

# Backward-compatible facade. New code should import from the focused modules below.
from system_optimizer.utils.filesystem import (
    FILE_ATTRIBUTE_REPARSE_POINT,
    format_size,
    is_reparse_or_symlink,
    is_reparse_stat,
    is_under_root,
    long_path,
    safe_exists,
    safe_realpath,
)
from system_optimizer.utils.paths import get_app_log_dir, get_desktop_path, open_folder, open_web_url, write_crash_log
from system_optimizer.utils.platform import is_admin, is_windows, show_fatal_error
from system_optimizer.utils.processes import get_running_process_tokens, name_to_tokens
from system_optimizer.utils.resources import app_base_dir, build_icon_photo, first_existing_resource, resource_path, try_apply_window_icon

__all__ = [
    "FILE_ATTRIBUTE_REPARSE_POINT",
    "app_base_dir",
    "build_icon_photo",
    "first_existing_resource",
    "format_size",
    "get_app_log_dir",
    "get_desktop_path",
    "get_running_process_tokens",
    "is_admin",
    "is_reparse_or_symlink",
    "is_reparse_stat",
    "is_under_root",
    "is_windows",
    "long_path",
    "name_to_tokens",
    "open_folder",
    "open_web_url",
    "resource_path",
    "safe_exists",
    "safe_realpath",
    "show_fatal_error",
    "try_apply_window_icon",
    "write_crash_log",
]
