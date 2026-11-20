from __future__ import annotations

from dataclasses import dataclass

from system_optimizer.config import COLORS


_STATUS_COLORS = {
    "healthy": COLORS["success"],
    "normal": COLORS["success"],
    "observe": COLORS["accent"],
    "warning": COLORS["accent_dark"],
    "critical": COLORS["warning"],
    "backup": COLORS["warning"],
    "unknown": COLORS["muted"],
}


def status_color(value: str) -> str:
    """Return the shared semantic color for a drive-analysis status."""
    return _STATUS_COLORS.get(str(value).lower(), COLORS["muted"])


@dataclass(frozen=True)
class DriveAnalysisStyle:
    section_top_gap: int = 6
    section_header_height: int = 34
    section_header_x: int = 8
    section_header_y: int = 4
    header_bottom_gap: int = 0
    header_action_gap: int = 5
    section_body_x: int = 4
    section_body_bottom: int = 4
    card_outer_x: int = 4
    card_top_gap: int = 3
    card_column_gap: int = 5
    card_bottom_gap: int = 3
    card_header_height: int = 27
    card_body_x: int = 6
    card_body_top: int = 3
    card_body_bottom: int = 4
    donut_column_width: int = 112
    donut_width: int = 104
    donut_height: int = 58
    donut_supersample: int = 6
    card_info_gap: int = 5
    card_text_wrap: int = 198
    detail_text_wrap: int = 276
    action_separator_gap: int = 3
    action_top_gap: int = 3
    action_bottom_gap: int = 1
    action_button_gap: int = 4
    action_button_width: int = 8
    summary_strip_y: int = 5
    summary_strip_x: int = 8
    summary_strip_height: int = 44
    main_max_columns: int = 3
    main_max_cards: int = 3
    popup_max_columns: int = 3
    popup_page_size: int = 6
    popup_card_min_width: int = 310
    auto_window_min_width_three_cards: int = 1120
    auto_window_min_height: int = 760
    auto_window_screen_margin: int = 56


STYLE = DriveAnalysisStyle()
