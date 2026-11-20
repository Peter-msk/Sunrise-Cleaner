from __future__ import annotations


def extract_top_issue(summary_text: str) -> tuple[str, str]:
    lines = [line.strip() for line in summary_text.splitlines() if line.strip()]
    for keyword, state in (("[즉시 백업", "critical"), ("[주의]", "warning"), ("[관찰 필요]", "observe")):
        for line in lines:
            if keyword in line:
                return line[:180], state
    for line in lines:
        if "Windows 시스템 건강 진단" in line or "저장장치 건강 진단" in line:
            return line[:180], "normal"
    return "진단 결과는 선택 드라이브 분석 카드와 리포트 저장에서 확인할 수 있습니다.", "normal"
