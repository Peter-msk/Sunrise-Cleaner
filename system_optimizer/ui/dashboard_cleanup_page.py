from __future__ import annotations

import tkinter as tk

from system_optimizer.config import COLORS
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import CARD_BORDER, make_surface


def cleanup_option_groups(app) -> tuple[tuple[str, str, tuple[tuple[str, tk.BooleanVar], ...]], ...]:
    """Return the canonical category-to-workflow-option mapping."""
    return (
        ("기본 정리", "재생성 가능한 임시·캐시·잔여 항목", (
            ("자동 정리 후보", app.opt_auto),
            ("사용자 캐시 · 임시 항목", app.opt_selectable),
        )),
        ("공간 · 파일 분석", "용량 확보와 대용량·프로그램 캐시 분석", (
            ("공간 회수 분석", app.opt_space_recovery),
            ("대용량 파일 분석", app.opt_file_analysis),
            ("프로그램 캐시 분석", app.opt_programs),
        )),
        ("저장장치 점검", "드라이브 상태·조각화·저장장치 진단", (
            ("저장장치 분석", app.opt_disk),
            ("드라이브 건강 진단", app.opt_disk_health),
            ("조각화 분석", app.opt_disk_fragmentation),
        )),
        ("시스템 · 보안 진단", "성능·보안 노출·Windows 시스템 상태", (
            ("성능 샘플 검사", app.opt_performance_test),
            ("보안 노출 점검", app.opt_security_scan),
            ("시스템 진단", app.opt_system_diagnostics),
        )),
    )


def build_cleanup_page(app, stack: tk.Widget) -> tk.Frame:
    """Build the grouped cleanup selector with plus/check state markers."""
    page = tk.Frame(stack, bg="white")
    page.grid(row=0, column=0, sticky="nsew")
    page.grid_columnconfigure(0, weight=1)
    page.grid_rowconfigure(1, weight=1)
    app.dashboard_pages["cleanup"] = page

    heading = tk.Frame(page, bg="white")
    heading.grid(row=0, column=0, sticky="ew", padx=16, pady=(9, 6))
    tk.Label(
        heading,
        text="정리 권장 항목",
        bg="white",
        fg=COLORS["header"],
        font=("Malgun Gothic", 12, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        heading,
        text="실행할 정리·분석 항목을 선택합니다. 파일 삭제는 후보를 확인하고 승인한 뒤에만 진행됩니다.",
        bg="white",
        fg=COLORS["muted"],
        font=("Malgun Gothic", STYLE.body_font_size),
        anchor="w",
        justify="left",
        wraplength=900,
    ).pack(fill="x", pady=(2, 0))

    grid = tk.Frame(page, bg="white")
    grid.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
    for col in range(2):
        grid.grid_columnconfigure(col, weight=1, uniform="cleanup_group_cols")
    for row in range(2):
        # Let both card rows share the actual tab viewport height. A hard
        # 205px floor pushed the bottom row beyond the dashboard at fixed size.
        grid.grid_rowconfigure(row, weight=1, uniform="cleanup_group_rows")

    app.dashboard_cleanup_groups = {}
    app.dashboard_cleanup_option_buttons = []
    app.dashboard_cleanup_group_status = {}

    def bind_toggle(button: tk.Button, label: str, variable: tk.BooleanVar) -> None:
        def refresh(*_args) -> None:
            selected = bool(variable.get())
            button.configure(
                text=("✓  " if selected else "＋  ") + label,
                bg="#E8F4FF" if selected else "#F7FAFD",
                fg="#086FC7" if selected else COLORS["text"],
                activebackground="#D9ECFC" if selected else "#EEF4F9",
                activeforeground="#075CA4" if selected else COLORS["header"],
                highlightbackground="#65AEEB" if selected else "#D5E1EC",
            )

        def toggle() -> None:
            variable.set(not bool(variable.get()))

        button.configure(command=toggle)
        variable.trace_add("write", refresh)
        refresh()

    for index, (title, description, options) in enumerate(cleanup_option_groups(app)):
        outer, body = make_surface(grid, bg="#FBFDFF")
        outer.grid(
            row=index // 2,
            column=index % 2,
            sticky="nsew",
            padx=((0, 5) if index % 2 == 0 else (5, 0)),
            pady=((0, 2) if index < 2 else (2, 0)),
        )
        body.configure(bg="#FBFDFF")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        head = tk.Frame(body, bg="#F3F8FD", bd=0, highlightthickness=0)
        head.grid(row=0, column=0, sticky="ew")
        title_label = tk.Label(
            head,
            text=title,
            bg="#F3F8FD",
            fg=COLORS["header"],
            font=("Malgun Gothic", STYLE.section_title_font_size, "bold"),
            anchor="w",
        )
        title_label.pack(fill="x", padx=8, pady=(3, 0))
        description_label = tk.Label(
            head,
            text=description,
            bg="#F3F8FD",
            fg=COLORS["muted"],
            font=("Malgun Gothic", STYLE.body_font_size),
            anchor="w",
            justify="left",
            wraplength=460,
        )
        description_label.pack(fill="x", padx=8, pady=(0, 2))

        # Fill the available middle region while keeping option rows at its top.
        # Any spare height remains below the list instead of centering the rows.
        items = tk.Frame(body, bg="#FBFDFF")
        items.grid(row=1, column=0, sticky="nsew", padx=7, pady=(1, 1))
        items.grid_columnconfigure(0, weight=1)
        items.grid_anchor("nw")
        buttons = []
        for option_index, (option_label, var) in enumerate(options):
            # Keep rows at each selector button's font-driven natural height.
            # Fixed row floors made three-item groups spill outside their card.
            items.grid_rowconfigure(option_index, weight=0)
            button = tk.Button(
                items,
                text=option_label,
                bg="#F7FAFD",
                fg=COLORS["text"],
                activebackground="#EEF4F9",
                activeforeground=COLORS["header"],
                relief="flat",
                bd=0,
                highlightthickness=1,
                highlightbackground="#D5E1EC",
                anchor="w",
                padx=10,
                pady=1,
                font=("Malgun Gothic", STYLE.action_font_size, "bold"),
                cursor="hand2",
                takefocus=True,
            )
            button.grid(
                row=option_index,
                column=0,
                sticky="ew",
                pady=(0, 4),
            )
            bind_toggle(button, option_label, var)
            buttons.append(button)
            app.dashboard_cleanup_option_buttons.append(button)

        footer = tk.Frame(body, bg="#FBFDFF")
        footer.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 2))
        footer.grid_columnconfigure(0, weight=1)
        status_var = tk.StringVar(value="선택 0/0")
        hint_var = tk.StringVar(value="실행 제외")
        status_label = tk.Label(
            footer,
            textvariable=status_var,
            bg="#FBFDFF",
            fg=COLORS["header"],
            font=("Malgun Gothic", 9, "bold"),
            anchor="w",
        )
        status_label.grid(row=0, column=0, sticky="w")
        hint_label = tk.Label(
            footer,
            textvariable=hint_var,
            bg="#FBFDFF",
            fg=COLORS["muted"],
            font=("Malgun Gothic", 9),
            anchor="e",
        )
        hint_label.grid(row=0, column=1, sticky="e")

        def refresh_group_state(*_args, options=options, status_var=status_var, hint_var=hint_var, outer=outer):
            selected_count = sum(1 for _label, var in options if bool(var.get()))
            status_var.set(f"선택 {selected_count}/{len(options)}")
            hint_var.set("실행에 포함" if selected_count else "실행 제외")
            try:
                border = getattr(outer, "sunrise_border", None)
                if border is not None:
                    border.configure(bg="#73B6EC" if selected_count else CARD_BORDER)
            except tk.TclError:
                pass

        for _option_label, var in options:
            var.trace_add("write", refresh_group_state)
        refresh_group_state()

        outer.sunrise_cleanup_title = title_label  # type: ignore[attr-defined]
        outer.sunrise_cleanup_description = description_label  # type: ignore[attr-defined]
        outer.sunrise_cleanup_items = items  # type: ignore[attr-defined]
        outer.sunrise_cleanup_checks = tuple(buttons)  # compatibility alias
        outer.sunrise_cleanup_status = status_label  # type: ignore[attr-defined]
        outer.sunrise_cleanup_hint = hint_label  # type: ignore[attr-defined]
        app.dashboard_cleanup_groups[title] = outer
        app.dashboard_cleanup_group_status[title] = status_var
    return page
