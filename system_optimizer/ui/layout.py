from __future__ import annotations

import tkinter as tk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_bridge import bind_dashboard_refresh, build_compatibility_owner, install_dashboard_commands
from system_optimizer.ui.dashboard_detail import build_dashboard_detail
from system_optimizer.ui.dashboard_header import build_dashboard_header
from system_optimizer.ui.dashboard_workspace import build_dashboard_workspace, refresh_dashboard, show_dashboard_tab
from system_optimizer.ui.layout_status import build_status_bar
from system_optimizer.ui.navigation_rail import build_navigation_rail, toggle_navigation_rail
from system_optimizer.ui.option_state import bind_option_summary
from system_optimizer.ui.profile_controller import bind_profile_controls
from system_optimizer.ui.responsive_layout import bind_responsive_layout


def build_main_layout(app) -> None:
    install_dashboard_commands(app)

    root = tk.Frame(app, bg=COLORS["bg"], bd=0, highlightthickness=0)
    root.pack(fill="both", expand=True)
    root.grid_rowconfigure(0, weight=1)
    root.grid_columnconfigure(1, weight=1)
    app.main_root = root
    build_navigation_rail(app, root)
    app.toggle_navigation_rail = lambda: toggle_navigation_rail(app)

    body = tk.Frame(root, bg=COLORS["bg"], bd=0, highlightthickness=0)
    body.grid(row=0, column=1, sticky="nsew")
    body.grid_rowconfigure(1, weight=1)
    body.grid_columnconfigure(0, weight=1)
    app.dashboard_body = body
    build_dashboard_header(app, body)

    content = tk.Frame(body, bg=COLORS["bg"], bd=0, highlightthickness=0)
    content.grid(row=1, column=0, sticky="nsew", padx=(12, 10), pady=(6, 6))
    content.grid_rowconfigure(0, weight=1)
    content.grid_columnconfigure(0, weight=1)
    app.dashboard_content = content
    build_dashboard_workspace(app, content)
    build_dashboard_detail(app, content)

    status_host = tk.Frame(body, bg=COLORS["bg"], bd=0, highlightthickness=0)
    status_host.grid(row=2, column=0, sticky="ew")
    build_status_bar(app, status_host)

    build_compatibility_owner(app, root)
    bind_option_summary(app)
    bind_profile_controls(app)
    bind_dashboard_refresh(app)
    # The first explicit dashboard refresh below populates Home and Drive
    # Detail together. Do not read the same recent-history files before it.
    show_dashboard_tab(app, "home", refresh=False)
    refresh_dashboard(app)
    bind_responsive_layout(app)
