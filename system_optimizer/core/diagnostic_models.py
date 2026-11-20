from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DiagnosticCheck:
    key: str
    title: str
    status: str
    summary: str
    detail: str = ""
    requires_admin: bool = False
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class IssueCard:
    severity: str
    title: str
    evidence: str
    recommendation: str
    confidence: str = "보통"


@dataclass(frozen=True)
class SystemDiagnosticResult:
    checks: tuple[DiagnosticCheck, ...] = ()
    cards: tuple[IssueCard, ...] = ()
    summary_lines: tuple[str, ...] = ()
    final_state: str = "done"
    metadata: dict[str, object] = field(default_factory=dict)
