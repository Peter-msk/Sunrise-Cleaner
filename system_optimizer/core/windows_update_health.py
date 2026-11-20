from __future__ import annotations

import os
import threading
from pathlib import Path

from system_optimizer.core.diagnostic_models import DiagnosticCheck
from system_optimizer.core.windows_query import run_quiet, system32_tool


def _service_state(name: str) -> DiagnosticCheck:
    if os.name != "nt":
        return DiagnosticCheck(f"service_{name}", name, "unsupported", "Windows에서만 지원")
    try:
        code, output = run_quiet([system32_tool("sc.exe"), "query", name], timeout=12)
    except Exception as exc:
        return DiagnosticCheck(f"service_{name}", name, "failed", str(exc))
    low = output.lower()
    if code == 0 and ("running" in low or "실행 중" in output):
        status, summary = "normal", "실행 중"
    elif code == 0 and ("stopped" in low or "중지" in output):
        status, summary = "observe", "중지 상태"
    else:
        status, summary = "warning", f"상태 조회 실패 또는 종료 코드 {code}"
    return DiagnosticCheck(f"service_{name}", name, status, summary, output[-1000:])


def _pending_reboot() -> DiagnosticCheck:
    if os.name != "nt":
        return DiagnosticCheck("pending_reboot", "재부팅 필요 상태", "unsupported", "Windows에서만 지원")
    try:
        import winreg
        paths = (
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
        )
        for path in paths:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ):
                    return DiagnosticCheck("pending_reboot", "재부팅 필요 상태", "observe", "업데이트 또는 구성요소 작업 후 재부팅 필요")
            except FileNotFoundError:
                continue
        return DiagnosticCheck("pending_reboot", "재부팅 필요 상태", "normal", "재부팅 대기 표시 없음")
    except Exception as exc:
        return DiagnosticCheck("pending_reboot", "재부팅 필요 상태", "unknown", f"조회하지 못함: {exc}")


def _update_cache_size(cancel_token: threading.Event) -> DiagnosticCheck:
    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    if not windir:
        return DiagnosticCheck("update_cache", "Windows Update 다운로드 캐시", "unknown", "Windows 경로 미확인")
    root = Path(windir) / "SoftwareDistribution" / "Download"
    if not root.exists():
        return DiagnosticCheck("update_cache", "Windows Update 다운로드 캐시", "normal", "캐시 폴더 없음")
    total = 0
    files = 0
    try:
        for current, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if not (Path(current) / name).is_symlink()]
            for name in names:
                if cancel_token.is_set() or files >= 50_000:
                    break
                try:
                    total += (Path(current) / name).stat().st_size
                    files += 1
                except OSError:
                    continue
            if cancel_token.is_set() or files >= 50_000:
                break
    except Exception as exc:
        return DiagnosticCheck("update_cache", "Windows Update 다운로드 캐시", "unknown", f"용량 조회 실패: {exc}")
    gb = total / (1024 ** 3)
    status = "observe" if gb >= 5 else "normal"
    return DiagnosticCheck("update_cache", "Windows Update 다운로드 캐시", status, f"{gb:.2f}GB / 파일 {files:,}개")


def collect_windows_update_health(cancel_token: threading.Event) -> tuple[DiagnosticCheck, ...]:
    return (
        _service_state("wuauserv"),
        _service_state("bits"),
        _pending_reboot(),
        _update_cache_size(cancel_token),
    )
