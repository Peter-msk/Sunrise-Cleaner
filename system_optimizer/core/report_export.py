from __future__ import annotations

import csv
import dataclasses
import json
import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from system_optimizer.config import APP_DISPLAY_NAME, APP_VERSION, SOURCE_REVISION
from system_optimizer.models import DeleteRecord


def _json_ready(value: Any) -> Any:
    """Convert feature dataclasses to a report-safe JSON tree."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: _json_ready(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_ready(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Path):
        return str(value)
    return str(value)


def export_report_bundle(
    output_path: str | os.PathLike[str],
    *,
    summary_text: str,
    log_text: str,
    records: list[DeleteRecord],
    feature_results: Mapping[str, object] | None = None,
) -> Path:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    feature_results_provided = feature_results is not None
    temp_dir = target.parent / f".{target.stem}_tmp"
    if temp_dir.exists():
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)
    temp_dir.mkdir(parents=True)
    try:
        (temp_dir / "summary.txt").write_text(summary_text.rstrip() + "\n", encoding="utf-8")
        (temp_dir / "log.txt").write_text(log_text.rstrip() + "\n", encoding="utf-8")
        payload = {
            "app": APP_DISPLAY_NAME,
            "version": APP_VERSION,
            "source_revision": SOURCE_REVISION,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "records": [record.__dict__ for record in records],
            "feature_results": _json_ready(feature_results or {}),
        }
        (temp_dir / "report.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if feature_results_provided:
            (temp_dir / "feature_results.json").write_text(
                json.dumps(_json_ready(feature_results or {}), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        with (temp_dir / "records.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("category", "path", "size", "source", "mode", "status", "detail_reason"))
            for record in records:
                writer.writerow((record.category, record.path, record.size, record.source, record.mode, record.status, record.detail_reason))
        temp_zip = target.with_suffix(target.suffix + ".tmp")
        temp_zip.unlink(missing_ok=True)
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            names = ["summary.txt", "report.json", "records.csv", "log.txt"]
            if feature_results_provided:
                names.insert(2, "feature_results.json")
            for name in names:
                archive.write(temp_dir / name, arcname=name)
        with zipfile.ZipFile(temp_zip, "r") as archive:
            if archive.testzip():
                raise RuntimeError("보고서 ZIP CRC 검증 실패")
        os.replace(temp_zip, target)
        return target
    finally:
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)
