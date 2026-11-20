from __future__ import annotations

import os
from collections import defaultdict
from typing import DefaultDict, Iterable, List, Tuple

from system_optimizer.config import CANDIDATE_GROUP_MAX_MEMBERS, CANDIDATE_GROUP_MIN_ITEMS
from system_optimizer.core.security import candidate_requires_admin
from system_optimizer.models import CleanupCandidate

# Only leaf-style, automatically discovered cleanup candidates are grouped.
# Selectable application folders and browser profile caches remain individually
# visible because users may reasonably want to keep or delete them separately.
_GROUPABLE_CATEGORIES = {
    "임시 파일",
    "앱 패키지 임시 캐시",
    "탐색기 캐시",
    "오류 보고 캐시",
    "셰이더 캐시",
    "오류 덤프",
    "전송 최적화 캐시",
    "CBS 로그",
    "Windows 업데이트 다운로드 캐시",
    "인쇄 대기열 오류 정리",
    "폰트 캐시",
}


def candidate_display_path(candidate: CleanupCandidate) -> str:
    return str(getattr(candidate, "display_path", "") or candidate.path)


def candidate_effective_count(candidate: CleanupCandidate) -> int:
    members = tuple(getattr(candidate, "member_paths", ()) or ())
    return len(members) if members else 1


def expanded_candidate_count(candidates: Iterable[CleanupCandidate]) -> int:
    return sum(candidate_effective_count(candidate) for candidate in candidates)


def _group_key(candidate: CleanupCandidate) -> Tuple[object, ...] | None:
    if candidate.member_paths or candidate.category not in _GROUPABLE_CATEGORIES:
        return None
    return (
        candidate.category,
        candidate.reason,
        candidate.deletion_scope,
        bool(candidate.selected_by_default),
        bool(candidate.allow_under_protected),
        tuple(candidate.requires_services),
        bool(candidate_requires_admin(candidate)),
        candidate.warning,
    )


def _display_root(items: List[CleanupCandidate]) -> str:
    sources = {str(item.source or "").strip() for item in items if str(item.source or "").strip()}
    if len(sources) == 1:
        return next(iter(sources))

    paths = [item.path for item in items if item.path]
    try:
        common = os.path.commonpath(paths)
        if common and common not in {os.path.sep, os.path.splitdrive(common)[0] + os.path.sep}:
            return common
    except (ValueError, OSError):
        pass
    return f"{items[0].category} - 여러 위치"


def _make_group(items: List[CleanupCandidate]) -> CleanupCandidate:
    first = items[0]
    member_paths = tuple(item.path for item in items)
    member_sizes = tuple(max(0, int(item.size or 0)) for item in items)
    known_size = sum(member_sizes)
    needs_measurement = any(item.size <= 0 or bool(item.size_is_estimate) for item in items)
    display_root = _display_root(items)
    return CleanupCandidate(
        category=first.category,
        path=member_paths[0],
        size=known_size,
        reason=f"{first.reason} · 하위 항목 {len(member_paths):,}개 묶음",
        source=display_root,
        selected_by_default=first.selected_by_default,
        allow_under_protected=first.allow_under_protected,
        deletion_scope=first.deletion_scope,
        requires_services=tuple(first.requires_services),
        requires_admin=bool(candidate_requires_admin(first)),
        warning=first.warning,
        size_is_estimate=needs_measurement,
        size_scan_status="group-pending" if needs_measurement else "group-exact-reused",
        member_paths=member_paths,
        member_sizes=member_sizes,
        member_count=len(member_paths),
        display_path=f"{display_root}  [하위 {len(member_paths):,}개 항목]",
    )


def group_cleanup_candidates(
    candidates: List[CleanupCandidate],
    *,
    min_group_items: int = CANDIDATE_GROUP_MIN_ITEMS,
    max_group_members: int = CANDIDATE_GROUP_MAX_MEMBERS,
) -> List[CleanupCandidate]:
    """Collapse large equivalent leaf-candidate sets into safe UI groups.

    Grouping changes presentation and sizing granularity only. The delete engine
    expands every group back into individual member paths and re-runs the normal
    security checks immediately before deletion.
    """
    buckets: DefaultDict[Tuple[object, ...], List[CleanupCandidate]] = defaultdict(list)
    passthrough: List[CleanupCandidate] = []

    for candidate in candidates:
        key = _group_key(candidate)
        if key is None:
            passthrough.append(candidate)
        else:
            buckets[key].append(candidate)

    grouped: List[CleanupCandidate] = list(passthrough)
    threshold = max(2, int(min_group_items))
    chunk_size = max(threshold, int(max_group_members))

    for items in buckets.values():
        if len(items) < threshold:
            grouped.extend(items)
            continue
        for start in range(0, len(items), chunk_size):
            chunk = items[start:start + chunk_size]
            if len(chunk) < threshold:
                grouped.extend(chunk)
            else:
                grouped.append(_make_group(chunk))

    grouped.sort(
        key=lambda item: (
            bool(item.selected_by_default),
            max(0, int(item.size or 0)),
            candidate_effective_count(item),
        ),
        reverse=True,
    )
    return grouped
