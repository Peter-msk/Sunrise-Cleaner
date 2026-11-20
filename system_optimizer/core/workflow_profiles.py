from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WorkflowProfile:
    name: str
    description: str
    values: dict[str, bool]


PROFILES: dict[str, WorkflowProfile] = {
    "빠른 점검": WorkflowProfile(
        "빠른 점검",
        "안전 후보와 저장장치 핵심 상태만 빠르게 확인",
        {"auto": True, "space_recovery": False, "selectable": False, "programs": False, "disk": False, "disk_health": True, "disk_fragmentation": False, "security_scan": True, "performance_test": False, "system_diagnostics": False, "file_analysis": False},
    ),
    "전체 점검": WorkflowProfile(
        "전체 점검",
        "정리 후보·저장장치·시스템·사용자 파일 분석을 모두 수행",
        {"auto": True, "space_recovery": True, "selectable": True, "programs": True, "disk": True, "disk_health": True, "disk_fragmentation": True, "security_scan": True, "performance_test": False, "system_diagnostics": True, "file_analysis": True},
    ),
    "진단 전용": WorkflowProfile(
        "진단 전용",
        "삭제 후보 수집을 최소화하고 읽기 전용 진단만 수행",
        {"auto": False, "space_recovery": False, "selectable": False, "programs": False, "disk": False, "disk_health": True, "disk_fragmentation": True, "security_scan": True, "performance_test": False, "system_diagnostics": True, "file_analysis": True},
    ),
    "정리 전용": WorkflowProfile(
        "정리 전용",
        "안전 정리 후보와 선택형 캐시만 검색",
        {"auto": True, "space_recovery": True, "selectable": True, "programs": True, "disk": False, "disk_health": False, "disk_fragmentation": False, "security_scan": False, "performance_test": False, "system_diagnostics": False, "file_analysis": False},
    ),
}

PROFILE_NAMES = ("사용자 지정", *PROFILES.keys())
