from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence


@dataclass(frozen=True)
class WorkflowOptions:
    """Typed boundary between the Tk UI and the workflow engine.

    The UI may still pass a mapping for backward compatibility, but the workflow
    immediately normalizes it to this immutable contract. This prevents option
    names and value types from drifting when new features are added.
    """

    auto_cleanup: bool = False
    space_recovery: bool = False
    programs: bool = False
    disk: bool = False
    disk_analysis_drives: tuple[str, ...] = ()
    disk_health: bool = False
    disk_health_drives: tuple[str, ...] = ()
    disk_fragmentation_analysis: bool = False
    security_scan: bool = False
    performance_test: bool = False
    system_diagnostics: bool = False
    file_analysis: bool = False
    selectable: bool = False
    print_queue: bool = False
    update_residue: bool = False

    @classmethod
    def from_mapping(cls, values: Mapping[str, object]) -> "WorkflowOptions":
        raw_drives = values.get("disk_health_drives", ())
        if isinstance(raw_drives, str):
            drives: Sequence[object] = (raw_drives,)
        elif isinstance(raw_drives, Sequence):
            drives = raw_drives
        else:
            drives = ()
        raw_analysis_drives = values.get("disk_analysis_drives", ())
        if isinstance(raw_analysis_drives, str):
            analysis_drives: Sequence[object] = (raw_analysis_drives,)
        elif isinstance(raw_analysis_drives, Sequence):
            analysis_drives = raw_analysis_drives
        else:
            analysis_drives = ()
        return cls(
            auto_cleanup=bool(values.get("auto_cleanup", False)),
            space_recovery=bool(values.get("space_recovery", False)),
            programs=bool(values.get("programs", False)),
            disk=bool(values.get("disk", False)),
            disk_analysis_drives=tuple(str(item).strip() for item in analysis_drives if str(item).strip()),
            disk_health=bool(values.get("disk_health", False)),
            disk_health_drives=tuple(str(item).strip() for item in drives if str(item).strip()),
            disk_fragmentation_analysis=bool(values.get("disk_fragmentation_analysis", False)),
            security_scan=bool(values.get("security_scan", False)),
            performance_test=bool(values.get("performance_test", False)),
            system_diagnostics=bool(values.get("system_diagnostics", False)),
            file_analysis=bool(values.get("file_analysis", False)),
            selectable=bool(values.get("selectable", False)),
            print_queue=bool(values.get("print_queue", False)),
            update_residue=bool(values.get("update_residue", False)),
        )

    @classmethod
    def normalize(cls, value: "WorkflowOptions | Mapping[str, object]") -> "WorkflowOptions":
        if isinstance(value, cls):
            return value
        return cls.from_mapping(value)

    def any_enabled(self) -> bool:
        return any(
            (
                self.auto_cleanup,
                self.space_recovery,
                self.programs,
                self.disk,
                self.disk_health,
                self.security_scan,
                self.performance_test,
                self.system_diagnostics,
                self.file_analysis,
                self.selectable,
                self.print_queue,
                self.update_residue,
            )
        )

    def enabled_count(self) -> int:
        return sum(
            int(value)
            for value in (
                self.auto_cleanup,
                self.space_recovery,
                self.programs,
                self.disk,
                self.disk_health,
                self.security_scan,
                self.performance_test,
                self.system_diagnostics,
                self.file_analysis,
                self.selectable,
                self.print_queue,
                self.update_residue,
            )
        )


@dataclass(frozen=True)
class WorkflowStepSpan:
    name: str
    start: float
    width: float
