from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Iterable, Optional, Tuple

from system_optimizer.config import ACTIVEX_INSTALL_OLD_DAYS, ACTIVEX_LAST_USED_OLD_DAYS
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import safe_exists, safe_realpath

try:
    import winreg  # type: ignore
except ImportError:  # pragma: no cover - Windows-only dependency
    winreg = None


_DISTRIBUTION_UNITS = r"SOFTWARE\Microsoft\Code Store Database\Distribution Units"
_CLASSES_CLSID = r"SOFTWARE\Classes\CLSID"
_EXT_STATS = r"Software\Microsoft\Windows\CurrentVersion\Ext\Stats"
_GUID_RE = re.compile(r"^\{[0-9A-Fa-f-]{36}\}$")
_ORPHAN_EXTENSIONS = {".ocx", ".dll", ".inf", ".osd"}
_ORPHAN_MAX_DEPTH = 2


@dataclass(frozen=True)
class ActiveXRecord:
    clsid: str
    name: str
    binary_path: str = ""
    codebase: str = ""
    installed_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    registry_source: str = ""
    registry_view: str = "default"


def _read_value(key, name: str = "") -> object | None:  # type: ignore[no-untyped-def]
    try:
        return winreg.QueryValueEx(key, name)[0]
    except Exception:
        return None


def _value_to_datetime(value: object | None) -> Optional[datetime]:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, bytes) and len(value) >= 8:
            value = int.from_bytes(value[:8], byteorder="little", signed=False)
        if isinstance(value, int):
            if value > 10_000_000_000_000:
                unix_seconds = (value - 116444736000000000) / 10_000_000
                return datetime.fromtimestamp(unix_seconds, tz=timezone.utc).astimezone().replace(tzinfo=None)
            if value > 1_000_000_000:
                return datetime.fromtimestamp(value)
        text = str(value).strip()
        digits = re.sub(r"\D", "", text)
        if len(digits) >= 14:
            return datetime.strptime(digits[:14], "%Y%m%d%H%M%S")
        if len(digits) >= 8:
            return datetime.strptime(digits[:8], "%Y%m%d")
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def _clean_binary_path(value: object | None) -> str:
    text = os.path.expandvars(str(value or "").strip())
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 1:
            return text[1:end].strip()
    text = text.strip('"')
    # InprocServer32 normally contains only a file path. Preserve paths with spaces;
    # remove only a clearly appended command-line suffix after a known binary extension.
    match = re.match(r"(?i)^(.*?\.(?:dll|ocx))(?:\s+.*)?$", text)
    return (match.group(1) if match else text).strip().strip('"')


def _file_reference_date(path: str) -> Optional[datetime]:
    if not path or not safe_exists(path):
        return None
    try:
        stat = os.stat(path, follow_symlinks=False)
        return datetime.fromtimestamp(max(float(stat.st_ctime), float(stat.st_mtime)))
    except Exception:
        return None


def _query_ext_stats_last_used(clsid: str) -> Optional[datetime]:
    if winreg is None:
        return None
    base = f"{_EXT_STATS}\\{clsid}"
    best: Optional[datetime] = None
    for suffix in ("iexplore", ""):
        path = f"{base}\\{suffix}" if suffix else base
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
                for name in ("Time", "LastUsedTime", "LastAccessTime", "LastRunTime"):
                    parsed = _value_to_datetime(_read_value(key, name))
                    if parsed and (best is None or parsed > best):
                        best = parsed
        except Exception:
            continue
    return best


def _registry_views() -> Tuple[int, ...]:
    if winreg is None:
        return ()
    views = [0]
    for name in ("KEY_WOW64_64KEY", "KEY_WOW64_32KEY"):
        value = int(getattr(winreg, name, 0) or 0)
        if value and value not in views:
            views.append(value)
    return tuple(views)


def _registry_view_name(view: int) -> str:
    if winreg is None:
        return "default"
    if view == int(getattr(winreg, "KEY_WOW64_64KEY", -1)):
        return "64-bit"
    if view == int(getattr(winreg, "KEY_WOW64_32KEY", -2)):
        return "32-bit"
    return "default"


def _read_clsid_metadata(hive, clsid: str, view: int) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    if winreg is None:
        return "", ""
    path = f"{_CLASSES_CLSID}\\{clsid}"
    name = ""
    binary = ""
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as key:
            name = str(_read_value(key, "") or "").strip()
    except Exception:
        pass
    try:
        with winreg.OpenKey(hive, path + r"\InprocServer32", 0, winreg.KEY_READ | view) as key:
            binary = _clean_binary_path(_read_value(key, ""))
    except Exception:
        pass
    return name, binary


def _enumerate_distribution_units(cancel_token: threading.Event) -> Iterable[ActiveXRecord]:
    if winreg is None:
        return []
    records: list[ActiveXRecord] = []
    seen: set[tuple[str, str, str]] = set()
    for hive, hive_name in ((winreg.HKEY_LOCAL_MACHINE, "HKLM"), (winreg.HKEY_CURRENT_USER, "HKCU")):
        for view in _registry_views():
            if cancel_token.is_set():
                return records
            try:
                with winreg.OpenKey(hive, _DISTRIBUTION_UNITS, 0, winreg.KEY_READ | view) as root:
                    count = winreg.QueryInfoKey(root)[0]
                    for index in range(count):
                        if cancel_token.is_set():
                            return records
                        try:
                            clsid = str(winreg.EnumKey(root, index)).strip()
                            if not _GUID_RE.fullmatch(clsid):
                                continue
                            with winreg.OpenKey(root, clsid, 0, winreg.KEY_READ | view) as key:
                                display = str(_read_value(key, "DisplayName") or _read_value(key, "") or "").strip()
                                codebase = str(_read_value(key, "CODEBASE") or "").strip()
                                try:
                                    key_last_write = winreg.QueryInfoKey(key)[2]
                                except Exception:
                                    key_last_write = None
                                installed = _value_to_datetime(
                                    _read_value(key, "InstallDate")
                                    or _read_value(key, "InstalledDate")
                                    or _read_value(key, "LastModified")
                                    or key_last_write
                                )
                            clsid_name, binary = _read_clsid_metadata(hive, clsid, view)
                            display = display or clsid_name or f"ActiveX {clsid}"
                            installed = installed or _file_reference_date(binary)
                            last_used = _query_ext_stats_last_used(clsid)
                            view_name = _registry_view_name(view)
                            identity = (clsid.lower(), safe_realpath(binary).lower() if binary else "", view_name)
                            if identity in seen:
                                continue
                            seen.add(identity)
                            records.append(
                                ActiveXRecord(
                                    clsid=clsid,
                                    name=display,
                                    binary_path=binary,
                                    codebase=codebase,
                                    installed_at=installed,
                                    last_used_at=last_used,
                                    registry_source=f"{hive_name}\\{_DISTRIBUTION_UNITS}\\{clsid}",
                                    registry_view=view_name,
                                )
                            )
                        except Exception:
                            continue
            except Exception:
                continue
    return records


def _enumerate_all_inproc_paths(cancel_token: threading.Event) -> set[str]:
    """Collect every CLSID InprocServer32 path across HKLM/HKCU and 32/64-bit views.

    This is read-only and exists solely to avoid treating a still-registered COM
    component as an orphan merely because Distribution Units metadata is absent.
    """
    if winreg is None:
        return set()
    paths: set[str] = set()
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in _registry_views():
            if cancel_token.is_set():
                return paths
            try:
                with winreg.OpenKey(hive, _CLASSES_CLSID, 0, winreg.KEY_READ | view) as root:
                    count = winreg.QueryInfoKey(root)[0]
                    for index in range(count):
                        if cancel_token.is_set():
                            return paths
                        try:
                            clsid = winreg.EnumKey(root, index)
                            with winreg.OpenKey(root, clsid + r"\InprocServer32", 0, winreg.KEY_READ | view) as key:
                                binary = _clean_binary_path(_read_value(key, ""))
                            if binary:
                                paths.add(safe_realpath(binary).lower())
                        except Exception:
                            continue
            except Exception:
                continue
    return paths


def _downloaded_program_roots() -> tuple[str, ...]:
    roots: list[str] = []
    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    local = os.environ.get("LOCALAPPDATA")
    if windir:
        roots.append(safe_realpath(os.path.join(windir, "Downloaded Program Files")))
    if local:
        roots.append(safe_realpath(os.path.join(local, "Downloaded Program Files")))
    return tuple(dict.fromkeys(root for root in roots if root))


def is_safe_activex_unregister_path(path: str) -> bool:
    if not path or not safe_exists(path) or os.path.islink(path):
        return False
    if os.path.splitext(path)[1].lower() not in {".ocx", ".dll"}:
        return False
    real = safe_realpath(path)
    for root in _downloaded_program_roots():
        try:
            if os.path.commonpath([real, root]) == root and real != root:
                return True
        except (ValueError, OSError):
            continue
    return False


def classify_activex_record(record: ActiveXRecord, now: Optional[datetime] = None) -> tuple[bool, str]:
    now = now or datetime.now()
    last_used_days = max(0, (now - record.last_used_at).days) if record.last_used_at else None
    installed_days = max(0, (now - record.installed_at).days) if record.installed_at else None

    if last_used_days is not None:
        if last_used_days < ACTIVEX_LAST_USED_OLD_DAYS:
            return False, f"최근 사용 확인({last_used_days}일 전)"
        return True, f"마지막 사용 후 {last_used_days}일 경과"

    # Usage telemetry is frequently unavailable on modern Windows. A known recent
    # installation must be protected; unknown installation dates remain review
    # candidates because the user explicitly requested items with no last-used date.
    if installed_days is None:
        return True, "마지막 사용일과 설치 기준일을 확인할 수 없음"
    if installed_days >= ACTIVEX_INSTALL_OLD_DAYS:
        return True, f"마지막 사용일 없음 / 설치 기준 {installed_days}일 경과"
    return False, f"마지막 사용일 없음 / 설치 {installed_days}일 경과(노후 기준 미달)"


def build_activex_cleanup_candidates(cancel_token: threading.Event) -> list[CleanupCandidate]:
    candidates: Dict[str, CleanupCandidate] = {}
    for record in _enumerate_distribution_units(cancel_token):
        if cancel_token.is_set():
            break
        include, reason = classify_activex_record(record)
        if not include:
            continue
        removable = is_safe_activex_unregister_path(record.binary_path)
        target = record.binary_path or f"ActiveX::{record.clsid}"
        try:
            binary_size = os.path.getsize(record.binary_path) if record.binary_path and safe_exists(record.binary_path) else 0
        except OSError:
            binary_size = 0
        date_bits = [
            "마지막 사용 " + record.last_used_at.strftime("%Y-%m-%d") if record.last_used_at else "마지막 사용일 없음"
        ]
        if record.installed_at:
            date_bits.append("설치/파일 기준 " + record.installed_at.strftime("%Y-%m-%d"))
        display = f"{record.name} | CLSID {record.clsid} | {record.registry_view}"
        if record.binary_path:
            display += f" | {record.binary_path}"
        candidate = CleanupCandidate(
            category="노후 ActiveX 제거 후보",
            path=target,
            size=binary_size,
            reason=f"{reason} / {' / '.join(date_bits)}",
            source=f"{record.registry_source} [{record.registry_view}]",
            selected_by_default=False,
            allow_under_protected=removable,
            deletion_scope="activex_unregister" if removable else "activex_review_only",
            requires_admin=True,
            warning=(
                "선택 시 Windows regsvr32 등록 해제가 성공한 경우에만 Downloaded Program Files의 해당 OCX/DLL을 제거합니다. "
                "직접 레지스트리 삭제는 수행하지 않습니다. 업무용 사이트 사용 여부를 반드시 확인하세요."
                if removable
                else "자동 안전 제거 경로가 없거나 바이너리를 확인할 수 없어 목록에만 표시합니다. 공급사 제거 도구나 Windows 설정에서 수동 제거하세요."
            ),
            display_path=display,
            unavailable_reason_cache="" if removable else "자동 안전 제거 경로 없음: 수동 제거 필요",
        )
        key = record.clsid.lower() + "|" + safe_realpath(record.binary_path or target).lower() + "|" + record.registry_view
        candidates[key] = candidate
    result = list(candidates.values())
    result.sort(key=lambda item: item.reason, reverse=True)
    return result


def _pe_machine(path: str) -> int:
    try:
        with open(path, "rb") as stream:
            if stream.read(2) != b"MZ":
                return 0
            stream.seek(0x3C)
            offset_raw = stream.read(4)
            if len(offset_raw) != 4:
                return 0
            stream.seek(int.from_bytes(offset_raw, "little", signed=False))
            if stream.read(4) != b"PE\0\0":
                return 0
            machine_raw = stream.read(2)
            return int.from_bytes(machine_raw, "little", signed=False) if len(machine_raw) == 2 else 0
    except Exception:
        return 0


def _registrar_candidates(path: str) -> tuple[str, ...]:
    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT") or r"C:\Windows"
    system32 = os.path.join(windir, "System32", "regsvr32.exe")
    syswow64 = os.path.join(windir, "SysWOW64", "regsvr32.exe")
    machine = _pe_machine(path)
    if machine == 0x014C and safe_exists(syswow64):
        ordered = [syswow64, system32]
    elif machine in {0x8664, 0xAA64}:
        ordered = [system32, syswow64]
    else:
        ordered = [system32, syswow64]
    result: list[str] = []
    for item in ordered:
        if safe_exists(item) and item not in result:
            result.append(item)
    return tuple(result or ["regsvr32.exe"])


def unregister_activex_control(path: str) -> tuple[bool, str]:
    """Unregister one downloaded control using only the fixed Windows registrar."""
    if os.name != "nt":
        return False, "Windows 전용 ActiveX 등록 해제 기능입니다."
    if not is_safe_activex_unregister_path(path):
        return False, "허용된 Downloaded Program Files ActiveX 경로가 아닙니다."
    import subprocess

    failures: list[str] = []
    for registrar in _registrar_candidates(path):
        try:
            completed = subprocess.run(
                [registrar, "/u", "/s", path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                check=False,
                shell=False,
                creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
            )
            text = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
            if completed.returncode == 0:
                return True, f"ActiveX 등록 해제 완료({os.path.basename(os.path.dirname(registrar)) or 'Windows'})"
            failures.append(f"{registrar}: 코드 {completed.returncode} / {text or '상세 메시지 없음'}")
        except Exception as exc:
            failures.append(f"{registrar}: {exc}")
    return False, "ActiveX 등록 해제 실패: " + " | ".join(failures)


def build_orphan_downloaded_program_candidates(
    cancel_token: threading.Event,
    registered_paths: Optional[set[str]] = None,
    clsid_paths: Optional[set[str]] = None,
    roots: Optional[tuple[str, ...]] = None,
    now: Optional[datetime] = None,
) -> list[CleanupCandidate]:
    """Return conservative, review-only orphan file candidates.

    A file is shown only when it is at least 365 days old and absent from both
    Distribution Units and every CLSID/InprocServer32 view. It is never directly
    deletable by Sunrise Cleaner because an external installer may still own it.
    """
    if os.name != "nt" and roots is None:
        return []
    now = now or datetime.now()
    if registered_paths is None:
        registered_paths = {
            safe_realpath(record.binary_path).lower()
            for record in _enumerate_distribution_units(cancel_token)
            if record.binary_path
        }
    if clsid_paths is None:
        clsid_paths = _enumerate_all_inproc_paths(cancel_token)
    referenced_paths = {safe_realpath(path).lower() for path in registered_paths | clsid_paths if path}

    candidates: list[CleanupCandidate] = []
    seen: set[str] = set()
    for root in roots or _downloaded_program_roots():
        if cancel_token.is_set():
            break
        root = safe_realpath(root)
        if not safe_exists(root) or os.path.islink(root):
            continue
        root_depth = root.rstrip("\\/").count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root):
            if cancel_token.is_set():
                break
            if dirpath.count(os.sep) - root_depth >= _ORPHAN_MAX_DEPTH:
                dirnames[:] = []
            dirnames[:] = [name for name in dirnames if not os.path.islink(os.path.join(dirpath, name))]
            for file_name in filenames:
                if cancel_token.is_set():
                    break
                path = os.path.join(dirpath, file_name)
                try:
                    if os.path.islink(path) or os.path.splitext(file_name)[1].lower() not in _ORPHAN_EXTENSIONS:
                        continue
                    real = safe_realpath(path).lower()
                    if real in referenced_paths or real in seen:
                        continue
                    reference_date = _file_reference_date(path)
                    if reference_date is None:
                        continue
                    age_days = max(0, (now - reference_date).days)
                    if age_days < ACTIVEX_INSTALL_OLD_DAYS:
                        continue
                    seen.add(real)
                    try:
                        size = os.path.getsize(path)
                    except OSError:
                        size = 0
                    candidates.append(
                        CleanupCandidate(
                            category="ActiveX 고아 파일 검토 후보",
                            path=path,
                            size=size,
                            reason=(
                                f"파일 기준 {age_days}일 경과 / Distribution Units 및 CLSID InprocServer32 전체 역참조 없음"
                            ),
                            source=root,
                            selected_by_default=False,
                            allow_under_protected=False,
                            deletion_scope="activex_review_only",
                            requires_admin=False,
                            warning=(
                                "오래된 미참조 파일로 추정되지만 다른 설치 프로그램이 소유할 가능성이 있어 자동 삭제하지 않습니다. "
                                "파일 속성·공급사를 확인한 뒤 수동 제거하세요."
                            ),
                            display_path=path,
                            unavailable_reason_cache="안전정책상 검토 전용: 자동 삭제하지 않음",
                        )
                    )
                except Exception:
                    continue
    candidates.sort(key=lambda item: item.size, reverse=True)
    return candidates
