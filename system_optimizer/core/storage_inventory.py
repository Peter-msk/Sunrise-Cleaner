from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import threading
from ctypes import wintypes
from typing import Callable, Optional

from system_optimizer.config import (
    STORAGE_SPACE_CRITICAL_PERCENT,
    STORAGE_SPACE_OBSERVE_PERCENT,
    STORAGE_SPACE_WARNING_PERCENT,
    STORAGE_SYSTEM_FREE_CRITICAL_GB,
    STORAGE_SYSTEM_FREE_OBSERVE_GB,
    STORAGE_SYSTEM_FREE_WARNING_GB,
)
from system_optimizer.core.disk_health import get_volume_file_system, normalize_drive
from system_optimizer.core.storage_models import PhysicalStorageInfo, ReliabilityInfo, VolumeStorageInfo
from system_optimizer.core.windows_query import parse_wmic_list, run_cancellable, system32_tool

InventoryProgressCB = Callable[[float, str], None]

_HEALTH_MAP = {"0": "Healthy", "1": "Warning", "2": "Unhealthy", "5": "Unknown"}
_MEDIA_MAP = {"0": "Unspecified", "3": "HDD", "4": "SSD", "5": "SCM"}
_BUS_MAP = {
    "0": "Unknown", "1": "SCSI", "2": "ATAPI", "3": "ATA", "4": "1394", "5": "SSA",
    "6": "Fibre Channel", "7": "USB", "8": "RAID", "9": "iSCSI", "10": "SAS",
    "11": "SATA", "12": "SD", "13": "MMC", "14": "Virtual", "15": "File-backed Virtual",
    "16": "Storage Spaces", "17": "NVMe",
}


def _to_int(value: object) -> Optional[int]:
    text = str(value or "").strip()
    if not text:
        return None
    match = re.search(r"-?\d+", text)
    if not match:
        return None
    try:
        return int(match.group(0))
    except ValueError:
        return None


def _mask_serial(value: str) -> str:
    compact = re.sub(r"\s+", "", value or "")
    if not compact:
        return ""
    return ("*" * max(0, len(compact) - 4)) + compact[-4:]


def _stable_disk_id(disk_number: Optional[int], model: str, serial: str, device_id: str) -> str:
    raw = f"{disk_number}|{model.strip()}|{serial.strip()}|{device_id.strip()}".encode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest()[:24]


def _space_status(drive: str, total: int, free: int, system_volume: bool) -> tuple[str, str]:
    if total <= 0:
        return "unknown", "용량 정보를 확인할 수 없습니다."
    free_percent = (free / total) * 100.0
    gib = free / (1024 ** 3)
    if free_percent < STORAGE_SPACE_CRITICAL_PERCENT or (system_volume and gib < STORAGE_SYSTEM_FREE_CRITICAL_GB):
        return "critical", f"여유 공간 {free_percent:.1f}% ({gib:.1f}GB)로 매우 부족합니다."
    if free_percent < STORAGE_SPACE_WARNING_PERCENT or (system_volume and gib < STORAGE_SYSTEM_FREE_WARNING_GB):
        return "warning", f"여유 공간 {free_percent:.1f}% ({gib:.1f}GB)로 부족합니다."
    if free_percent < STORAGE_SPACE_OBSERVE_PERCENT or (system_volume and gib < STORAGE_SYSTEM_FREE_OBSERVE_GB):
        return "observe", f"여유 공간 {free_percent:.1f}% ({gib:.1f}GB)를 관찰하십시오."
    return "healthy", f"여유 공간 {free_percent:.1f}% ({gib:.1f}GB)입니다."


class _DISK_EXTENT(ctypes.Structure):
    _fields_ = [
        ("DiskNumber", wintypes.DWORD),
        ("StartingOffset", ctypes.c_longlong),
        ("ExtentLength", ctypes.c_longlong),
    ]


class _VOLUME_DISK_EXTENTS(ctypes.Structure):
    _fields_ = [("NumberOfDiskExtents", wintypes.DWORD), ("Extents", _DISK_EXTENT * 1)]


def volume_disk_numbers(drive: str) -> tuple[int, ...]:
    """Map a drive letter to physical disk numbers with a read-only volume IOCTL."""
    if os.name != "nt":
        return ()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.CreateFileW(
        f"\\\\.\\{normalize_drive(drive)}",
        0,
        0x00000001 | 0x00000002,
        None,
        3,
        0,
        None,
    )
    invalid = ctypes.c_void_p(-1).value
    if handle in (0, invalid):
        return ()
    try:
        buffer_size = 4096
        buffer = ctypes.create_string_buffer(buffer_size)
        returned = wintypes.DWORD()
        ok = kernel32.DeviceIoControl(
            handle,
            0x00560000,
            None,
            0,
            buffer,
            buffer_size,
            ctypes.byref(returned),
            None,
        )
        if not ok or returned.value < ctypes.sizeof(wintypes.DWORD):
            return ()
        count = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD)).contents.value
        offset = _VOLUME_DISK_EXTENTS.Extents.offset
        extent_size = ctypes.sizeof(_DISK_EXTENT)
        numbers: list[int] = []
        for index in range(min(int(count), 64)):
            extent = _DISK_EXTENT.from_buffer_copy(buffer.raw[offset + index * extent_size : offset + (index + 1) * extent_size])
            numbers.append(int(extent.DiskNumber))
        return tuple(dict.fromkeys(numbers))
    except Exception:
        return ()
    finally:
        try:
            kernel32.CloseHandle(handle)
        except Exception:
            pass


def collect_volume_info(drives: tuple[str, ...], system_drive: str) -> tuple[VolumeStorageInfo, ...]:
    items: list[VolumeStorageInfo] = []
    system = normalize_drive(system_drive)
    for drive in drives:
        target = normalize_drive(drive)
        try:
            usage = shutil.disk_usage(target + "\\" if os.name == "nt" else target)
            total, free = int(usage.total), int(usage.free)
        except Exception:
            total, free = 0, 0
        system_volume = target == system
        status, reason = _space_status(target, total, free, system_volume)
        used_percent = ((total - free) / total * 100.0) if total > 0 else 0.0
        items.append(
            VolumeStorageInfo(
                drive=target,
                file_system=get_volume_file_system(target),
                total_bytes=total,
                free_bytes=free,
                used_percent=used_percent,
                disk_numbers=volume_disk_numbers(target),
                system_volume=system_volume,
                space_status=status,
                space_reason=reason,
            )
        )
    return tuple(items)


def _wmic_query(
    namespace: str,
    class_name: str,
    fields: str,
    cancel_token: threading.Event,
    timeout: float,
    label: str,
    progress_cb: Optional[InventoryProgressCB],
) -> tuple[list[dict[str, str]], str]:
    if os.name != "nt":
        return [], "Windows에서만 조회할 수 있습니다."
    command = [system32_tool("wbem\\wmic.exe")]
    if namespace:
        command.append(f"/namespace:{namespace}")
    command.extend(["path", class_name, "get", fields, "/format:list"])
    result = run_cancellable(
        command,
        cancel_token,
        timeout_seconds=timeout,
        label=label,
        progress_cb=progress_cb,
    )
    if result.status != "completed" or result.return_code != 0:
        return [], result.output or result.status
    return parse_wmic_list(result.output), ""


def _normalize_device_key(value: str) -> str:
    text = str(value or "").strip().lower()
    number = _to_int(text)
    return str(number) if number is not None else text


def query_reliability_counters(
    cancel_token: threading.Event,
    progress_cb: Optional[InventoryProgressCB] = None,
) -> tuple[dict[str, ReliabilityInfo], str]:
    records, error = _wmic_query(
        r"\\root\Microsoft\Windows\Storage",
        "MSFT_StorageReliabilityCounter",
        (
            "DeviceId,Temperature,TemperatureMax,Wear,PowerOnHours,ReadErrorsTotal,"
            "ReadErrorsUncorrected,WriteErrorsTotal,WriteErrorsUncorrected,ReadLatencyMax,WriteLatencyMax"
        ),
        cancel_token,
        25.0,
        "SSD/NVMe 안정성 카운터 조회",
        progress_cb,
    )
    counters: dict[str, ReliabilityInfo] = {}
    for record in records:
        device_id = record.get("deviceid", "")
        key = _normalize_device_key(device_id)
        if not key:
            continue
        counters[key] = ReliabilityInfo(
            device_id=device_id,
            temperature=_to_int(record.get("temperature")),
            temperature_max=_to_int(record.get("temperaturemax")),
            wear=_to_int(record.get("wear")),
            power_on_hours=_to_int(record.get("poweronhours")),
            read_errors_total=_to_int(record.get("readerrorstotal")),
            read_errors_uncorrected=_to_int(record.get("readerrorsuncorrected")),
            write_errors_total=_to_int(record.get("writeerrorstotal")),
            write_errors_uncorrected=_to_int(record.get("writeerrorsuncorrected")),
            read_latency_max=_to_int(record.get("readlatencymax")),
            write_latency_max=_to_int(record.get("writelatencymax")),
        )
    return counters, error


def query_physical_storage(
    volumes: tuple[VolumeStorageInfo, ...],
    cancel_token: threading.Event,
    progress_cb: Optional[InventoryProgressCB] = None,
) -> tuple[tuple[PhysicalStorageInfo, ...], str]:
    reliability, reliability_error = query_reliability_counters(cancel_token, progress_cb)
    records, provider_error = _wmic_query(
        r"\\root\Microsoft\Windows\Storage",
        "MSFT_PhysicalDisk",
        (
            "DeviceId,FriendlyName,Model,SerialNumber,MediaType,BusType,Size,HealthStatus,"
            "OperationalStatus,FirmwareVersion"
        ),
        cancel_token,
        25.0,
        "물리 디스크 인벤토리 조회",
        progress_cb,
    )
    win32_records, win32_error = _wmic_query(
        "",
        "Win32_DiskDrive",
        "Index,DeviceID,Model,SerialNumber,MediaType,InterfaceType,Size,Status,FirmwareRevision,ConfigManagerErrorCode,PNPDeviceID",
        cancel_token,
        25.0,
        "Windows 장치 상태 보조 조회",
        progress_cb,
    )
    if not records:
        records = win32_records
        provider_error = provider_error or win32_error

    win32_by_index: dict[int, dict[str, str]] = {}
    for item in win32_records:
        index = _to_int(item.get("index"))
        if index is not None:
            win32_by_index[index] = item

    volume_map: dict[int, list[str]] = {}
    for volume in volumes:
        for disk_number in volume.disk_numbers:
            volume_map.setdefault(disk_number, []).append(volume.drive)

    items: list[PhysicalStorageInfo] = []
    for record in records:
        disk_number = _to_int(record.get("deviceid") or record.get("index"))
        supplement = win32_by_index.get(disk_number if disk_number is not None else -1, {})
        device_id = record.get("deviceid", "") or (str(disk_number) if disk_number is not None else "")
        model = record.get("model", "") or record.get("friendlyname", "") or supplement.get("model", "") or "알 수 없는 디스크"
        friendly = record.get("friendlyname", "") or model
        raw_media = record.get("mediatype", "") or supplement.get("mediatype", "")
        media = _MEDIA_MAP.get(raw_media, raw_media or "Unknown")
        raw_bus = record.get("bustype", "")
        bus = _BUS_MAP.get(raw_bus, raw_bus or record.get("interfacetype", "") or supplement.get("interfacetype", "") or "Unknown")
        raw_health = record.get("healthstatus", "")
        health = _HEALTH_MAP.get(raw_health, raw_health or record.get("status", "") or supplement.get("status", "") or "Unknown")
        operational = record.get("operationalstatus", "") or record.get("status", "") or supplement.get("status", "") or "Unknown"
        serial = record.get("serialnumber", "") or supplement.get("serialnumber", "")
        key = _normalize_device_key(device_id)
        counter = reliability.get(key)
        items.append(
            PhysicalStorageInfo(
                disk_number=disk_number,
                device_id=device_id,
                model=model,
                friendly_name=friendly,
                media_type=media,
                bus_type=bus,
                size_bytes=_to_int(record.get("size") or supplement.get("size")) or 0,
                health_status=health,
                operational_status=operational,
                firmware_version=record.get("firmwareversion", "") or record.get("firmwarerevision", "") or supplement.get("firmwarerevision", ""),
                serial_masked=_mask_serial(serial),
                stable_id=_stable_disk_id(disk_number, model, serial, device_id),
                volumes=tuple(volume_map.get(disk_number if disk_number is not None else -1, ())),
                reliability=counter,
                config_manager_error_code=_to_int(record.get("configmanagererrorcode") or supplement.get("configmanagererrorcode")),
                pnp_device_id=record.get("pnpdeviceid", "") or supplement.get("pnpdeviceid", ""),
            )
        )
    error_parts = [text for text in (provider_error, reliability_error, win32_error if not win32_records else "") if text]
    return tuple(items), " / ".join(error_parts)
