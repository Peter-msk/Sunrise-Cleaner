from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Capability:
    key: str
    title: str
    available: bool
    detail: str
    fallback: str = ""


def collect_capabilities() -> tuple[Capability, ...]:
    is_windows = os.name == "nt"
    checks: Iterable[Capability] = (
        Capability("windows", "Windows 실행환경", is_windows, "Windows" if is_windows else os.name, "소스 검증만 가능"),
        Capability("chkdsk", "CHKDSK 읽기 전용", is_windows and bool(shutil.which("chkdsk")), shutil.which("chkdsk") or "명령 없음", "파일시스템 점검 미확인"),
        Capability("fsutil", "더티 비트·파일시스템 조회", is_windows and bool(shutil.which("fsutil")), shutil.which("fsutil") or "명령 없음", "상태 미확인"),
        Capability("wevtutil", "Windows 이벤트 로그", is_windows and bool(shutil.which("wevtutil")), shutil.which("wevtutil") or "명령 없음", "오류 이벤트 분석 생략"),
        Capability("wmic", "레거시 WMI 보조 조회", is_windows and bool(shutil.which("wmic")), shutil.which("wmic") or "명령 없음", "Native/WMI 결과만 사용"),
        Capability("regsvr32", "ActiveX 등록 해제", is_windows and bool(shutil.which("regsvr32")), shutil.which("regsvr32") or "명령 없음", "ActiveX 자동 제거 잠금"),
    )
    return tuple(checks)


def capability_summary_lines() -> list[str]:
    lines = ["[Windows 기능 지원 상태]"]
    for item in collect_capabilities():
        state = "지원" if item.available else "미지원/미확인"
        fallback = f" / 대체: {item.fallback}" if item.fallback and not item.available else ""
        lines.append(f"- {item.title}: {state} ({item.detail}){fallback}")
    return lines
