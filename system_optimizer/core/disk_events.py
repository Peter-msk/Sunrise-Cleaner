from __future__ import annotations

import os
import re
import threading
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Callable, Optional

from system_optimizer.core.storage_models import DiskEventRecord, DiskEventSummary
from system_optimizer.core.windows_query import run_cancellable, system32_tool

EventProgressCB = Callable[[float, str], None]


_EVENT_RISK = {
    ("disk", 7): ("high", "불량 블록 또는 읽기 불가 블록 징후"),
    ("disk", 51): ("medium", "페이지 I/O 오류 또는 저장장치 I/O 지연"),
    ("disk", 153): ("medium", "저장장치 I/O가 재시도됨"),
    ("ntfs", 55): ("high", "NTFS 파일시스템 손상 징후"),
    ("microsoft-windows-ntfs", 55): ("high", "NTFS 파일시스템 손상 징후"),
    ("microsoft-windows-ntfs", 98): ("medium", "NTFS 볼륨 검사 또는 복구 필요 징후"),
    ("storahci", 129): ("medium", "SATA/AHCI 저장장치 리셋 또는 응답 지연"),
    ("stornvme", 129): ("medium", "NVMe 저장장치 리셋 또는 응답 지연"),
    ("storport", 129): ("medium", "스토리지 포트/장치 리셋 또는 응답 지연"),
}


def _classify_event_risk(provider: str, event_id: int) -> tuple[str, str]:
    key = (str(provider or "").strip().lower(), int(event_id or 0))
    return _EVENT_RISK.get(key, ("unknown", ""))

_STORAGE_PROVIDERS = (
    "disk",
    "Ntfs",
    "Microsoft-Windows-Ntfs",
    "storahci",
    "stornvme",
    "storport",
    "volmgr",
    "volsnap",
    "Microsoft-Windows-Kernel-PnP",
)


def _event_xpath(lookback_days: int) -> str:
    milliseconds = max(1, int(lookback_days)) * 24 * 60 * 60 * 1000
    providers = " or ".join(f"Provider[@Name='{name}']" for name in _STORAGE_PROVIDERS)
    return (
        "*[System[(Level=1 or Level=2 or Level=3) "
        f"and TimeCreated[timediff(@SystemTime) <= {milliseconds}] and ({providers})]]"
    )


def _parse_event_xml(output: str) -> tuple[DiskEventRecord, ...]:
    cleaned = re.sub(r"<\?xml[^>]*\?>", "", (output or "").replace("\ufeff", "")).strip()
    if not cleaned:
        return ()
    try:
        root = ET.fromstring(f"<Events>{cleaned}</Events>")
    except ET.ParseError:
        return ()
    ns = {"e": "http://schemas.microsoft.com/win/2004/08/events/event"}
    records: list[DiskEventRecord] = []
    for event in root.findall(".//e:Event", ns):
        system = event.find("e:System", ns)
        if system is None:
            continue
        provider_node = system.find("e:Provider", ns)
        event_id_node = system.find("e:EventID", ns)
        level_node = system.find("e:Level", ns)
        time_node = system.find("e:TimeCreated", ns)
        record_node = system.find("e:EventRecordID", ns)
        provider = provider_node.attrib.get("Name", "Unknown") if provider_node is not None else "Unknown"
        try:
            event_id = int((event_id_node.text or "0") if event_id_node is not None else 0)
        except ValueError:
            event_id = 0
        try:
            level = int((level_node.text or "0") if level_node is not None else 0)
        except ValueError:
            level = 0
        time_created = time_node.attrib.get("SystemTime", "") if time_node is not None else ""
        record_id = (record_node.text or "") if record_node is not None else ""
        data_values: list[str] = []
        for node in event.findall(".//e:EventData/e:Data", ns):
            value = (node.text or "").strip()
            if value:
                name = node.attrib.get("Name", "").strip()
                data_values.append(f"{name}={value}" if name else value)
        detail = " | ".join(data_values[:8])
        joined = " ".join(data_values)
        target_match = re.search(r"(?:Harddisk|Disk|disk)\s*#?\s*(\d+)", joined, flags=re.IGNORECASE)
        drive_match = re.search(r"\b([A-Za-z]:)\b", joined)
        related = f"디스크 {target_match.group(1)}" if target_match else (drive_match.group(1).upper() if drive_match else "미확인")
        risk, meaning = _classify_event_risk(provider, event_id)
        records.append(
            DiskEventRecord(
                provider=provider,
                event_id=event_id,
                level=level,
                time_created=time_created,
                record_id=record_id,
                related_target=related,
                detail=detail,
                risk=risk,
                meaning=meaning,
            )
        )
    return tuple(records)


def summarize_event_records(
    records: tuple[DiskEventRecord, ...],
    *,
    lookback_days: int,
    unavailable_reason: str = "",
) -> DiskEventSummary:
    critical = sum(1 for item in records if item.level == 1)
    errors = sum(1 for item in records if item.level == 2)
    warnings = sum(1 for item in records if item.level == 3)
    signatures = Counter((item.provider.lower(), item.event_id, item.related_target) for item in records)
    repeated = sum(1 for count in signatures.values() if count >= 2)
    high_risk = sum(1 for item in records if item.risk == "high")
    medium_risk = sum(1 for item in records if item.risk == "medium")
    risk_signatures = tuple(dict.fromkeys(
        f"{item.provider} ID {item.event_id}: {item.meaning}"
        for item in records
        if item.risk in {"high", "medium"} and item.meaning
    ))
    latest = records[0].time_created if records else ""
    if unavailable_reason and not records:
        status = "unavailable"
    elif high_risk or critical or errors >= 3 or repeated >= 2:
        status = "warning"
    elif medium_risk or errors or warnings or repeated:
        status = "observe"
    else:
        status = "healthy"
    return DiskEventSummary(
        lookback_days=lookback_days,
        total_count=len(records),
        critical_count=critical,
        error_count=errors,
        warning_count=warnings,
        repeated_count=repeated,
        latest_time=latest,
        status=status,
        records=records,
        unavailable_reason=unavailable_reason,
        high_risk_count=high_risk,
        medium_risk_count=medium_risk,
        risk_signatures=risk_signatures,
    )


def query_recent_storage_events(
    cancel_token: threading.Event,
    *,
    lookback_days: int = 30,
    max_count: int = 300,
    progress_cb: Optional[EventProgressCB] = None,
) -> DiskEventSummary:
    if os.name != "nt":
        return summarize_event_records((), lookback_days=lookback_days, unavailable_reason="Windows에서만 이벤트 로그를 조회할 수 있습니다.")
    command = [
        system32_tool("wevtutil.exe"),
        "qe",
        "System",
        f"/q:{_event_xpath(lookback_days)}",
        "/rd:true",
        "/f:xml",
        f"/c:{max(1, int(max_count))}",
    ]
    result = run_cancellable(
        command,
        cancel_token,
        timeout_seconds=30.0,
        label=f"최근 {lookback_days}일 저장장치 오류 이벤트 조회",
        progress_cb=progress_cb,
    )
    if result.status != "completed" or result.return_code != 0:
        return summarize_event_records(
            (),
            lookback_days=lookback_days,
            unavailable_reason=result.output or result.status,
        )
    records = _parse_event_xml(result.output)
    return summarize_event_records(records, lookback_days=lookback_days)
