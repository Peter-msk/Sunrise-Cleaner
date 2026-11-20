from __future__ import annotations

"""Execute the user-approved permanent-delete or quarantine action."""

import time
import os
import shutil
from typing import Any, Dict, List

from system_optimizer.config import DELETE_PROGRESS_MIN_INTERVAL_SECONDS
from system_optimizer.core.delete_engine import delete_candidates, get_last_delete_timing_report
from system_optimizer.core.quarantine import quarantine_candidates
from system_optimizer.core.candidate_grouping import expanded_candidate_count
from system_optimizer.models import CleanupCandidate, DeleteRecord
from system_optimizer.utils.filesystem import format_size


def system_drive_free() -> tuple[int, int]:
    drive = os.environ.get("SystemDrive", "C:") + os.sep
    try:
        usage = shutil.disk_usage(drive)
        return usage.free, usage.total
    except Exception:
        return 0, 0


def run_selected_cleanup_action(
    manager: Any,
    selected: List[CleanupCandidate],
    summary_lines: List[str],
) -> List[DeleteRecord]:
    """Run only the action explicitly chosen in the selection dialog."""
    selected_item_count = expanded_candidate_count(selected)
    selected_expected_size = sum(max(0, int(candidate.size or 0)) for candidate in selected)
    selection_action = str(getattr(selected, "action", "delete") or "delete")

    if selection_action == "quarantine":
        manager.logger.log(
            f"사용자 선택 격리 시작: 표시 그룹 {len(selected):,}개 / 실제 하위 {selected_item_count:,}개",
            "INFO",
        )
        manager.delete_progress_cb(
            0.0,
            "선택 항목 격리 준비 중...",
            "-",
            f"0/{selected_item_count} / 예상 {format_size(selected_expected_size)}",
            "run",
        )
        quarantine_results = quarantine_candidates(selected, manager.cancel_token)
        result_by_path = {item.original_path: item for item in quarantine_results}
        records = [
            DeleteRecord(
                category=candidate.category,
                path=candidate.path,
                size=(
                    result_by_path[candidate.path].size_bytes
                    if candidate.path in result_by_path
                    else candidate.size
                ),
                source=candidate.source,
                mode="사용자 선택 격리",
                status=(
                    result_by_path[candidate.path].status
                    if candidate.path in result_by_path
                    else "failed"
                ),
                detail_reason=(
                    result_by_path[candidate.path].detail
                    if candidate.path in result_by_path
                    else "격리 결과 없음"
                ),
            )
            for candidate in selected
        ]
        quarantined_count = sum(1 for item in quarantine_results if item.status == "quarantined")
        failed_count = sum(1 for item in quarantine_results if item.status == "failed")
        skipped_count = sum(1 for item in quarantine_results if item.status in {"skipped", "cancelled"})
        manager.delete_progress_cb(
            100.0,
            "선택 항목 격리 완료",
            "-",
            f"{len(quarantine_results)}/{selected_item_count} / 예상 {format_size(selected_expected_size)}",
            "done",
        )
        summary_lines.append(f"🛟 [격리 완료] {quarantined_count}개 / 실패 {failed_count}개 / 제외 {skipped_count}개")
        summary_lines.append("  - 복사본 검증 후 원본을 이동했으며, 실패 항목은 원본을 보존했습니다.")
        summary_lines.append("")
        return records

    manager.logger.log(
        f"사용자 선택 삭제 시작: 표시 그룹 {len(selected):,}개 / 실제 하위 {selected_item_count:,}개",
        "INFO",
    )
    manager.free_before_delete = system_drive_free()[0]
    delete_count_display = f"0/{selected_item_count} / 예상 {format_size(selected_expected_size)}"
    manager.delete_progress_cb(0.0, "선택 항목 삭제 준비 중...", "-", delete_count_display, "run")

    last_delete_emit_at = 0.0
    last_delete_emit_key = ""

    def selected_delete_cb(idx: int, total: int, path: str) -> None:
        nonlocal last_delete_emit_at, last_delete_emit_key
        now = time.monotonic()
        key = f"{idx}/{total}:{path}"
        is_boundary = idx <= 1 or idx >= total
        is_internal_status = "내부 정리 중" in path or "고속 정리 중" in path or "정밀 재시도" in path
        if (
            is_boundary
            or is_internal_status
            or key != last_delete_emit_key
            and now - last_delete_emit_at >= DELETE_PROGRESS_MIN_INTERVAL_SECONDS
        ):
            pct = (float(idx) / max(1.0, float(total))) * 100.0
            manager.delete_progress_cb(
                pct,
                "선택 항목 삭제 진행 중...",
                path,
                f"{idx}/{total} / 예상 {format_size(selected_expected_size)}",
                "run",
            )
            last_delete_emit_at = now
            last_delete_emit_key = key

    records = delete_candidates(
        selected,
        manager.cancel_token,
        manager.logger,
        selected_delete_cb,
        mode="사용자 선택 삭제",
    )
    _timing_json_path, timing_text_path = get_last_delete_timing_report()
    deleted_records = [record for record in records if record.status == "deleted"]
    skipped_records = [record for record in records if record.status == "skipped"]
    failed_records = [record for record in records if record.status == "failed"]
    total_deleted = sum(record.size for record in deleted_records)
    free_after = system_drive_free()[0]
    gained = max(0, free_after - manager.free_before_delete) if manager.free_before_delete else 0
    if free_after:
        manager.logger.log(
            f"실제 확보(디스크 기준): {format_size(gained)} | 현재 여유 {format_size(free_after)}",
            "INFO",
        )
    manager.delete_progress_cb(
        100.0,
        "선택 항목 삭제 완료",
        "-",
        f"{len(records)}/{selected_item_count} / 예상 {format_size(selected_expected_size)}",
        "done",
    )
    summary_lines.append(f"✅ [삭제 완료] {len(deleted_records)}개 / 예상 확보 용량 {format_size(total_deleted)}")
    if free_after:
        summary_lines.append(f"💽 [디스크 기준 실제 확보] {format_size(gained)} / 현재 여유 {format_size(free_after)}")
    summary_lines.append(f"⚠ [삭제 제외] {len(skipped_records)}개 / [삭제 실패] {len(failed_records)}개")
    if timing_text_path:
        summary_lines.append(f"⏱ [삭제 시간 분석] {timing_text_path}")
    if skipped_records or failed_records:
        reason_counts: Dict[str, int] = {}
        for record in skipped_records + failed_records:
            reason_counts[record.detail_reason] = reason_counts.get(record.detail_reason, 0) + 1
        summary_lines.append("  - 삭제되지 않은 사유 요약:")
        for reason, count in sorted(reason_counts.items(), key=lambda item: item[1], reverse=True):
            summary_lines.append(f"      * {reason}: {count}개")
    summary_lines.append("")
    return records
