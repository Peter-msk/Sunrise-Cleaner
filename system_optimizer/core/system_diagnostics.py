from __future__ import annotations

import threading
from collections import Counter
from typing import Callable

from system_optimizer.core.cleanup_history import summarize_cleanup_history
from system_optimizer.core.diagnostic_models import DiagnosticCheck, IssueCard, SystemDiagnosticResult
from system_optimizer.core.startup_analysis import analyze_startup_entries, collect_startup_entries
from system_optimizer.core.system_integrity import run_system_integrity_checks
from system_optimizer.core.windows_update_health import collect_windows_update_health

ProgressCB = Callable[[float, str], None]

_SEVERITY_ORDER = {"immediate": 4, "warning": 3, "observe": 2, "unknown": 1, "normal": 0, "unsupported": 0, "requires_admin": 1}


def _card_for(check: DiagnosticCheck) -> IssueCard | None:
    if check.status == "normal":
        return None
    if check.status in {"warning", "failed", "timeout"}:
        severity = "주의"
        recommendation = "중요 작업을 저장하고 상세 결과를 확인하세요. 자동 복구는 실행하지 않습니다."
        confidence = "높음" if check.status == "warning" else "보통"
    elif check.status == "requires_admin":
        severity = "관찰 필요"
        recommendation = "현재 Windows 권한으로 생략된 점검입니다. 다른 읽기 전용 결과를 확인하세요."
        confidence = "높음"
    else:
        severity = "관찰 필요"
        recommendation = "지원 여부와 상세 로그를 확인하세요."
        confidence = "보통"
    return IssueCard(severity, check.title, check.summary, recommendation, confidence)


def collect_system_diagnostics(cancel_token: threading.Event, progress_cb: ProgressCB | None = None) -> SystemDiagnosticResult:
    checks: list[DiagnosticCheck] = []
    if progress_cb:
        progress_cb(0.05, "Windows 구성요소·시스템 파일 검사 준비")
    checks.extend(run_system_integrity_checks(cancel_token, progress_cb))
    if cancel_token.is_set():
        return SystemDiagnosticResult(tuple(checks), (), tuple(), "warn")
    if progress_cb:
        progress_cb(0.68, "Windows Update 서비스·재부팅·캐시 상태 조회")
    checks.extend(collect_windows_update_health(cancel_token))
    if progress_cb:
        progress_cb(0.84, "시작프로그램 고아·중복 항목 분석")
    checks.extend(analyze_startup_entries(collect_startup_entries()))

    cards = tuple(card for check in checks if (card := _card_for(check)) is not None)
    counts = Counter(card.severity for card in cards)
    final_state = "warn" if counts.get("주의") else "done"
    summary = ["🩺 [Windows 시스템 건강 진단] 읽기 전용·자동 복구 없음"]
    for check in checks:
        summary.append(f"  - {check.title}: {check.summary} [{check.status}]")
    if cards:
        summary.append("  - 주요 문제 카드:")
        for card in cards[:8]:
            summary.append(f"      [{card.severity}] {card.title} · {card.evidence} · 권고: {card.recommendation}")
    summary.extend(summarize_cleanup_history())
    summary.append("")
    return SystemDiagnosticResult(tuple(checks), cards, tuple(summary), final_state, {"card_count": len(cards)})
