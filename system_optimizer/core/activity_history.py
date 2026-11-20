from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from system_optimizer.config import APP_VERSION, WORK_ACTIVITY_HISTORY_MAX_RUNS
from system_optimizer.core.diagnostic_results_export import collect_diagnostic_rows
from system_optimizer.models import DeleteRecord
from system_optimizer.utils.paths import get_app_state_dir

_HISTORY_SCHEMA = 1
_MAX_RUNS = max(10, int(WORK_ACTIVITY_HISTORY_MAX_RUNS))
_BENIGN_DIAGNOSTIC_STATES = {"정상", "완료", "낮음"}


def history_path() -> Path:
    return Path(get_app_state_dir()) / "activity_history_v1.json"


def _safe_int(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _quarantine_invalid_history(target: Path, suffix: str) -> None:
    try:
        quarantine = target.with_suffix(target.suffix + suffix)
        if quarantine.exists():
            quarantine.unlink()
        target.replace(quarantine)
    except Exception:
        pass


def _load_payload(path: Path | None = None) -> dict[str, Any]:
    target = Path(path) if path is not None else history_path()
    if not target.exists():
        return {"schema_version": _HISTORY_SCHEMA, "runs": []}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        _quarantine_invalid_history(target, ".corrupt")
        return {"schema_version": _HISTORY_SCHEMA, "runs": []}
    if payload.get("schema_version") != _HISTORY_SCHEMA or not isinstance(payload.get("runs"), list):
        _quarantine_invalid_history(target, ".incompatible")
        return {"schema_version": _HISTORY_SCHEMA, "runs": []}
    payload["runs"] = [item for item in payload["runs"] if isinstance(item, dict)][-_MAX_RUNS:]
    return payload


def _atomic_write(payload: dict[str, Any], path: Path | None = None) -> Path:
    target = Path(path) if path is not None else history_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, target)
        return target
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _cleanup_summary(records: Iterable[DeleteRecord]) -> dict[str, int]:
    items = list(records or ())
    deleted = [item for item in items if getattr(item, "status", "") == "deleted"]
    quarantined = [item for item in items if getattr(item, "status", "") == "quarantined"]
    failed = [item for item in items if getattr(item, "status", "") == "failed"]
    return {
        "deleted_count": len(deleted),
        "quarantined_count": len(quarantined),
        "failed_count": len(failed),
        "freed_bytes_estimate": sum(_safe_int(getattr(item, "size", 0)) for item in deleted),
        "quarantined_bytes": sum(_safe_int(getattr(item, "size", 0)) for item in quarantined),
    }


def _file_analysis_summary(result: object | None) -> dict[str, object] | None:
    if result is None:
        return None
    groups = tuple(getattr(result, "duplicate_groups", ()) or ())
    return {
        "scanned_files": _safe_int(getattr(result, "scanned_files", 0)),
        "scanned_bytes": _safe_int(getattr(result, "scanned_bytes", 0)),
        "large_file_count": len(tuple(getattr(result, "large_files", ()) or ())),
        "duplicate_group_count": len(groups),
        "reclaimable_bytes": sum(_safe_int(getattr(group, "reclaimable_bytes", 0)) for group in groups),
        "truncated": bool(getattr(result, "truncated", False)),
    }


def _diagnostic_summary(
    security_scan: object | None,
    system_diagnostics: object | None,
    storage_diagnostics: object | None,
) -> dict[str, object] | None:
    rows = collect_diagnostic_rows(
        security_scan=security_scan,
        system_diagnostics=system_diagnostics,
        storage_diagnostics=storage_diagnostics,
    )
    if not rows:
        return None
    review = sum(1 for row in rows if str(getattr(row, "status", "")).strip() not in _BENIGN_DIAGNOSTIC_STATES)
    categories = sorted({str(getattr(row, "category", "")).strip() for row in rows if str(getattr(row, "category", "")).strip()})
    storage_grade = ""
    if storage_diagnostics is not None:
        assessment = getattr(storage_diagnostics, "assessment", None)
        storage_grade = str(getattr(assessment, "grade", "") or "")
    return {
        "row_count": len(rows),
        "review_count": review,
        "categories": categories,
        "storage_grade": storage_grade,
    }


def record_activity_run(
    *,
    status: str,
    enabled_features: Iterable[str],
    selected_drives: Iterable[str] = (),
    records: Iterable[DeleteRecord] = (),
    file_analysis: object | None = None,
    security_scan: object | None = None,
    system_diagnostics: object | None = None,
    storage_diagnostics: object | None = None,
    path: Path | None = None,
) -> Path:
    payload = _load_payload(path)
    runs = list(payload.get("runs", []))
    runs.append(
        {
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "app_version": APP_VERSION,
            "status": str(status or "completed"),
            "enabled_features": [str(item) for item in enabled_features if str(item).strip()][:24],
            "selected_drives": [str(item) for item in selected_drives if str(item).strip()][:24],
            "cleanup": _cleanup_summary(records),
            "file_analysis": _file_analysis_summary(file_analysis),
            "diagnostics": _diagnostic_summary(security_scan, system_diagnostics, storage_diagnostics),
        }
    )
    payload = {"schema_version": _HISTORY_SCHEMA, "runs": runs[-_MAX_RUNS:]}
    return _atomic_write(payload, path)


def list_recent_activity(*, limit: int = 10, path: Path | None = None) -> list[dict[str, object]]:
    runs = list(_load_payload(path).get("runs", []))
    return runs[-max(1, int(limit)):][::-1]


def latest_activity_summary(*, path: Path | None = None) -> dict[str, object]:
    recent = list_recent_activity(limit=1, path=path)
    return dict(recent[0]) if recent else {"available": False}


def latest_activity_component(component: str, *, path: Path | None = None) -> dict[str, object]:
    """Return the newest run that actually contains a requested summary component.

    This keeps a later cleanup-only run from hiding the previous file-analysis or
    diagnostic summary on the Home page after an application restart.
    """
    key = str(component or "").strip()
    if not key:
        return {"available": False}
    for item in list_recent_activity(limit=_MAX_RUNS, path=path):
        value = item.get(key)
        if isinstance(value, dict) and value:
            result = dict(value)
            result["available"] = True
            result["created_utc"] = item.get("created_utc", "")
            result["status"] = item.get("status", "")
            return result
    return {"available": False}


def _local_time(stamp: object) -> str:
    text = str(stamp or "")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return text[:16] or "시간 미상"


def format_recent_activity(*, limit: int = 8, path: Path | None = None) -> str:
    recent = list_recent_activity(limit=limit, path=path)
    if not recent:
        return "최근 작업 이력이 없습니다.\n작업이 완료되면 기능·결과 요약만 제한적으로 저장됩니다."
    lines: list[str] = []
    for item in recent:
        raw_status = str(item.get("status", ""))
        status = "실패" if raw_status == "failed" else "중지" if raw_status == "cancelled" else "완료"
        features = ", ".join(str(value) for value in item.get("enabled_features", []) if str(value).strip()) or "선택 기능 없음"
        lines.append(f"{_local_time(item.get('created_utc'))} · {status} · {features}")
        cleanup = item.get("cleanup") if isinstance(item.get("cleanup"), dict) else {}
        deleted = _safe_int(cleanup.get("deleted_count"))
        quarantined = _safe_int(cleanup.get("quarantined_count"))
        failed = _safe_int(cleanup.get("failed_count"))
        if deleted or quarantined or failed:
            lines.append(f"  정리: 삭제 {deleted:,}개 · 격리 {quarantined:,}개 · 실패 {failed:,}개")
        analysis = item.get("file_analysis") if isinstance(item.get("file_analysis"), dict) else None
        if analysis:
            lines.append(
                "  파일 분석: "
                f"{_safe_int(analysis.get('scanned_files')):,}개 · 대용량 {_safe_int(analysis.get('large_file_count')):,}개 · "
                f"중복 {_safe_int(analysis.get('duplicate_group_count')):,}그룹"
            )
        diagnostics = item.get("diagnostics") if isinstance(item.get("diagnostics"), dict) else None
        if diagnostics:
            lines.append(
                f"  진단: {_safe_int(diagnostics.get('row_count')):,}건 · 주의·검토 {_safe_int(diagnostics.get('review_count')):,}건"
            )
    return "\n".join(lines)
