from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from system_optimizer.config import APP_VERSION, CLEANUP_HISTORY_MAX_RUNS
from system_optimizer.models import DeleteRecord
from system_optimizer.utils.paths import get_app_log_dir

HISTORY_SCHEMA_VERSION = 1


def history_path() -> Path:
    return Path(get_app_log_dir()) / "cleanup_history.json"


def _load() -> list[dict[str, object]]:
    path = history_path()
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw.get("schema_version") != HISTORY_SCHEMA_VERSION or not isinstance(raw.get("runs"), list):
            backup = path.with_suffix(".incompatible.json")
            path.replace(backup)
            return []
        return [item for item in raw["runs"] if isinstance(item, dict)]
    except Exception:
        try:
            path.replace(path.with_suffix(".corrupt.json"))
        except Exception:
            pass
        return []


def record_cleanup_run(*, candidate_count: int, records: list[DeleteRecord], interrupted: bool, status: str | None = None) -> Path:
    runs = _load()
    deleted = [item for item in records if item.status == "deleted"]
    quarantined = [item for item in records if item.status == "quarantined"]
    skipped = [item for item in records if item.status in {"skipped", "cancelled"}]
    failed = [item for item in records if item.status == "failed"]
    categories: dict[str, int] = {}
    for item in deleted:
        categories[item.category] = categories.get(item.category, 0) + max(0, int(item.size or 0))
    normalized_status = str(status or ("cancelled" if interrupted else "completed")).strip().lower()
    if normalized_status not in {"completed", "cancelled", "failed"}:
        normalized_status = "cancelled" if interrupted else "completed"
    runs.append({
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "app_version": APP_VERSION,
        "candidate_count": int(candidate_count),
        "deleted_count": len(deleted),
        "quarantined_count": len(quarantined),
        "skipped_count": len(skipped),
        "failed_count": len(failed),
        "freed_bytes_estimate": sum(max(0, int(item.size or 0)) for item in deleted),
        "quarantined_bytes": sum(max(0, int(item.size or 0)) for item in quarantined),
        "category_bytes": categories,
        "interrupted": bool(interrupted),
        "status": normalized_status,
    })
    runs = runs[-max(1, int(CLEANUP_HISTORY_MAX_RUNS)):]
    path = history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "runs": runs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
    return path


def latest_cleanup_summary() -> dict[str, object]:
    """Return the latest cleanup run as a small presentation-safe summary."""
    runs = _load()
    if not runs:
        return {"available": False}
    item = runs[-1]
    stamp = str(item.get("created_utc", "") or "")
    display_date = stamp[:10] if len(stamp) >= 10 else "최근 정리"
    return {
        "available": True,
        "date": display_date,
        "deleted_count": int(item.get("deleted_count", 0) or 0),
        "quarantined_count": int(item.get("quarantined_count", 0) or 0),
        "failed_count": int(item.get("failed_count", 0) or 0),
        "freed_bytes_estimate": int(item.get("freed_bytes_estimate", 0) or 0),
        "interrupted": bool(item.get("interrupted", False)),
        "status": str(item.get("status") or ("cancelled" if item.get("interrupted") else "completed")),
    }


def summarize_cleanup_history() -> list[str]:
    runs = _load()
    if not runs:
        return ["🕘 [정리 이력] 이전 실행 기록 없음"]
    recent = runs[-10:]
    freed = sum(int(item.get("freed_bytes_estimate", 0) or 0) for item in recent)
    deleted = sum(int(item.get("deleted_count", 0) or 0) for item in recent)
    quarantined = sum(int(item.get("quarantined_count", 0) or 0) for item in recent)
    failed_items = sum(int(item.get("failed_count", 0) or 0) for item in recent)
    failed_runs = sum(1 for item in recent if str(item.get("status") or "") == "failed")
    cancelled_runs = sum(1 for item in recent if str(item.get("status") or ("cancelled" if item.get("interrupted") else "completed")) == "cancelled")
    return [
        f"🕘 [최근 정리 이력] {len(recent)}회 / 삭제 {deleted:,}개 / 격리 {quarantined:,}개 / "
        f"항목 실패 {failed_items:,}개 / 실행 실패 {failed_runs:,}회 / 중지 {cancelled_runs:,}회 / "
        f"예상 확보 {freed / (1024**3):.2f}GB"
    ]
