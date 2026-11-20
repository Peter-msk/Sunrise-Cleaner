from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class VolumeStorageInfo:
    drive: str
    file_system: str
    total_bytes: int
    free_bytes: int
    used_percent: float
    disk_numbers: tuple[int, ...] = ()
    system_volume: bool = False
    space_status: str = "unknown"
    space_reason: str = ""


@dataclass(frozen=True)
class ReliabilityInfo:
    device_id: str
    temperature: Optional[int] = None
    temperature_max: Optional[int] = None
    wear: Optional[int] = None
    power_on_hours: Optional[int] = None
    read_errors_total: Optional[int] = None
    read_errors_uncorrected: Optional[int] = None
    write_errors_total: Optional[int] = None
    write_errors_uncorrected: Optional[int] = None
    read_latency_max: Optional[int] = None
    write_latency_max: Optional[int] = None


@dataclass(frozen=True)
class SmartPredictiveInfo:
    instance_name: str
    predict_failure: Optional[bool]
    reason_code: Optional[int] = None
    source: str = "MSStorageDriver_FailurePredictStatus"


@dataclass(frozen=True)
class TrimStatusInfo:
    file_system: str
    disable_delete_notify: Optional[int]
    enabled: Optional[bool]
    summary: str


@dataclass(frozen=True)
class FragmentationInfo:
    drive: str
    status: str
    fragmented_percent: Optional[float]
    summary: str
    detail: str = ""
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class DiagnosticCoverage:
    completed: int
    planned: int
    percent: int
    level: str
    summary: str
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class PhysicalStorageInfo:
    disk_number: Optional[int]
    device_id: str
    model: str
    friendly_name: str
    media_type: str
    bus_type: str
    size_bytes: int
    health_status: str
    operational_status: str
    firmware_version: str = ""
    serial_masked: str = ""
    stable_id: str = ""
    volumes: tuple[str, ...] = ()
    reliability: Optional[ReliabilityInfo] = None
    config_manager_error_code: Optional[int] = None
    pnp_device_id: str = ""


@dataclass(frozen=True)
class DiskEventRecord:
    provider: str
    event_id: int
    level: int
    time_created: str
    record_id: str
    related_target: str
    detail: str
    risk: str = "unknown"
    meaning: str = ""


@dataclass(frozen=True)
class DiskEventSummary:
    lookback_days: int
    total_count: int
    critical_count: int
    error_count: int
    warning_count: int
    repeated_count: int
    latest_time: str
    status: str
    records: tuple[DiskEventRecord, ...] = ()
    unavailable_reason: str = ""
    high_risk_count: int = 0
    medium_risk_count: int = 0
    risk_signatures: tuple[str, ...] = ()


@dataclass(frozen=True)
class HealthTrend:
    status: str
    summary: str
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class StorageHealthAssessment:
    grade: str
    title: str
    reasons: tuple[str, ...]
    confidence: str = "보통"
    coverage_percent: int = 0
    coverage_summary: str = ""


@dataclass(frozen=True)
class StorageDiagnosticsResult:
    drives: tuple[str, ...]
    volumes: tuple[VolumeStorageInfo, ...]
    physical_disks: tuple[PhysicalStorageInfo, ...]
    events: DiskEventSummary
    chkdsk_results: tuple[object, ...]
    trend: HealthTrend
    assessment: StorageHealthAssessment
    summary_lines: tuple[str, ...] = field(default_factory=tuple)
    final_state: str = "done"
    smart_predictive: tuple[SmartPredictiveInfo, ...] = ()
    trim_status: tuple[TrimStatusInfo, ...] = ()
    fragmentation: tuple[FragmentationInfo, ...] = ()
    coverage: Optional[DiagnosticCoverage] = None
    provider_notices: tuple[str, ...] = ()
