from __future__ import annotations

# Backward-compatible cleanup facade. New code should import each feature module directly.
from system_optimizer.core.auto_cleanup import build_auto_cleanup_candidates
from system_optimizer.core.cleanup_report import build_deleted_records_text, summarize_deleted_records
from system_optimizer.core.delete_engine import delete_candidates, robust_delete
from system_optimizer.core.selectable_cleanup import (
    collect_installed_tokens,
    detect_selectable_cleanup_candidates,
    is_running_related,
    scan_junk_profile,
)

__all__ = [
    "build_auto_cleanup_candidates",
    "build_deleted_records_text",
    "collect_installed_tokens",
    "delete_candidates",
    "detect_selectable_cleanup_candidates",
    "is_running_related",
    "robust_delete",
    "scan_junk_profile",
    "summarize_deleted_records",
]
