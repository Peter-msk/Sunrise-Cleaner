from __future__ import annotations

"""CSV export helpers for analysis-only large/duplicate file results.

The exporter never creates cleanup candidates and never mutates analyzed files.
It only serializes the in-memory ``FileAnalysisResult`` produced by
``core.file_analysis``.
"""

import csv
import os
from datetime import datetime, timezone
from pathlib import Path

from system_optimizer.core.file_analysis import FileAnalysisResult


CSV_FIELDS = (
    "record_type",
    "group_id",
    "size_bytes",
    "reclaimable_bytes",
    "modified_time_utc",
    "sha256",
    "path",
)


def duplicate_reclaimable_bytes(result: FileAnalysisResult) -> int:
    return sum(max(0, int(group.reclaimable_bytes)) for group in result.duplicate_groups)


def export_file_analysis_csv(
    output_path: str | os.PathLike[str],
    result: FileAnalysisResult,
) -> Path:
    """Atomically export all large-file and duplicate-group rows to UTF-8 CSV."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.unlink(missing_ok=True)
    try:
        with temp.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
            writer.writeheader()
            for item in result.large_files:
                modified = ""
                try:
                    modified = datetime.fromtimestamp(
                        float(item.modified_time), timezone.utc
                    ).isoformat()
                except (OSError, OverflowError, TypeError, ValueError):
                    modified = ""
                writer.writerow({
                    "record_type": "large_file",
                    "group_id": "",
                    "size_bytes": max(0, int(item.size)),
                    "reclaimable_bytes": "",
                    "modified_time_utc": modified,
                    "sha256": "",
                    "path": item.path,
                })
            large_paths = {item.path for item in result.large_files}
            for item in getattr(result, "old_large_files", ()):
                if item.path in large_paths:
                    continue
                modified = ""
                try:
                    modified = datetime.fromtimestamp(
                        float(item.modified_time), timezone.utc
                    ).isoformat()
                except (OSError, OverflowError, TypeError, ValueError):
                    modified = ""
                writer.writerow({
                    "record_type": "old_large_file",
                    "group_id": "",
                    "size_bytes": max(0, int(item.size)),
                    "reclaimable_bytes": "",
                    "modified_time_utc": modified,
                    "sha256": "",
                    "path": item.path,
                })
            for index, group in enumerate(result.duplicate_groups, start=1):
                reclaimable = max(0, int(group.reclaimable_bytes))
                writer.writerow({
                    "record_type": "duplicate_group",
                    "group_id": index,
                    "size_bytes": max(0, int(group.size_each)),
                    "reclaimable_bytes": reclaimable,
                    "modified_time_utc": "",
                    "sha256": group.sha256,
                    "path": "",
                })
                for path in group.paths:
                    writer.writerow({
                        "record_type": "duplicate_file",
                        "group_id": index,
                        "size_bytes": max(0, int(group.size_each)),
                        "reclaimable_bytes": "",
                        "modified_time_utc": "",
                        "sha256": group.sha256,
                        "path": path,
                    })
        os.replace(temp, target)
        return target
    finally:
        temp.unlink(missing_ok=True)
