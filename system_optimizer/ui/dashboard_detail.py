from __future__ import annotations

import os
import ntpath
import shutil
import tkinter as tk
from tkinter import ttk

from system_optimizer.config import COLORS
from system_optimizer.core.disk_health import get_volume_file_system
from system_optimizer.ui.dashboard_icons import get_icon
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import make_surface
from system_optimizer.ui.drive_file_treemap import DriveFileTreemap, category_color, short_category_label
from system_optimizer.utils.filesystem import format_size

_CAPACITY_CARD_BG = "#F7FBFF"
_CAPACITY_CARD_BORDER = "#D9E8F6"
DETAIL_CHART_HEIGHT = 196
DRIVE_DETAIL_INFO_FIELDS = (
    ("드라이브 문자", "drive"),
    ("용도", "role"),
    ("드라이브 유형", "drive_type"),
    ("접근 상태", "availability"),
    ("파일 시스템", "file_system"),
    ("볼륨 이름", "volume_name"),
    ("전체 용량", "total"),
    ("사용 중", "used"),
    ("여유 공간", "free"),
)


def _render_file_type_legend(app, summary) -> None:
    legend = getattr(app, "dashboard_file_type_legend", None)
    if legend is None:
        return
    source = getattr(summary, "bytes_by_type", ()) or () if summary is not None else ()
    values = dict(source) if not isinstance(source, dict) else source
    values = {str(name): max(0, int(size)) for name, size in values.items() if str(name).strip() and int(size) > 0}
    render_key = tuple(sorted(values.items(), key=lambda item: (-item[1], item[0].casefold())))
    if render_key == getattr(app, "_dashboard_file_type_legend_key", None):
        return
    app._dashboard_file_type_legend_key = render_key
    for child in legend.winfo_children():
        child.destroy()
    app.dashboard_file_type_legend_swatches = {}
    app.dashboard_file_type_legend_values = {}
    app.dashboard_file_type_legend_empty_label = None
    if not values:
        # Use equal weighted spacer rows around the natural-height message.
        # This keeps the explanation vertically centered in the whole legend
        # column even when the legend frame disables geometry propagation.
        legend.grid_rowconfigure(0, weight=1)
        legend.grid_rowconfigure(1, weight=0)
        legend.grid_rowconfigure(2, weight=1)
        for column in range(3):
            legend.grid_columnconfigure(column, weight=1)
        app.dashboard_file_type_legend_empty_label = tk.Label(
            legend,
            text="색상 범례\n분석 후 유형별 용량과 색상을 표시합니다.",
            bg=_CAPACITY_CARD_BG,
            fg=COLORS["muted"],
            font=("Malgun Gothic", 8),
            justify="center",
            anchor="center",
            wraplength=130,
        )
        app.dashboard_file_type_legend_empty_label.grid(
            row=1, column=0, columnspan=3, sticky="ew", padx=2, pady=3
        )
        return
    for row in range(max(3, len(values) + 1)):
        legend.grid_rowconfigure(row, weight=0)
    tk.Label(
        legend,
        text="색상 범례 · 유형별 용량",
        bg=_CAPACITY_CARD_BG,
        fg=COLORS["header"],
        font=("Malgun Gothic", -9, "bold"),
        bd=0, padx=0, pady=0, highlightthickness=0,
        anchor="w",
    ).grid(row=0, column=0, columnspan=3, sticky="ew", padx=2, pady=(0, 2))
    total_type_bytes = sum(values.values())
    for index, (name, size) in enumerate(render_key):
        row = index + 1
        marker = tk.Frame(legend, bg=category_color(name, values), width=10, height=10, bd=0)
        marker.grid(row=row, column=0, sticky="w", padx=(2, 4), pady=0)
        marker.grid_propagate(False)
        name_label = tk.Label(legend, text=short_category_label(name), bg=_CAPACITY_CARD_BG, fg=COLORS["text"], font=("Malgun Gothic", -10), bd=0, padx=0, pady=0, highlightthickness=0, anchor="w")
        name_label.grid(row=row, column=1, sticky="ew", pady=0)
        share = (size / total_type_bytes * 100.0) if total_type_bytes else 0.0
        size_label = tk.Label(legend, text=f"{format_size(size)} · {share:.0f}%", bg=_CAPACITY_CARD_BG, fg=COLORS["header"], font=("Malgun Gothic", -10, "bold"), bd=0, padx=0, pady=0, highlightthickness=0, anchor="e")
        size_label.grid(row=row, column=2, sticky="e", padx=(2, 3), pady=0)
        app.dashboard_file_type_legend_swatches[name] = marker
        app.dashboard_file_type_legend_values[name] = size_label
    legend.grid_columnconfigure(0, weight=0)
    legend.grid_columnconfigure(1, weight=1)
    legend.grid_columnconfigure(2, weight=0)


def _safe_usage(drive: str) -> tuple[int, int, int]:
    try:
        root = f"{drive}\\" if os.name == "nt" else "/"
        u = shutil.disk_usage(root)
        return int(u.total), int(u.used), int(u.free)
    except Exception:
        return 0, 0, 0


def _volume_name(drive: str) -> str:
    if os.name != "nt":
        return "확인 불가"
    try:
        import ctypes
        from ctypes import wintypes

        volume = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD()
        max_comp = wintypes.DWORD()
        flags = wintypes.DWORD()
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            f"{drive}\\",
            volume,
            len(volume),
            ctypes.byref(serial),
            ctypes.byref(max_comp),
            ctypes.byref(flags),
            fs,
            len(fs),
        )
        return volume.value or "로컬 디스크" if ok else "확인 불가"
    except Exception:
        return "확인 불가"


def _drive_type(drive: str) -> str:
    if os.name != "nt":
        return "확인 불가"
    try:
        import ctypes

        value = int(ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\"))
        return {
            0: "알 수 없음",
            1: "루트 없음",
            2: "이동식 드라이브",
            3: "고정 디스크",
            4: "네트워크 드라이브",
            5: "광학 드라이브",
            6: "RAM 디스크",
        }.get(value, "확인 불가")
    except Exception:
        return "확인 불가"


def _drive_availability(drive: str) -> str:
    """Report whether the selected Windows volume root is currently reachable."""
    if os.name != "nt":
        return "확인 불가"
    try:
        return "사용 가능" if os.path.isdir(f"{drive}\\") else "연결 확인 필요"
    except Exception:
        return "확인 불가"


def _drive_role(drive: str) -> str:
    """Distinguish the Windows installation volume from other local volumes."""
    system_drive = os.environ.get("SystemDrive", "").strip()
    if not system_drive:
        system_drive = ntpath.splitdrive(os.environ.get("SystemRoot", ""))[0]
    if not system_drive:
        return "확인 불가"
    normalized_system = system_drive[:2].upper().rstrip("\\")
    normalized_target = str(drive or "")[:2].upper().rstrip("\\")
    return "Windows 시스템" if normalized_target == normalized_system else "데이터 저장"


def _bind_wrap_to_widget_width(widget: tk.Label, *, inset: int = 12, minimum: int = 72) -> None:
    """Keep a label's wrapping width tied to its realized local cell."""
    def update_wrap(_event=None) -> None:
        try:
            width = max(minimum, int(widget.winfo_width()) - inset)
            if abs(width - int(getattr(widget, "_sunrise_wrap_width", 0) or 0)) >= 5:
                widget.configure(wraplength=width)
                widget._sunrise_wrap_width = width  # type: ignore[attr-defined]
        except (tk.TclError, TypeError, ValueError):
            return

    widget.bind("<Configure>", update_wrap, add="+")


def build_dashboard_detail(app, parent: tk.Widget) -> tk.Frame:
    outer, body = make_surface(parent)
    outer.grid(row=0, column=1, sticky="nsew")
    outer.configure(width=STYLE.detail_width)
    outer.grid_propagate(False)
    outer.pack_propagate(False)
    body.configure(bg="white")
    app.dashboard_detail_shell = outer

    head = tk.Frame(body, bg="white")
    head.pack(fill="x", padx=10, pady=(9, 5))
    tk.Frame(head, bg="#0D70D5", width=4, height=22).pack(side="left", fill="y", padx=(0, 7))
    detail_title = tk.Label(head, text="드라이브 상세 정보", bg="white", fg="#0870CE", font=("Malgun Gothic", 12, "bold"), anchor="w")
    detail_title.pack(side="left")
    app.dashboard_detail_title_label = detail_title

    drives = tuple(app.disk_health_drive_vars.keys())
    if not hasattr(app, "dashboard_focus_drive_var"):
        app.dashboard_focus_drive_var = tk.StringVar(value=(drives[0] if drives else "C:"))
    combo_row = tk.Frame(body, bg="white")
    combo_row.pack(fill="x", padx=10, pady=(2, 5))
    combo = ttk.Combobox(combo_row, textvariable=app.dashboard_focus_drive_var, values=drives, state="readonly")
    combo.pack(side="left", fill="x", expand=True)
    analyze_button = tk.Button(
        combo_row,
        text="분석",
        command=app.start_selected_drive_analysis,
        bg="#0D70D5",
        fg="white",
        activebackground="#0A5DB4",
        activeforeground="white",
        relief="flat",
        bd=0,
        font=("Malgun Gothic", 10, "bold"),
        padx=12,
        pady=4,
        cursor="hand2",
        anchor="center",
        justify="center",
    )
    analyze_button.pack(side="left", padx=(6, 0))
    app.dashboard_focus_analyze_button = analyze_button
    app.dashboard_detail_drive_combo = combo

    chart = tk.Frame(body, bg="white", height=DETAIL_CHART_HEIGHT)
    app.dashboard_detail_chart = chart
    chart.pack(fill="x", expand=False, padx=10, pady=(1, 4))
    chart.pack_propagate(False)

    capacity_card = tk.Frame(chart, bg=_CAPACITY_CARD_BG, highlightthickness=1, highlightbackground=_CAPACITY_CARD_BORDER, bd=0)
    capacity_card.pack(fill="both", expand=True)
    app.dashboard_capacity_card = capacity_card

    top_row = tk.Frame(capacity_card, bg=_CAPACITY_CARD_BG)
    top_row.pack(fill="x", padx=10, pady=(5, 2))
    tk.Label(top_row, text="파일 유형별 사용량", bg=_CAPACITY_CARD_BG, fg=COLORS["header"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="w").pack(side="left")
    app.dashboard_file_type_total_var = tk.StringVar(value="분석 전")
    total_label = tk.Label(top_row, textvariable=app.dashboard_file_type_total_var, bg=_CAPACITY_CARD_BG, fg=COLORS["text"], font=("Malgun Gothic", 9, "bold"), anchor="e")
    total_label.pack(side="right")
    app.dashboard_file_type_total_label = total_label

    visual_wrap = tk.Frame(capacity_card, bg=_CAPACITY_CARD_BG)
    visual_wrap.pack(fill="both", expand=True, padx=7, pady=(1, 0))
    legend = tk.Frame(visual_wrap, bg=_CAPACITY_CARD_BG, width=150)
    legend.pack(side="right", fill="y", padx=(5, 0))
    legend.pack_propagate(False)
    app.dashboard_file_type_legend = legend
    app._dashboard_file_type_legend_key = None
    app.dashboard_file_type_detail_var = tk.StringVar(value="파일 유형 분석 전")
    file_type_canvas = DriveFileTreemap(
        visual_wrap,
        empty_text="선택 드라이브에서 분석을 실행하면\n유형별 크기를 면적으로 표시합니다.",
    )
    file_type_canvas.pack(side="left", fill="both", expand=True)
    file_type_canvas.bind_detail(app.dashboard_file_type_detail_var)
    app.dashboard_file_type_canvas = file_type_canvas
    tk.Label(
        capacity_card,
        textvariable=app.dashboard_file_type_detail_var,
        bg=_CAPACITY_CARD_BG,
        fg=COLORS["muted"],
        font=("Malgun Gothic", 8),
        anchor="w",
    ).pack(fill="x", padx=9, pady=(0, 3))

    status = tk.Frame(body, bg="#ECF9F2", bd=0, highlightthickness=0)
    status.pack(fill="x", padx=10, pady=(2, 4))
    app.dashboard_drive_status_var = tk.StringVar(value="드라이브 상태: 분석 대기")
    app.dashboard_drive_status_detail_var = tk.StringVar(value="분석 후 건강 상태를 표시합니다.")
    status_icon = get_icon(app, "summary_check", 22)
    tk.Label(status, image=status_icon if status_icon is not None else "", bg="#ECF9F2", bd=0).pack(side="left", padx=(7, 5), pady=3)
    status_text = tk.Frame(status, bg="#ECF9F2")
    status_text.pack(side="left", fill="x", expand=True, pady=3)
    tk.Label(status_text, textvariable=app.dashboard_drive_status_var, bg="#ECF9F2", fg=COLORS["success"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="w").pack(fill="x")
    status_detail_label = tk.Label(status_text, textvariable=app.dashboard_drive_status_detail_var, bg="#ECF9F2", fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=270)
    status_detail_label.pack(fill="x", pady=(0, 0))
    _bind_wrap_to_widget_width(status_detail_label, inset=2, minimum=150)
    app.dashboard_drive_status_detail_label = status_detail_label

    more_button = tk.Button(body, text="자세히 보기 ›", command=app.show_drive_recommendations, bg="#F8FBFE", fg="#0870CE", activebackground="#EEF6FD", activeforeground="#0870CE", relief="flat", bd=0, font=("Malgun Gothic", STYLE.action_font_size, "bold"), pady=2, cursor="hand2")
    more_button.pack(fill="x", padx=10, pady=(0, 4))
    app.dashboard_detail_more_button = more_button

    # R07: all execution controls live under Home > 빠른 실행. Drive Detail is
    # now purely informational, so the freed height belongs to the capacity
    # visual and the current-drive facts below.
    app.dashboard_detail_quick_tools = None
    extra = tk.Frame(body, bg="#F8FAFC", bd=0, highlightthickness=1, highlightbackground="#D9E8F6")
    extra.pack(fill="both", expand=True, padx=10, pady=(0, 4))
    app.dashboard_drive_extra_info = extra
    tk.Label(extra, text="현재 드라이브 기본 정보", bg="#F8FAFC", fg=COLORS["header"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="w").pack(fill="x", padx=8, pady=(5, 3))
    extra_grid = tk.Frame(extra, bg="#F8FAFC")
    extra_grid.pack(fill="both", expand=True, padx=6, pady=(0, 5))
    app.dashboard_drive_extra_grid = extra_grid
    app.dashboard_drive_info_frame = extra
    app.dashboard_drive_info_vars = {}
    app.dashboard_drive_info_labels = []
    app.dashboard_drive_extra_vars = app.dashboard_drive_info_vars
    for column in range(3):
        extra_grid.grid_columnconfigure(column, weight=1, uniform="drive_extra")
    for row in range(3):
        extra_grid.grid_rowconfigure(row, weight=1, minsize=48, uniform="drive_extra_rows")
    app.dashboard_drive_extra_cells = []
    for index, (label, key) in enumerate(DRIVE_DETAIL_INFO_FIELDS):
        cell = tk.Frame(extra_grid, bg="white", bd=0, highlightthickness=1, highlightbackground="#E2EAF2")
        column = index % 3
        row = index // 3
        cell.grid(row=row, column=column, sticky="nsew", padx=((0, 3) if column == 0 else (3, 0) if column == 2 else (2, 2)), pady=2)
        cell.grid_columnconfigure(0, weight=1)
        cell.grid_rowconfigure(0, weight=1)
        cell.grid_rowconfigure(1, weight=1)
        label_widget = tk.Label(cell, text=label, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", 9), anchor="s", wraplength=96, justify="center")
        label_widget.grid(row=0, column=0, sticky="sew", padx=4, pady=(2, 0))
        _bind_wrap_to_widget_width(label_widget, inset=8, minimum=60)
        var = tk.StringVar(value="-")
        value = tk.Label(cell, textvariable=var, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="n", justify="center", wraplength=96)
        value.grid(row=1, column=0, sticky="new", padx=4, pady=(0, 2))
        _bind_wrap_to_widget_width(value, inset=8, minimum=60)
        app.dashboard_drive_info_vars[key] = var
        app.dashboard_drive_info_labels.extend((label_widget, value))
        app.dashboard_drive_extra_cells.append((cell, value))
    return outer


def refresh_dashboard_detail(app, *, drive_usage: tuple[int, int, int] | None = None) -> None:
    drive = str(app.dashboard_focus_drive_var.get() or "C:").upper().rstrip("\\")
    total, used, free = drive_usage if drive_usage is not None else _safe_usage(drive)
    app._dashboard_capacity_total_bytes = total
    app._dashboard_capacity_used_bytes = used
    app._dashboard_capacity_free_bytes = free
    # R32 removed the former donut legend variables when the capacity chart
    # became a file-type treemap. Refresh only state still owned by this view.
    file_system = get_volume_file_system(drive) or "확인 불가"
    volume_name = _volume_name(drive)
    availability = _drive_availability(drive)
    info_values = {
        "drive": drive,
        "role": _drive_role(drive),
        "drive_type": _drive_type(drive),
        "availability": availability,
        "file_system": file_system,
        "volume_name": volume_name,
        "total": format_size(total) if total else "확인 불가",
        "used": format_size(used) if total else "확인 불가",
        "free": format_size(free) if total else "확인 불가",
    }
    for key, value in info_values.items():
        variable = getattr(app, "dashboard_drive_info_vars", {}).get(key)
        if variable is not None:
            variable.set(value)

    analyses = getattr(app, "last_directory_analysis", {}) or {}
    directory_result = analyses.get(drive) if isinstance(analyses, dict) else None
    file_type_canvas = getattr(app, "dashboard_file_type_canvas", None)
    if file_type_canvas is not None:
        file_type_canvas.set_result(directory_result)
    _render_file_type_legend(app, directory_result)
    if directory_result is None:
        app.dashboard_file_type_total_var.set(f"전체 용량 {format_size(total)}" if total else "분석 전")
    else:
        type_values = getattr(directory_result, "bytes_by_type", ()) or ()
        if not isinstance(type_values, dict):
            type_values = dict(type_values)
        type_total = sum(max(0, int(size)) for size in type_values.values())
        app.dashboard_file_type_total_var.set(f"유형 합계 {format_size(type_total)}")

    summary = None
    panel = getattr(app, "drive_analysis_panel", None)
    if panel is not None:
        try:
            summary = panel.summary_for_drive(drive)
        except Exception:
            summary = None
    if summary is not None and getattr(summary, "analyzed", False):
        health = str(getattr(summary, "health_title", "진단 완료") or "진단 완료")
        app.dashboard_drive_status_var.set(f"드라이브 상태: {health}")
        app.dashboard_drive_status_detail_var.set("건강 진단 완료")
    else:
        if availability == "사용 가능":
            app.dashboard_drive_status_var.set("드라이브 상태: 분석 대기")
            app.dashboard_drive_status_detail_var.set("기본 정보는 조회 가능합니다. 파일 유형과 건강 상태는 분석 후 표시됩니다.")
        else:
            app.dashboard_drive_status_var.set("드라이브 상태: 확인 필요")
            app.dashboard_drive_status_detail_var.set("선택한 드라이브에 접근할 수 있는지 확인하세요.")


def set_detail_mode(app, mode: str) -> None:
    shell = getattr(app, "dashboard_detail_shell", None)
    if shell is None:
        return
    laptop = mode == "laptop"
    minimum_floor = laptop
    short = laptop
    shell.configure(width=STYLE.detail_width_laptop if laptop else STYLE.detail_width_compact if mode == "compact" else STYLE.detail_width)
    total_label = getattr(app, "dashboard_file_type_total_label", None)
    if total_label is not None:
        total_label.configure(font=("Malgun Gothic", STYLE.body_font_size_laptop if minimum_floor else STYLE.body_font_size, "bold"))
    title = getattr(app, "dashboard_detail_title_label", None)
    if title is not None:
        title.configure(font=("Malgun Gothic", 9 if minimum_floor else 10 if laptop else 11 if short else 12, "bold"))
    for label in getattr(app, "dashboard_drive_info_labels", ()):
        try:
            label.configure(font=("Malgun Gothic", STYLE.body_font_size_laptop if minimum_floor else STYLE.body_font_size), pady=1 if short else 1)
        except Exception:
            pass
    more = getattr(app, "dashboard_detail_more_button", None)
    if more is not None:
        more.configure(font=("Malgun Gothic", STYLE.action_font_size_laptop if minimum_floor else STYLE.action_font_size, "bold"), pady=2 if short else 5)
    for cell, value in getattr(app, "dashboard_drive_extra_cells", ()):
        try:
            value.configure(font=("Malgun Gothic", STYLE.body_font_size_laptop if minimum_floor else STYLE.body_font_size, "bold"))
            for child in cell.winfo_children():
                if isinstance(child, tk.Label) and child is not value:
                    child.configure(font=("Malgun Gothic", 9), pady=0 if minimum_floor else 2)
            cell.configure(pady=0)
        except Exception:
            pass
    # Layout changes do not re-query disks or rebuild diagnostics. The
    # treemap coalesces its own redraws and skips identical data/size pairs.
    treemap = getattr(app, "dashboard_file_type_canvas", None)
    if treemap is not None:
        treemap.request_redraw()
