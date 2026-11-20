from __future__ import annotations

import os
import re
import threading
import time
from typing import Optional

from system_optimizer.core.disk_health import normalize_drive
from system_optimizer.core.storage_models import FragmentationInfo, SmartPredictiveInfo, TrimStatusInfo
from system_optimizer.core.windows_query import parse_wmic_list, run_cancellable, run_quiet, system32_tool


def _boolish(value: object) -> Optional[bool]:
    text = str(value or "").strip().lower()
    if text in {"true", "1", "yes", "예", "참"}:
        return True
    if text in {"false", "0", "no", "아니오", "거짓"}:
        return False
    return None


def query_smart_predictive_status(
    cancel_token: threading.Event,
) -> tuple[tuple[SmartPredictiveInfo, ...], str]:
    """Best-effort ATA/SATA SMART predictive-failure query.

    This uses the Windows WMI storage-driver provider only and never changes disk
    state. NVMe/USB bridges may not expose this provider; that is reported as a
    coverage limitation instead of being treated as healthy.
    """
    if os.name != "nt":
        return (), "Windows에서만 SMART 예측 상태를 조회할 수 있습니다."
    command = [
        system32_tool("wbem\\wmic.exe"),
        r"/namespace:\\root\wmi",
        "path",
        "MSStorageDriver_FailurePredictStatus",
        "get",
        "InstanceName,PredictFailure,Reason",
        "/format:list",
    ]
    result = run_cancellable(
        command,
        cancel_token,
        timeout_seconds=20.0,
        label="SMART 예측 실패 상태 조회",
    )
    if result.status != "completed" or result.return_code != 0:
        return (), result.output or result.status
    items: list[SmartPredictiveInfo] = []
    for record in parse_wmic_list(result.output):
        instance = record.get("instancename", "").strip()
        if not instance:
            continue
        predict = _boolish(record.get("predictfailure"))
        reason_text = str(record.get("reason", "") or "").strip()
        reason = None
        if reason_text:
            try:
                reason = int(reason_text, 0)
            except ValueError:
                match = re.search(r"\d+", reason_text)
                reason = int(match.group(0)) if match else None
        items.append(SmartPredictiveInfo(instance, predict, reason))
    if not items:
        return (), "SMART 예측 상태 공급자가 결과를 제공하지 않았습니다."
    return tuple(items), ""


def query_trim_status() -> tuple[tuple[TrimStatusInfo, ...], str]:
    """Read global DisableDeleteNotify state for NTFS/ReFS.

    DisableDeleteNotify=0 means delete notifications (TRIM/UNMAP) are enabled.
    This is a Windows/filesystem capability signal, not a direct media-health
    measurement, so it is reported separately from the health grade.
    """
    if os.name != "nt":
        return (), "Windows에서만 TRIM 상태를 조회할 수 있습니다."
    try:
        code, output = run_quiet(
            [system32_tool("fsutil.exe"), "behavior", "query", "DisableDeleteNotify"],
            timeout=12.0,
        )
    except Exception as exc:
        return (), str(exc)
    if code != 0:
        return (), output or f"fsutil 종료 코드 {code}"
    items: list[TrimStatusInfo] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or "DisableDeleteNotify" not in line:
            continue
        fs_match = re.match(r"\s*([A-Za-z0-9]+)\s+DisableDeleteNotify", line, re.IGNORECASE)
        value_match = re.search(r"=\s*([01])\b", line)
        if not fs_match:
            continue
        fs_name = fs_match.group(1).upper()
        value = int(value_match.group(1)) if value_match else None
        enabled = (value == 0) if value is not None else None
        if enabled is True:
            summary = "삭제 알림(TRIM/UNMAP) 사용 가능"
        elif enabled is False:
            summary = "삭제 알림(TRIM/UNMAP)이 비활성 상태"
        else:
            summary = "TRIM 상태를 해석하지 못했습니다."
        items.append(TrimStatusInfo(fs_name, value, enabled, summary))
    if not items:
        return (), output.strip() or "TRIM 상태 결과를 해석하지 못했습니다."
    return tuple(items), ""


def _parse_fragmented_percent(output: str) -> Optional[float]:
    candidates: list[float] = []
    for line in (output or "").splitlines():
        low = line.lower()
        if "fragment" not in low and "조각" not in line:
            continue
        for match in re.finditer(r"(\d+(?:[\.,]\d+)?)\s*%", line):
            try:
                candidates.append(float(match.group(1).replace(",", ".")))
            except ValueError:
                continue
    return candidates[-1] if candidates else None


def analyze_fragmentation(
    drive: str,
    cancel_token: threading.Event,
) -> FragmentationInfo:
    """Run Windows defrag analysis-only mode (/A /V); never optimizes the drive."""
    target = normalize_drive(drive)
    if os.name != "nt":
        return FragmentationInfo(target, "unsupported", None, "Windows에서만 조각화 분석을 실행할 수 있습니다.")
    started = time.monotonic()
    result = run_cancellable(
        [system32_tool("defrag.exe"), target, "/A", "/V"],
        cancel_token,
        timeout_seconds=900.0,
        label=f"{target} 조각화 읽기 전용 분석",
    )
    elapsed = time.monotonic() - started
    if result.status != "completed":
        return FragmentationInfo(target, result.status, None, "조각화 분석을 완료하지 못했습니다.", result.output, elapsed)
    if result.return_code != 0:
        return FragmentationInfo(target, "failed", None, f"조각화 분석 종료 코드 {result.return_code}", result.output, elapsed)
    percent = _parse_fragmented_percent(result.output)
    if percent is None:
        summary = "조각화 분석은 완료됐지만 비율을 해석하지 못했습니다."
        status = "completed"
    elif percent >= 20.0:
        summary = f"조각화 지표 {percent:.1f}%로 확인 필요"
        status = "warning"
    elif percent >= 10.0:
        summary = f"조각화 지표 {percent:.1f}%로 관찰 필요"
        status = "observe"
    else:
        summary = f"조각화 지표 {percent:.1f}%"
        status = "healthy"
    return FragmentationInfo(target, status, percent, summary, result.output[-6000:], elapsed)
