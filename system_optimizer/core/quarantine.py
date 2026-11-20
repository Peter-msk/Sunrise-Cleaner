from __future__ import annotations

"""User-area quarantine and restore ledger.

Quarantine is an explicit user action, separate from permanent deletion.  A
file is copied into the app state area, verified with SHA-256, and only then is
the original removed.  Directories, links/reparse points, protected paths and
oversized files are refused so a failed operation leaves the original intact.
"""

import hashlib
import json
import os
import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from system_optimizer.config import (
    APP_VERSION,
    QUARANTINE_DEFAULT_RETENTION_DAYS,
    QUARANTINE_MAX_FILE_BYTES,
    QUARANTINE_MAX_RETENTION_DAYS,
)
from system_optimizer.core.path_safety import inspect_deletion_target
from system_optimizer.models import CleanupCandidate
from system_optimizer.utils.filesystem import format_size, is_reparse_or_symlink, safe_realpath
from system_optimizer.utils.paths import get_app_state_dir


QUARANTINE_SCHEMA_VERSION = 1
DEFAULT_RETENTION_DAYS = QUARANTINE_DEFAULT_RETENTION_DAYS
MAX_QUARANTINE_FILE_BYTES = QUARANTINE_MAX_FILE_BYTES


@dataclass(frozen=True)
class QuarantineItem:
    item_id: str
    original_path: str
    quarantine_path: str
    size_bytes: int
    sha256: str
    created_utc: str
    expires_utc: str
    status: str = "quarantined"
    detail: str = ""


@dataclass(frozen=True)
class QuarantineRecord:
    item_id: str
    original_path: str
    status: str
    size_bytes: int
    detail: str


def quarantine_root() -> Path:
    root = Path(get_app_state_dir()) / "quarantine"
    root.mkdir(parents=True, exist_ok=True)
    return root


def manifest_path() -> Path:
    return quarantine_root() / "quarantine_manifest.json"


def _safe_quarantine_path(relative_path: str) -> Path | None:
    """Resolve a manifest path only when it stays inside the quarantine root."""
    try:
        root = quarantine_root()
        relative = Path(str(relative_path))
        if relative.is_absolute():
            return None
        root_abs = os.path.normcase(os.path.abspath(os.fspath(root)))
        target_abs = os.path.normcase(os.path.abspath(os.path.join(root_abs, os.fspath(relative))))
        if os.path.commonpath((target_abs, root_abs)) != root_abs:
            return None
        target = Path(target_abs)
        if os.path.lexists(os.fspath(target)) and is_reparse_or_symlink(os.fspath(target)):
            return None
        return target
    except (OSError, ValueError):
        return None


def _load_records() -> list[dict[str, object]]:
    path = manifest_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw.get("schema_version") != QUARANTINE_SCHEMA_VERSION:
            return []
        records = raw.get("items", [])
        return [item for item in records if isinstance(item, dict)]
    except (OSError, ValueError, TypeError):
        return []


def _save_records(records: Iterable[dict[str, object]]) -> None:
    path = manifest_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    payload = {"schema_version": QUARANTINE_SCHEMA_VERSION, "app_version": APP_VERSION, "items": list(records)}
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _user_roots() -> tuple[Path, ...]:
    values = [
        os.environ.get("USERPROFILE"),
        os.environ.get("LOCALAPPDATA"),
        os.environ.get("APPDATA"),
        os.environ.get("TEMP"),
        os.environ.get("TMP"),
        str(Path.home()),
        tempfile.gettempdir(),
    ]
    roots: list[Path] = []
    seen: set[str] = set()
    for raw in values:
        if not raw:
            continue
        try:
            path = Path(safe_realpath(os.fspath(raw)))
            key = os.path.normcase(str(path))
            if key not in seen:
                seen.add(key)
                roots.append(path)
        except (OSError, ValueError):
            continue
    return tuple(roots)


def is_user_area_path(path: str) -> bool:
    try:
        target = Path(safe_realpath(path))
        # A restored original path is expected to be absent. The helper used
        # for destructive targets treats a missing path as unsafe, so inspect
        # link/reparse metadata only when the path currently exists.
        if os.path.lexists(str(path)) and is_reparse_or_symlink(str(path)):
            return False
        for root in _user_roots():
            try:
                if os.path.commonpath((os.path.normcase(str(target)), os.path.normcase(str(root)))) == os.path.normcase(str(root)):
                    return True
            except ValueError:
                continue
    except (OSError, ValueError):
        return False
    return False


def quarantine_eligibility(candidate: CleanupCandidate) -> tuple[bool, str]:
    path = str(candidate.path or "")
    if not path or candidate.member_paths:
        return False, "그룹 후보는 격리 전에 개별 항목으로 선택해야 합니다"
    if not is_user_area_path(path):
        return False, "사용자 영역 파일만 격리할 수 있습니다"
    try:
        target = Path(path)
        if target.is_dir():
            return False, "폴더는 복구 범위가 커서 격리 대상에서 제외됩니다"
        if not target.is_file() or target.is_symlink():
            return False, "일반 파일만 격리할 수 있습니다"
        if target.stat().st_size > MAX_QUARANTINE_FILE_BYTES:
            return False, f"파일 크기가 제한({format_size(MAX_QUARANTINE_FILE_BYTES)})을 초과합니다"
    except OSError as exc:
        return False, f"파일 확인 실패: {exc}"
    safety = inspect_deletion_target(path)
    if not safety.allowed:
        return False, f"안전 정책상 격리 제외: {safety.reason}"
    if candidate.requires_admin or candidate.requires_services or candidate.allow_under_protected:
        return False, "관리자·서비스·보호 영역 후보는 격리 대상에서 제외됩니다"
    return True, "격리 가능"


def _record_item(record: dict[str, object]) -> QuarantineItem:
    return QuarantineItem(
        item_id=str(record.get("item_id", "")),
        original_path=str(record.get("original_path", "")),
        quarantine_path=str(record.get("quarantine_path", "")),
        size_bytes=int(record.get("size_bytes", 0) or 0),
        sha256=str(record.get("sha256", "")),
        created_utc=str(record.get("created_utc", "")),
        expires_utc=str(record.get("expires_utc", "")),
        status=str(record.get("status", "quarantined")),
        detail=str(record.get("detail", "")),
    )


def list_quarantine_items(*, include_restored: bool = False) -> tuple[QuarantineItem, ...]:
    items = [_record_item(record) for record in _load_records()]
    if not include_restored:
        items = [item for item in items if item.status == "quarantined"]
    return tuple(items)


def quarantine_candidates(
    candidates: Iterable[CleanupCandidate],
    cancel_token: threading.Event | None = None,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> tuple[QuarantineRecord, ...]:
    retention = max(1, min(int(retention_days or DEFAULT_RETENTION_DAYS), QUARANTINE_MAX_RETENTION_DAYS))
    records = _load_records()
    results: list[QuarantineRecord] = []
    for candidate in candidates:
        if cancel_token and cancel_token.is_set():
            results.append(QuarantineRecord("", str(candidate.path), "cancelled", 0, "사용자 중지 요청·원본 보존"))
            break
        allowed, reason = quarantine_eligibility(candidate)
        if not allowed:
            results.append(QuarantineRecord("", str(candidate.path), "skipped", 0, reason))
            continue
        source = Path(candidate.path)
        item_id = uuid.uuid4().hex
        destination = quarantine_root() / item_id / source.name
        copied = False
        size = 0
        digest = ""
        try:
            destination.parent.mkdir(parents=True, exist_ok=False)
            source_digest = _hash_file(source)
            size = int(source.stat().st_size)
            shutil.copy2(source, destination)
            copied = True
            digest = _hash_file(destination)
            if source_digest != digest or int(destination.stat().st_size) != size:
                raise IOError("복사본 SHA-256 또는 크기 검증 불일치")
            created = datetime.now(timezone.utc)
            record = {
                "item_id": item_id,
                "original_path": str(source),
                "quarantine_path": str(destination.relative_to(quarantine_root())),
                "size_bytes": size,
                "sha256": digest,
                "created_utc": created.isoformat(),
                "expires_utc": (created + timedelta(days=retention)).isoformat(),
                "status": "quarantined",
                "detail": "복사본 해시 검증 후 원본 이동 완료",
            }
            os.remove(source)
            records.append(record)
            results.append(QuarantineRecord(item_id, str(source), "quarantined", size, "복사본 검증 후 격리 완료"))
        except Exception as exc:
            # Never remove the source when copy, verification or source removal
            # fails.  A verified copy may remain for forensic/support purposes.
            if copied and destination.exists() and source.exists():
                detail = f"원본 보존·검증 복사본 유지: {exc}"
            else:
                detail = f"원본 보존: {exc}"
                try:
                    if destination.exists():
                        destination.unlink()
                    destination.parent.rmdir()
                except OSError:
                    pass
            results.append(QuarantineRecord(item_id, str(source), "failed", size, detail))
    _save_records(records)
    return tuple(results)


def _find_manifest_record(item_id: str) -> tuple[list[dict[str, object]], dict[str, object] | None]:
    records = _load_records()
    for record in records:
        if str(record.get("item_id", "")) == str(item_id):
            return records, record
    return records, None


def restore_quarantine_item(item_id: str) -> QuarantineRecord:
    records, raw = _find_manifest_record(item_id)
    if raw is None:
        return QuarantineRecord(str(item_id), "", "failed", 0, "격리 목록에 없는 항목")
    item = _record_item(raw)
    if item.status != "quarantined":
        return QuarantineRecord(item.item_id, item.original_path, "skipped", item.size_bytes, "이미 복원·처리된 항목")
    source = _safe_quarantine_path(item.quarantine_path)
    target = Path(item.original_path)
    if source is None or not source.is_file() or is_reparse_or_symlink(str(source)) or not is_user_area_path(item.original_path):
        return QuarantineRecord(item.item_id, item.original_path, "failed", item.size_bytes, "격리 복사본 또는 원본 경로 안전검증 실패")
    if target.exists():
        return QuarantineRecord(item.item_id, item.original_path, "skipped", item.size_bytes, "원래 경로에 새 파일이 있어 덮어쓰지 않음")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_target = target.with_name(f".{target.name}.{item.item_id}.restore.tmp")
    try:
        shutil.copy2(source, temp_target)
        if _hash_file(temp_target) != item.sha256:
            raise IOError("복원 파일 SHA-256 검증 불일치")
        os.replace(temp_target, target)
        raw["status"] = "restored"
        raw["detail"] = "사용자 요청으로 해시 검증 후 복원"
        raw["restored_utc"] = datetime.now(timezone.utc).isoformat()
        _save_records(records)
        return QuarantineRecord(item.item_id, item.original_path, "restored", item.size_bytes, "복원 완료")
    except Exception as exc:
        try:
            temp_target.unlink(missing_ok=True)
        except OSError:
            pass
        return QuarantineRecord(item.item_id, item.original_path, "failed", item.size_bytes, f"복원 실패·격리 복사본 보존: {exc}")


def purge_expired_quarantine(*, approved: bool = False, now: datetime | None = None) -> tuple[QuarantineRecord, ...]:
    if not approved:
        return ()
    current = now or datetime.now(timezone.utc)
    records, results = _load_records(), []
    changed = False
    for raw in records:
        item = _record_item(raw)
        if item.status != "quarantined":
            continue
        try:
            expires = datetime.fromisoformat(item.expires_utc.replace("Z", "+00:00"))
        except ValueError:
            continue
        if expires > current:
            continue
        path = _safe_quarantine_path(item.quarantine_path)
        if path is None:
            results.append(QuarantineRecord(item.item_id, item.original_path, "failed", item.size_bytes, "격리 경로 안전검증 실패"))
            continue
        try:
            path.unlink(missing_ok=True)
            try:
                path.parent.rmdir()
            except OSError:
                pass
            raw["status"] = "purged"
            raw["detail"] = "보존 기간 만료 후 사용자 승인으로 영구 삭제"
            changed = True
            results.append(QuarantineRecord(item.item_id, item.original_path, "purged", item.size_bytes, "보존 기간 만료 항목 삭제"))
        except OSError as exc:
            results.append(QuarantineRecord(item.item_id, item.original_path, "failed", item.size_bytes, f"영구 삭제 실패: {exc}"))
    if changed:
        _save_records(records)
    return tuple(results)


def quarantine_summary() -> list[str]:
    items = list_quarantine_items()
    size = sum(max(0, item.size_bytes) for item in items)
    return [
        f"🛟 [격리·복원] 보관 {len(items):,}개 / {format_size(size)} / 기본 보존 {DEFAULT_RETENTION_DAYS}일",
        "  - 복사본 SHA-256 검증 후 원본을 이동하며, 복사·검증·복원 실패 시 원본/격리본을 보존합니다.",
        "  - 격리 목록의 영구 삭제는 보존 기간이 지나도 별도 사용자 승인 없이는 수행하지 않습니다.",
    ]
