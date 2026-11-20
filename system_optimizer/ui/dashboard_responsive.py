from __future__ import annotations

"""Fixed-window dashboard layout and responsive text-width controller."""

import tkinter as tk

from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.home_page import apply_home_responsive_widths, set_home_mode


def set_workspace_mode(app, mode: str) -> None:
    laptop = mode == "laptop"
    compact = mode == "compact"
    # Keep the visible content and control sizes stable while resizing
    # vertically. Expandable page/card rows absorb the height changes.
    minimum_floor = False
    vertical_compact = False
    set_home_mode(app, "laptop" if laptop else mode)
    row = getattr(app, "dashboard_summary_row", None)
    if row is not None:
        row.configure(height=STYLE.summary_height_laptop if laptop else STYLE.summary_height)
        for card in getattr(app, "dashboard_summary_cards", ()):
            try:
                card.sunrise_title.configure(font=("Malgun Gothic", 9 if laptop else 9 if compact else STYLE.section_title_font_size, "bold"))
                card.sunrise_value.configure(font=("Malgun Gothic", 10 if laptop else 13, "bold"))
                card.sunrise_icon_wrap.configure(width=26 if minimum_floor else 28 if laptop else 34, height=26 if minimum_floor else 28 if laptop else 34)
                if laptop:
                    card.sunrise_detail.pack_forget()
                    card.sunrise_chevron.pack_forget()
                else:
                    if not card.sunrise_detail.winfo_manager():
                        card.sunrise_detail.pack(fill="x", pady=(2, 0))
                    if not card.sunrise_chevron.winfo_manager():
                        card.sunrise_chevron.pack(side="right", padx=(4, 0), fill="y")
            except tk.TclError:
                pass
    center_shell = getattr(app, "dashboard_center_shell", None)
    if center_shell is not None:
        try:
            center_shell.configure(padx=0, pady=0)
        except tk.TclError:
            pass
    for button in getattr(app, "dashboard_tab_buttons", {}).values():
        try:
            button.configure(font=("Malgun Gothic", STYLE.action_font_size, "bold"), padx=7 if minimum_floor else 10, pady=5 if minimum_floor else 7)
        except tk.TclError:
            pass
    # Cleanup options are compact plus/check selector rows. Keep their natural
    # height and uniform row gap; spare card height stays below the top-aligned
    # option list and above its always-visible selection summary.
    for card in getattr(app, "dashboard_cleanup_groups", {}).values():
        try:
            title_label = card.sunrise_cleanup_title
            description_label = card.sunrise_cleanup_description
            items = card.sunrise_cleanup_items
            title_label.configure(font=("Malgun Gothic", STYLE.section_title_font_size_laptop if laptop else STYLE.section_title_font_size, "bold"))
            title_label.pack_configure(padx=7 if minimum_floor else 8, pady=(3, 0))
            if laptop or vertical_compact:
                description_label.pack_forget()
            elif description_label.winfo_manager():
                description_label.pack_configure(fill="x", padx=8, pady=(0, 2))
            else:
                description_label.pack(fill="x", padx=8, pady=(0, 2))
            items.grid_configure(padx=6 if minimum_floor else 7, pady=(1, 1))
            for button in getattr(card, "sunrise_cleanup_checks", ()):
                option_row = int(button.grid_info().get("row", 0))
                items.grid_rowconfigure(option_row, weight=0)
            hint_label = getattr(card, "sunrise_cleanup_hint", None)
            if hint_label is not None:
                if vertical_compact:
                    hint_label.grid_remove()
                elif not hint_label.winfo_manager():
                    hint_label.grid(row=0, column=1, sticky="e")
        except (tk.TclError, AttributeError):
            pass
    for button in getattr(app, "dashboard_cleanup_option_buttons", ()):
        try:
            button.configure(
                font=("Malgun Gothic", STYLE.action_font_size_laptop if laptop else STYLE.action_font_size, "bold"),
                pady=1,
                padx=7 if minimum_floor else 9 if laptop else 10,
            )
        except tk.TclError:
            pass
    drive_action_description = getattr(app, "dashboard_drive_action_description", None)
    if drive_action_description is not None:
        try:
            if not drive_action_description.winfo_manager():
                drive_action_description.pack(side="left", fill="x", expand=True)
        except tk.TclError:
            pass
    drive_action_title = getattr(app, "dashboard_drive_action_title", None)
    drive_tools_title = getattr(app, "dashboard_drive_tools_title", None)
    if drive_tools_title is not None:
        try:
            if vertical_compact or minimum_floor:
                drive_tools_title.grid_remove()
            elif not drive_tools_title.winfo_manager():
                drive_tools_title.grid(row=0, column=0, sticky="w", pady=(0, 6))
        except tk.TclError:
            pass
    for label in (drive_action_title, drive_tools_title):
        if label is not None:
            try:
                label.configure(font=("Malgun Gothic", -15 if label is drive_action_title else -14, "bold"))
            except tk.TclError:
                pass
    for button in getattr(app, "dashboard_primary_action_buttons", ()):
        try:
            button.configure(
                font=("Malgun Gothic", -15, "bold"),
                pady=3 if minimum_floor or vertical_compact else 4,
            )
        except tk.TclError:
            pass
    for button in getattr(app, "dashboard_tool_buttons", ()):
        try:
            button.configure(
                font=("Malgun Gothic", -14, "bold"),
                pady=1 if minimum_floor or vertical_compact else 2,
            )
        except tk.TclError:
            pass

    actions_body = getattr(app, "dashboard_drive_actions_body", None)
    tools_shell = getattr(app, "dashboard_drive_tools_shell", None)
    tools_grid = getattr(app, "dashboard_drive_tools_grid", None)
    if actions_body is not None:
        try:
            actions_body.grid_rowconfigure(2, weight=0 if (minimum_floor or vertical_compact) else 1)
        except tk.TclError:
            pass
    if tools_shell is not None:
        try:
            tools_shell.grid_rowconfigure(1, weight=0 if (minimum_floor or vertical_compact) else 1)
        except tk.TclError:
            pass
    if tools_grid is not None:
        try:
            # R02 adds a third result-shortcut row; keep the same card budget
            # by using a compact row floor instead of growing the whole page.
            tool_h = 24 if minimum_floor else 26
            for tool_row in range(3):
                tools_grid.grid_rowconfigure(
                    tool_row,
                    weight=0 if (minimum_floor or vertical_compact) else 1,
                    minsize=tool_h,
                )
        except tk.TclError:
            pass

    drive_rows_canvas = getattr(app, "dashboard_drive_rows_canvas", None)
    if drive_rows_canvas is not None:
        visible = int(getattr(app, "dashboard_drive_visible_rows", 1) or 1)
        row_h = STYLE.drive_row_height_laptop if (laptop or minimum_floor) else STYLE.drive_row_height
        try:
            drive_rows_canvas.configure(height=visible * (row_h + 5))
        except tk.TclError:
            pass

    # compact row height without re-creating the table
    for widgets in getattr(app, "dashboard_drive_rows", {}).values():
        try:
            widgets["frame"].configure(height=STYLE.drive_row_height_laptop if (laptop or minimum_floor) else STYLE.drive_row_height)
        except tk.TclError:
            pass

    # The four fixed finding rows use explicit heights so Windows DPI/layout
    # negotiation cannot squeeze them back to the old cramped ~27px rows.
    finding_height = STYLE.findings_row_height_laptop if (laptop or vertical_compact or minimum_floor) else STYLE.findings_row_height
    findings_min_height = STYLE.findings_panel_min_height_laptop if (laptop or vertical_compact or minimum_floor) else STYLE.findings_panel_min_height
    drive_page = getattr(app, "dashboard_drive_page", None)
    drive_bottom = getattr(app, "dashboard_drive_bottom", None)
    try:
        if drive_page is not None:
            drive_page.grid_rowconfigure(1, weight=1, minsize=findings_min_height)
        if drive_bottom is not None:
            drive_bottom.grid_rowconfigure(0, weight=1, minsize=findings_min_height)
    except tk.TclError:
        pass
    finding_list = getattr(app, "dashboard_findings_list_frame", None)
    for idx, frame in enumerate(getattr(app, "dashboard_finding_frames", ())):
        try:
            frame.configure(height=finding_height)
            frame.grid_configure(sticky="ew", pady=1 if minimum_floor else 2)
            frame.pack_propagate(False)
            if finding_list is not None:
                finding_list.grid_rowconfigure(
                    idx * 2, weight=1, uniform="finding_rows", minsize=finding_height + 2
                )
        except tk.TclError:
            pass


def apply_workspace_responsive_widths(app) -> None:
    """Rewrap text-heavy pages after the final window geometry is known."""
    apply_home_responsive_widths(app)
    for key, label in (
        ("history", getattr(app, "dashboard_history_text_label", None)),
        ("health", getattr(app, "dashboard_health_text_label", None)),
    ):
        if label is None:
            continue
        try:
            width = max(300, int(label.master.winfo_width()) - 24)
            attr = f"_dashboard_{key}_wrap_width"
            if width > 300 and abs(width - int(getattr(app, attr, 0) or 0)) >= 16:
                label.configure(wraplength=width)
                setattr(app, attr, width)
                count_attr = f"_dashboard_{key}_wrap_apply_count"
                setattr(app, count_attr, int(getattr(app, count_attr, 0) or 0) + 1)
        except (tk.TclError, AttributeError, ValueError):
            pass
