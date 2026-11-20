from __future__ import annotations

"""Small central dictionary for the v3.5 surfaces.

Legacy screens remain Korean for compatibility; new dashboards, settings and
accessibility surfaces use this dictionary so language support can grow without
spreading conditionals through the workflow/core layers.
"""

LANGUAGE_NAMES = ("한국어", "English")
LANGUAGE_CODES = {"한국어": "ko", "English": "en", "ko": "ko", "en": "en"}

TEXT = {
    "ko": {
        "capacity_title": "드라이브 용량 현황",
        "capacity_subtitle": "사용 비율과 여유 공간을 드라이브별로 요약합니다.",
        "capacity_empty": "검사 후 드라이브별 용량 정보가 표시됩니다.",
        "used": "사용",
        "total": "총",
        "free": "여유",
        "reclaimable": "확보",
        "no_change": "변화 없음",
        "before_after": "전후",
        "system_volume": "시스템 볼륨",
        "status": "상태",
        "accessibility_summary": "접근성 요약",
        "unknown_capacity": "용량 확인 불가",
        "settings_saved": "운영 설정을 저장했습니다.",
    },
    "en": {
        "capacity_title": "Drive capacity",
        "capacity_subtitle": "Shows used ratio and free space by drive.",
        "capacity_empty": "Run a check to show drive capacity.",
        "used": "Used",
        "total": "Total",
        "free": "Free",
        "reclaimable": "Recoverable",
        "no_change": "No change",
        "before_after": "Delta",
        "system_volume": "System volume",
        "status": "Status",
        "accessibility_summary": "Accessibility summary",
        "unknown_capacity": "Capacity unavailable",
        "settings_saved": "Operating settings saved.",
    },
}


def normalize_language(value: str | None) -> str:
    return LANGUAGE_CODES.get(str(value or "").strip(), "ko")


def display_language(code: str | None) -> str:
    return "English" if normalize_language(code) == "en" else "한국어"


def tr(key: str, language: str | None = "ko") -> str:
    code = normalize_language(language)
    return TEXT.get(code, TEXT["ko"]).get(key, TEXT["ko"].get(key, key))
