from __future__ import annotations

"""Canonical Sunrise Group filesystem layout.

All Sunrise Group products live below a shared vendor folder.  Packaging mode
(onefile/onedir/installer) changes the deployment mechanism, not the namespace.
"""

import os
from pathlib import Path

from system_optimizer.config import GROUP_FOLDER_NAME, PRODUCT_FOLDER_NAME


def _home_local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def _home_roaming_appdata() -> Path:
    return Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))


def local_group_root() -> Path:
    return _home_local_appdata() / GROUP_FOLDER_NAME


def local_product_data_root() -> Path:
    return local_group_root() / PRODUCT_FOLDER_NAME


def roaming_group_root() -> Path:
    return _home_roaming_appdata() / GROUP_FOLDER_NAME


def roaming_product_data_root() -> Path:
    return roaming_group_root() / PRODUCT_FOLDER_NAME


def per_user_programs_group_root() -> Path:
    return _home_local_appdata() / "Programs" / GROUP_FOLDER_NAME


def per_user_program_root() -> Path:
    return per_user_programs_group_root() / PRODUCT_FOLDER_NAME


def program_files_group_root() -> Path:
    base = os.environ.get("ProgramFiles") or os.environ.get("PROGRAMFILES") or r"C:\Program Files"
    return Path(base) / GROUP_FOLDER_NAME


def program_files_product_root() -> Path:
    return program_files_group_root() / PRODUCT_FOLDER_NAME


def legacy_local_product_root() -> Path:
    """Pre-v3.7.7 Cleaner user-data root retained only for migration."""
    return _home_local_appdata() / PRODUCT_FOLDER_NAME


def legacy_roaming_product_root() -> Path:
    return _home_roaming_appdata() / PRODUCT_FOLDER_NAME


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except (OSError, ValueError):
        return False
