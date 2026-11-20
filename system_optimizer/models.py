from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Tuple


@dataclass
class ProgramInfo:
    name: str
    install_date: Optional[datetime]
    version: str = ""
    publisher: str = ""
    install_location: str = ""


@dataclass
class CleanupCandidate:
    category: str
    path: str
    size: int
    reason: str
    source: str
    selected_by_default: bool = False
    allow_under_protected: bool = False
    deletion_scope: str = "safe"
    requires_services: Tuple[str, ...] = field(default_factory=tuple)
    requires_admin: bool = False
    warning: str = ""
    size_is_estimate: bool = False
    size_scan_status: str = "pending"
    # v2.8.1: large sets of equivalent leaf candidates are represented as one
    # UI group. The delete engine expands and revalidates every member path.
    member_paths: Tuple[str, ...] = field(default_factory=tuple)
    # Preserve the measured/known size of each grouped leaf. v2.8.1 divided the
    # aggregate group size equally during expansion, which made result reports
    # show the same size for every file and could select the wrong delete path.
    member_sizes: Tuple[int, ...] = field(default_factory=tuple)
    member_count: int = 0
    display_path: str = ""
    # Policy results are calculated in the workflow thread so the Tk dialog
    # never performs filesystem/security checks while drawing thousands of rows.
    deletable_now_cache: Optional[bool] = None
    unavailable_reason_cache: str = ""
    permission_note_cache: str = ""


@dataclass
class DeleteRecord:
    category: str
    path: str
    size: int
    source: str
    mode: str
    status: str = "deleted"
    detail_reason: str = "삭제 완료"
