from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from system_optimizer.core.diagnostic_models import DiagnosticCheck


@dataclass(frozen=True)
class StartupEntry:
    name: str
    command: str
    source: str
    target_path: str
    exists: bool


def _extract_executable(command: str) -> str:
    value = os.path.expandvars(command.strip())
    if value.startswith('"'):
        end = value.find('"', 1)
        return value[1:end] if end > 1 else value.strip('"')
    match = re.match(r"([^\s]+?\.(?:exe|com|bat|cmd|ps1))\b", value, flags=re.I)
    return match.group(1) if match else value.split(" ", 1)[0]


def _registry_entries() -> list[StartupEntry]:
    if os.name != "nt":
        return []
    try:
        import winreg
    except Exception:
        return []
    entries: list[StartupEntry] = []
    keys = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKCU Run"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKLM Run"),
    )
    views = [0, getattr(winreg, "KEY_WOW64_64KEY", 0), getattr(winreg, "KEY_WOW64_32KEY", 0)]
    seen: set[tuple[str, str]] = set()
    for hive, key_path, label in keys:
        for view in views:
            try:
                with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view) as key:
                    count = winreg.QueryInfoKey(key)[1]
                    for index in range(count):
                        name, command, _ = winreg.EnumValue(key, index)
                        command = str(command)
                        target = _extract_executable(command)
                        marker = (name.lower(), target.lower())
                        if marker in seen:
                            continue
                        seen.add(marker)
                        entries.append(StartupEntry(name, command, f"{label}/{view}", target, Path(target).exists()))
            except OSError:
                continue
    return entries


def _folder_entries() -> list[StartupEntry]:
    entries: list[StartupEntry] = []
    roots = []
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    if appdata:
        roots.append((Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup", "사용자 Startup"))
    if programdata:
        roots.append((Path(programdata) / "Microsoft/Windows/Start Menu/Programs/StartUp", "공용 Startup"))
    for root, label in roots:
        if not root.exists():
            continue
        try:
            for path in root.iterdir():
                if path.is_file():
                    entries.append(StartupEntry(path.stem, str(path), label, str(path), True))
        except OSError:
            continue
    return entries


def collect_startup_entries() -> tuple[StartupEntry, ...]:
    items = [*_registry_entries(), *_folder_entries()]
    items.sort(key=lambda item: (not item.exists, item.name.lower()))
    return tuple(items)


def analyze_startup_entries(entries: tuple[StartupEntry, ...]) -> tuple[DiagnosticCheck, ...]:
    if os.name != "nt" and not entries:
        return (DiagnosticCheck("startup", "시작프로그램 분석", "unsupported", "Windows에서만 지원"),)
    missing = [item for item in entries if not item.exists]
    duplicates: dict[str, int] = {}
    for item in entries:
        key = item.target_path.lower()
        duplicates[key] = duplicates.get(key, 0) + 1
    duplicate_count = sum(1 for count in duplicates.values() if count > 1)
    status = "warning" if missing else ("observe" if duplicate_count else "normal")
    summary = f"시작 항목 {len(entries)}개 / 대상 없음 {len(missing)}개 / 중복 실행경로 {duplicate_count}개"
    detail_lines = [f"- {item.name}: {item.target_path} ({item.source})" for item in missing[:20]]
    return (DiagnosticCheck("startup", "시작프로그램 분석", status, summary, "\n".join(detail_lines)),)
