from __future__ import annotations

import os
import threading
from typing import Callable

from system_optimizer.core.diagnostic_models import DiagnosticCheck
from system_optimizer.core.windows_query import CommandResult, run_cancellable, system32_tool

ProgressCB = Callable[[float, str], None]


def _permission_denied(code: int, output: str) -> bool:
    low = (output or "").casefold()
    return code in {5, 740} or any(
        token in low
        for token in ("access is denied", "access denied", "requires elevation", "액세스가 거부", "권한이 없습니다", "winerror 5", "winerror 740")
    )


def _classify_dism(code: int, output: str, status: str, elapsed: float) -> DiagnosticCheck:
    low = output.lower()
    if status in {"cancelled", "timeout", "failed"}:
        return DiagnosticCheck("dism_scanhealth", "Windows 구성요소 저장소", status, output[-500:] or status, elapsed_seconds=elapsed)
    if _permission_denied(code, output):
        return DiagnosticCheck(
            "dism_scanhealth", "Windows 구성요소 저장소", "permission_denied",
            "현재 프로그램 권한으로 Windows가 검사를 거부했습니다. 관리자 권한을 요청하지 않았습니다.",
            output[-1500:], True, elapsed,
        )
    if code == 0 and ("no component store corruption" in low or "구성 요소 저장소 손상이 검색되지" in output):
        state, summary = "normal", "구성요소 저장소 손상 없음"
    elif code == 0 and ("repairable" in low or "복구할 수" in output):
        state, summary = "warning", "복구 가능한 구성요소 저장소 손상 감지"
    elif code == 0:
        state, summary = "observe", "검사는 완료됐으나 결과 문구를 확정하지 못함"
    else:
        state, summary = "warning", f"DISM 검사 종료 코드 {code}"
    return DiagnosticCheck("dism_scanhealth", "Windows 구성요소 저장소", state, summary, output[-1500:], True, elapsed)


def _classify_sfc(code: int, output: str, status: str, elapsed: float) -> DiagnosticCheck:
    low = output.lower()
    if status in {"cancelled", "timeout", "failed"}:
        return DiagnosticCheck("sfc_verifyonly", "보호된 시스템 파일", status, output[-500:] or status, elapsed_seconds=elapsed)
    if _permission_denied(code, output):
        return DiagnosticCheck(
            "sfc_verifyonly", "보호된 시스템 파일", "permission_denied",
            "현재 프로그램 권한으로 Windows가 검사를 거부했습니다. 관리자 권한을 요청하지 않았습니다.",
            output[-1500:], True, elapsed,
        )
    if code == 0 and ("did not find any integrity violations" in low or "무결성 위반을 발견하지" in output):
        state, summary = "normal", "보호된 시스템 파일 무결성 이상 없음"
    elif "found corrupt files" in low or "손상된 파일을 발견" in output:
        state, summary = "warning", "손상된 보호 시스템 파일 감지"
    elif code == 0:
        state, summary = "observe", "검사는 완료됐으나 결과 문구를 확정하지 못함"
    else:
        state, summary = "warning", f"SFC 검사 종료 코드 {code}"
    return DiagnosticCheck("sfc_verifyonly", "보호된 시스템 파일", state, summary, output[-1500:], True, elapsed)


def run_system_integrity_checks(
    cancel_token: threading.Event,
    progress_cb: ProgressCB | None = None,
) -> tuple[DiagnosticCheck, ...]:
    """Attempt read-only DISM/SFC diagnostics with the current process token.

    The app does not relaunch with elevated rights. If Windows denies a command,
    the result is reported as ``permission_denied`` and later checks continue
    where possible.
    """
    if os.name != "nt":
        return (DiagnosticCheck("system_integrity", "Windows 시스템 무결성", "unsupported", "Windows에서만 지원"),)
    dism = run_cancellable(
        [system32_tool("dism.exe"), "/Online", "/Cleanup-Image", "/ScanHealth"],
        cancel_token,
        timeout_seconds=25 * 60,
        label="DISM /ScanHealth",
        progress_cb=progress_cb,
    )
    dism_check = _classify_dism(dism.return_code, dism.output, dism.status, dism.elapsed_seconds)
    if cancel_token.is_set():
        return (dism_check,)
    sfc = run_cancellable(
        [system32_tool("sfc.exe"), "/verifyonly"],
        cancel_token,
        timeout_seconds=25 * 60,
        label="SFC /verifyonly",
        progress_cb=progress_cb,
    )
    return (
        dism_check,
        _classify_sfc(sfc.return_code, sfc.output, sfc.status, sfc.elapsed_seconds),
    )


def run_system_file_repair(cancel_token: threading.Event, progress_cb: ProgressCB | None = None) -> CommandResult:
    """Attempt SFC /scannow with the current token; never request elevation."""
    if os.name != "nt":
        return CommandResult(1, "Windows에서만 시스템 파일 복구를 실행할 수 있습니다.", 0.0, "unsupported")
    return run_cancellable(
        [system32_tool("sfc.exe"), "/scannow"],
        cancel_token,
        timeout_seconds=25 * 60,
        label="SFC /scannow 시스템 파일 검사·복구",
        progress_cb=progress_cb,
    )
