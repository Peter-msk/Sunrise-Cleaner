from __future__ import annotations

from collections import Counter
from typing import Dict, List

from system_optimizer.models import DeleteRecord
from system_optimizer.utils.filesystem import format_size


def _partition(records: List[DeleteRecord]) -> tuple[list[DeleteRecord], list[DeleteRecord], list[DeleteRecord], list[DeleteRecord]]:
    deleted = [r for r in records if r.status == "deleted"]
    quarantined = [r for r in records if r.status == "quarantined"]
    skipped = [r for r in records if r.status in {"skipped", "cancelled"}]
    failed = [r for r in records if r.status == "failed"]
    return deleted, quarantined, skipped, failed


def summarize_deleted_records(records: List[DeleteRecord]) -> str:
    if not records:
        return "삭제/제외 결과가 없습니다."

    deleted, quarantined, skipped, failed = _partition(records)
    total_deleted_size = sum(r.size for r in deleted)
    total_quarantined_size = sum(r.size for r in quarantined)
    lines = [
        "=== 삭제·격리·제외 결과 요약 ===",
        f"총 검토 결과: {len(records)}개",
        f"삭제 완료: {len(deleted)}개 / 확보 용량 {format_size(total_deleted_size)}",
        f"격리 완료: {len(quarantined)}개 / 복원 가능 용량 {format_size(total_quarantined_size)}",
        f"삭제 제외: {len(skipped)}개",
        f"삭제 실패: {len(failed)}개",
        "",
    ]

    if deleted:
        by_category: Dict[str, int] = {}
        counts: Dict[str, int] = {}
        for record in deleted:
            by_category[record.category] = by_category.get(record.category, 0) + record.size
            counts[record.category] = counts.get(record.category, 0) + 1
        lines.append("[삭제 완료 상세]")
        for category, size in sorted(by_category.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"- {category}: {counts.get(category, 0)}개 / {format_size(size)}")
        lines.append("")

    if quarantined:
        lines.append("[격리 완료 상세]")
        for record in quarantined:
            lines.append(f"- {record.category}: {format_size(record.size)} / 복원 목록에서 확인 가능")
        lines.append("")

    skipped_or_failed = skipped + failed
    if skipped_or_failed:
        reason_counts = Counter(record.detail_reason for record in skipped_or_failed)
        lines.append("[삭제되지 않은 사유]")
        for reason, count in reason_counts.most_common():
            lines.append(f"- {reason}: {count}개")

    return "\n".join(lines)


def build_deleted_records_text(records: List[DeleteRecord]) -> str:
    if not records:
        return "삭제/제외 결과가 없습니다."

    deleted, quarantined, skipped, failed = _partition(records)
    lines = [summarize_deleted_records(records), ""]

    if deleted:
        lines.append("=== 삭제 완료 항목 ===")
        for record in deleted:
            lines.append(f"[삭제 완료] [{record.mode}] {record.category} | {record.path} | {format_size(record.size)}")
        lines.append("")

    if quarantined:
        lines.append("=== 격리 완료 항목 ===")
        for record in quarantined:
            lines.append(f"[격리 완료] [{record.mode}] {record.category} | {record.path} | {format_size(record.size)} | 복원 가능")
        lines.append("")

    if skipped:
        lines.append("=== 삭제 제외 항목 ===")
        for record in skipped:
            lines.append(
                f"[삭제 제외] [{record.mode}] {record.category} | {record.path} | 예상 {format_size(record.size)} | 사유: {record.detail_reason}"
            )
        lines.append("")

    if failed:
        lines.append("=== 삭제 실패 항목 ===")
        for record in failed:
            lines.append(
                f"[삭제 실패] [{record.mode}] {record.category} | {record.path} | 예상 {format_size(record.size)} | 사유: {record.detail_reason}"
            )

    return "\n".join(lines)
