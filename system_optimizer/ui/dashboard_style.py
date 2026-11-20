from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DashboardStyle:
    nav_width: int = 188
    nav_width_compact: int = 188
    nav_width_laptop: int = 188
    detail_width: int = 328
    detail_width_compact: int = 328
    detail_width_laptop: int = 328
    header_height: int = 90
    header_height_laptop: int = 90
    content_gap: int = 10
    section_gap: int = 8
    card_radius_hint: int = 9
    summary_height: int = 108
    summary_height_laptop: int = 108
    tab_height: int = 44
    tab_height_laptop: int = 44
    drive_row_height: int = 40
    drive_row_height_laptop: int = 40
    findings_row_height: int = 40
    findings_row_height_laptop: int = 40
    findings_panel_min_height: int = 294
    findings_panel_min_height_laptop: int = 294
    action_button_height: int = 48
    action_button_height_laptop: int = 48
    small_button_height: int = 42
    body_font_size: int = 10
    body_font_size_laptop: int = 10
    action_font_size: int = 10
    action_font_size_laptop: int = 10
    section_title_font_size: int = 11
    section_title_font_size_laptop: int = 11
    primary_font_size: int = 11
    primary_font_size_laptop: int = 11
    action_button_pady: int = 7
    action_button_pady_laptop: int = 7
    primary_button_pady: int = 10
    primary_button_pady_laptop: int = 10
    donut_width: int = 180
    donut_height: int = 134
    donut_width_compact: int = 180
    donut_height_compact: int = 134
    donut_width_laptop: int = 180
    donut_height_laptop: int = 134
    content_pad_x: int = 12
    content_pad_y: int = 8
    laptop_breakpoint_width: int = 1100
    compact_breakpoint_width: int = 1180


STYLE = DashboardStyle()
