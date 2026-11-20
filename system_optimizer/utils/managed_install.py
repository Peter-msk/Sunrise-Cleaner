from __future__ import annotations

"""Managed runtime placement for the Cleaner onefile distribution."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from system_optimizer.config import APP_VERSION, OFFICIAL_RELEASE_EXE_NAME
from system_optimizer.core.update import parse_version
from system_optimizer.utils.group_paths import (
    is_within,
    per_user_program_root,
    program_files_product_root,
)
from system_optimizer.utils.paths import get_app_state_dir

INSTALL_STATE_FILE = "managed_install_v1.json"
PROGRAM_INSTALL_STATE_FILE = ".sunrise_install.json"


@dataclass(frozen=True)
class ManagedInstallResult:
    managed: bool
    relaunched: bool
    path: str
    detail: str = ""


def canonical_per_user_executable() -> Path:
    return per_user_program_root() / OFFICIAL_RELEASE_EXE_NAME


def _install_state_path() -> Path:
    return Path(get_app_state_dir()) / INSTALL_STATE_FILE


def _read_installed_version() -> str:
    for candidate in (per_user_program_root() / PROGRAM_INSTALL_STATE_FILE, _install_state_path()):
        try:
            raw = json.loads(candidate.read_text(encoding="utf-8"))
            version = str(raw.get("version", "")).strip()
            if version:
                return version
        except (OSError, ValueError, TypeError):
            continue
    return ""


def _write_install_state(executable: Path) -> None:
    payload = {
        "schema": 1,
        "version": APP_VERSION,
        "executable": str(executable),
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    targets = [_install_state_path()]
    if is_within(executable, per_user_program_root()):
        targets.append(executable.parent / PROGRAM_INSTALL_STATE_FILE)
    for target in targets:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + ".tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, target)
        except OSError:
            if target == targets[0]:
                raise


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_managed_executable(path: Path) -> bool:
    return is_within(path, per_user_program_root()) or is_within(path, program_files_product_root())


def ensure_managed_runtime_location(arguments: list[str]) -> ManagedInstallResult:
    """Place a frozen onefile build under the Sunrise Group program namespace.

    Source execution and build smoke modes are intentionally untouched.  A
    managed copy never overwrites a newer installed version with an older EXE.
    """
    if not bool(getattr(sys, "frozen", False)):
        return ManagedInstallResult(False, False, "", "source-run")

    source = Path(sys.executable).resolve()
    if source.name.lower() != OFFICIAL_RELEASE_EXE_NAME.lower():
        return ManagedInstallResult(False, False, str(source), "unexpected-exe-name")

    if is_managed_executable(source):
        _write_install_state(source)
        return ManagedInstallResult(True, False, str(source), "already-managed")

    target = canonical_per_user_executable()
    target.parent.mkdir(parents=True, exist_ok=True)

    installed_version = _read_installed_version()
    if target.is_file() and installed_version:
        try:
            if parse_version(installed_version) > parse_version(APP_VERSION):
                subprocess.Popen([str(target), *arguments], cwd=str(target.parent), close_fds=True)
                return ManagedInstallResult(True, True, str(target), "newer-managed-copy-kept")
        except ValueError:
            pass

    same_file = False
    if target.is_file():
        try:
            same_file = target.stat().st_size == source.stat().st_size and _sha256(target) == _sha256(source)
        except OSError:
            same_file = False

    if not same_file:
        temporary = target.with_suffix(target.suffix + ".installing")
        try:
            shutil.copy2(source, temporary)
            if temporary.stat().st_size != source.stat().st_size or _sha256(temporary) != _sha256(source):
                raise OSError("managed executable verification failed")
            os.replace(temporary, target)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    _write_install_state(target)
    subprocess.Popen([str(target), *arguments], cwd=str(target.parent), close_fds=True)
    return ManagedInstallResult(True, True, str(target), "installed-and-relaunched")
