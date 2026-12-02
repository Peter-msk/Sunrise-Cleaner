from __future__ import annotations

import os
import shutil
import tkinter as tk
from pathlib import Path

from system_optimizer.config import APP_VERSION_DISPLAY, COLORS
from system_optimizer.core.cleanup_history import latest_cleanup_summary
from system_optimizer.core.activity_history import latest_activity_component
from system_optimizer.core.diagnostic_results_export import collect_diagnostic_rows
from system_optimizer.ui.dashboard_icons import icon_button_kwargs
from system_optimizer.ui.dashboard_style import STYLE
from system_optimizer.ui.dashboard_surfaces import make_surface
from system_optimizer.utils.filesystem import format_size
from system_optimizer.utils.resources import resource_path


def _read_excerpt(filename: str, *, max_lines: int = 5, max_chars: int = 360) -> str:
    try:
        path = Path(resource_path(filename))
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        excerpt = "\n".join(lines[:max_lines]).strip()
        if len(excerpt) > max_chars:
            excerpt = excerpt[: max_chars - 1].rstrip() + "…"
        return excerpt or "표시할 내용이 없습니다."
    except Exception:
        return "표시할 내용이 없습니다."


def _excerpt_text(text: str, *, max_lines: int = 5, max_chars: int = 420) -> str:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    excerpt = "\n".join(lines[:max_lines]).strip()
    if len(excerpt) > max_chars:
        excerpt = excerpt[: max_chars - 1].rstrip() + "…"
    return excerpt or "표시할 내용이 없습니다."


def _read_document(filename: str) -> str:
    """Read a packaged UTF-8 text document without visual truncation.

    Home only binds this to bounded product-owned notice/release-note files.
    Wrapping and the widget geometry own presentation; the content helper must
    not silently shorten a sentence merely because a previous layout was narrow.
    """
    try:
        path = Path(resource_path(filename))
        return path.read_text(encoding="utf-8-sig", errors="replace").strip() or "표시할 내용이 없습니다."
    except Exception:
        return "표시할 내용이 없습니다."


def _notice_body(text: str) -> str:
    lines = [line.rstrip() for line in str(text or "").splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and lines[0].strip() == "Sunrise Cleaner 공지사항":
        lines.pop(0)
    while lines and not lines[0].strip():
        lines.pop(0)
    return "\n".join(lines).strip() or "표시할 공지사항이 없습니다."




def _notice_home_summary(text: str, *, max_items: int = 3) -> str:
    """Return a compact, line-safe Home summary of the canonical notice."""
    body = _notice_body(text)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if not lines:
        return "표시할 공지사항이 없습니다."
    picked: list[str] = []
    for line in lines:
        if len(picked) >= max_items:
            break
        picked.append(line)
    if len(lines) > len(picked):
        picked.append("전체 내용은 ‘공지사항 전체 보기’에서 확인하세요.")
    return "\n".join(picked)

def update_home_notice(app, text: str, *, source: str = "원격 notice.txt") -> None:
    """Update Home from the canonical notice feed without losing the full text."""
    app.home_notice_full_text = str(text or "")
    if hasattr(app, "home_notice_var"):
        app.home_notice_var.set(_notice_home_summary(text, max_items=3))
    if hasattr(app, "home_notice_source_var"):
        app.home_notice_source_var.set(source)


def _safe_usage(drive: str) -> tuple[int, int, int]:
    try:
        root = f"{drive}\\" if os.name == "nt" else "/"
        usage = shutil.disk_usage(root)
        return int(usage.total), int(usage.used), int(usage.free)
    except Exception:
        return 0, 0, 0


def _info_card(parent: tk.Widget, title: str) -> tuple[tk.Frame, tk.Frame]:
    outer, body = make_surface(parent)
    tk.Label(body, text=title, bg="white", fg=COLORS["header"], font=("Malgun Gothic", STYLE.section_title_font_size, "bold"), anchor="w").pack(fill="x", padx=11, pady=(9, 5))
    return outer, body


def build_home_page(app, parent: tk.Widget) -> tk.Frame:
    page = tk.Frame(parent, bg=COLORS["bg"], bd=0, highlightthickness=0)
    page.grid(row=0, column=0, rowspan=2, sticky="nsew")
    page.grid_remove()
    page.grid_columnconfigure(0, weight=1)
    page.grid_rowconfigure(2, weight=1)
    app.dashboard_pages["home"] = page
    app.dashboard_home_page = page

    heading = tk.Frame(page, bg=COLORS["bg"])
    heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    tk.Label(heading, text="홈", bg=COLORS["bg"], fg=COLORS["header"], font=("Malgun Gothic", 16, "bold"), anchor="w").pack(anchor="w")
    tk.Label(heading, text="현재 상태와 최근 작업을 확인하고 필요한 기능으로 바로 이동합니다.", bg=COLORS["bg"], fg=COLORS["muted"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w").pack(anchor="w", pady=(2, 0))

    top = tk.Frame(page, bg=COLORS["bg"])
    top.grid(row=1, column=0, sticky="ew", pady=(0, 8))
    top.grid_columnconfigure(0, weight=1, uniform="home_top")
    top.grid_columnconfigure(1, weight=1, uniform="home_top")

    recent_outer, recent = _info_card(top, "최근 삭제 · 정리 이력")
    recent_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
    app.home_recent_title_var = tk.StringVar(value="기록 없음")
    app.home_recent_detail_var = tk.StringVar(value="최근 실행 기록이 없습니다.")
    tk.Label(recent, textvariable=app.home_recent_title_var, bg="white", fg="#1478D4", font=("Malgun Gothic", 13, "bold"), anchor="w").pack(fill="x", padx=11)
    tk.Label(recent, textvariable=app.home_recent_detail_var, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w", justify="left", wraplength=360).pack(fill="x", padx=11, pady=(3, 10))

    drive_outer, drive = _info_card(top, "현재 드라이브 상태")
    drive_outer.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
    app.home_drive_title_var = tk.StringVar(value="드라이브 확인 중")
    app.home_drive_detail_var = tk.StringVar(value="용량 정보를 확인하고 있습니다.")
    tk.Label(drive, textvariable=app.home_drive_title_var, bg="white", fg="#1478D4", font=("Malgun Gothic", 13, "bold"), anchor="w").pack(fill="x", padx=11)
    tk.Label(drive, textvariable=app.home_drive_detail_var, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w", justify="left", wraplength=360).pack(fill="x", padx=11, pady=(3, 10))

    lower = tk.Frame(page, bg=COLORS["bg"])
    lower.grid(row=2, column=0, sticky="nsew")
    app.home_lower_layout = lower
    lower.grid_columnconfigure(0, weight=4, uniform="home_lower")
    lower.grid_columnconfigure(1, weight=3, uniform="home_lower")
    lower.grid_rowconfigure(0, weight=1)

    left_stack = tk.Frame(lower, bg=COLORS["bg"])
    left_stack.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
    app.home_left_stack = left_stack
    left_stack.grid_columnconfigure(0, weight=1)
    left_stack.grid_rowconfigure(0, weight=1, uniform="home_left_cards")
    left_stack.grid_rowconfigure(1, weight=1, uniform="home_left_cards")

    results_outer, results = _info_card(left_stack, "최근 분석 · 진단 결과")
    results_outer.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
    results_content = tk.Frame(results, bg="white")
    results_content.pack(fill="both", expand=True, padx=0, pady=(0, 5))
    app.home_results_card = results_outer
    app.home_results_content = results_content
    results_content.grid_columnconfigure(0, weight=1)
    results_content.grid_rowconfigure(0, weight=1, uniform="home_result_rows")
    results_content.grid_rowconfigure(2, weight=1, uniform="home_result_rows")
    app.home_file_analysis_var = tk.StringVar(value="파일 분석 결과 없음")
    app.home_diagnostics_var = tk.StringVar(value="진단 결과 없음")
    app.home_result_rows = []

    def _result_row(row_index: int, title: str, variable: tk.StringVar, open_command, prepare_command):
        row = tk.Frame(results_content, bg="white")
        row.grid(row=row_index, column=0, sticky="ew", padx=11, pady=(1, 5))
        row.grid_columnconfigure(0, weight=1)
        header = tk.Frame(row, bg="white")
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        tk.Label(header, text=title, bg="white", fg=COLORS["text"], font=("Malgun Gothic", STYLE.body_font_size, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
        actions = tk.Frame(header, bg="white")
        actions.grid(row=0, column=1, sticky="e", padx=(8, 0))
        open_btn = tk.Button(actions, text="결과 열기", command=open_command, bg="#EEF7FF", fg=COLORS["header"], activebackground="#DDEEFF", activeforeground=COLORS["primary_dark"], relief="flat", bd=0, highlightthickness=1, highlightbackground="#C8DFF3", font=("Malgun Gothic", STYLE.action_font_size, "bold"), padx=7, pady=4, cursor="hand2")
        open_btn.pack(side="left")
        prepare_btn = tk.Button(actions, text="다시 준비", command=prepare_command, bg="#EEF7FF", fg=COLORS["header"], activebackground="#DDEEFF", activeforeground=COLORS["primary_dark"], relief="flat", bd=0, highlightthickness=1, highlightbackground="#C8DFF3", font=("Malgun Gothic", STYLE.action_font_size, "bold"), padx=7, pady=4, cursor="hand2")
        prepare_btn.pack(side="left", padx=(5, 0))
        detail = tk.Label(row, textvariable=variable, bg="white", fg=COLORS["muted"], font=("Malgun Gothic", STYLE.body_font_size), anchor="w", justify="left", wraplength=420)
        detail.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        app.home_result_rows.append((detail, open_btn, prepare_btn))
        return open_btn

    app.home_file_results_button = _result_row(0, "파일 분석", app.home_file_analysis_var, app.show_file_analysis_results, lambda: _prepare_file_analysis(app))
    tk.Frame(results_content, bg="#E8EEF4", height=1).grid(row=1, column=0, sticky="ew", padx=11, pady=(0, 4))
    app.home_diagnostic_results_button = _result_row(2, "보안 · 시스템 진단", app.home_diagnostics_var, app.show_diagnostic_results, lambda: _prepare_diagnostics(app))

    app._home_result_wrap_width = 0
    app._home_result_wrap_apply_count = 0

    # R12: Home is an operational dashboard, not a release-notes viewer.
    # Keep one canonical notice surface fed by packaged/remote notice.txt and
    # remove the duplicated update/release-notes block from the main Home page.
    news_outer, news = _info_card(left_stack, "공지사항")
    news_outer.grid(row=1, column=0, sticky="nsew")
    app.home_news_card = news_outer
    app.home_notice_card_title = news.winfo_children()[0]
    app.home_notice_full_text = _read_document("notice.txt")
    app.home_notice_var = tk.StringVar(value=_notice_home_summary(app.home_notice_full_text))
    app.home_notice_source_var = tk.StringVar(value="패키지 공지 · 자동 확인 후 공식 공지로 갱신")
    app.home_notice_source_label = tk.Label(
        news, textvariable=app.home_notice_source_var, bg="white", fg="#6D7F90",
        font=("Malgun Gothic", 9), anchor="w",
    )
    # Keep the source string for diagnostics, but do not spend Home vertical
    # space on a technical source line. The full notice viewer owns provenance.
    app.home_notice_label = tk.Label(
        news, textvariable=app.home_notice_var, bg="white", fg=COLORS["muted"],
        font=("Malgun Gothic", STYLE.body_font_size), anchor="nw", justify="left", wraplength=430,
    )
    app.home_notice_label.pack(fill="x", padx=11, pady=(0, 5))
    app.home_notice_more_button = tk.Button(news, text="공지사항 전체 보기", command=app.show_notice, bg="#EEF7FF", fg=COLORS["header"], activebackground="#DDEEFF", relief="flat", bd=0, highlightthickness=1, highlightbackground="#C8DFF3", font=("Malgun Gothic", STYLE.action_font_size, "bold"), pady=STYLE.action_button_pady, cursor="hand2")
    app.home_notice_more_button.pack(fill="x", padx=11, pady=(0, 9))

    app._home_notice_wrap_width = 0
    app._home_notice_wrap_apply_count = 0

    quick_outer, quick = _info_card(lower, "빠른 실행")
    quick_outer.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
    app.home_quick_card = quick_outer
    # First child is the card heading created by _info_card; keep an explicit
    # handle so peer-heading typography can be validated without tree guessing.
    app.home_quick_title = quick.winfo_children()[0]
    grid = tk.Frame(quick, bg="white")
    grid.pack(fill="both", expand=True, padx=10, pady=(1, 10))
    app.home_quick_grid = grid
    grid.grid_columnconfigure(0, weight=1)
    grid.grid_columnconfigure(1, weight=1)
    for row in range(3):
        grid.grid_rowconfigure(row, weight=0, minsize=STYLE.small_button_height)
    actions = (
        ("드라이브 분석", "action_search", lambda: app.show_dashboard_tab("drives")),
        ("정리 · 삭제", "tab_cleanup", lambda: app.show_dashboard_tab("cleanup")),
        ("실행 기록", "action_report", lambda: app.show_dashboard_tab("history")),
        ("설정 · 예약", "action_settings", app.show_settings),
        ("업데이트 확인", "action_refresh", app.check_for_updates),
        ("도움말", "action_help", app.show_usage_guide),
    )
    app.home_quick_buttons = []
    for index, (text, icon_name, command) in enumerate(actions):
        button = tk.Button(
            grid,
            text=text,
            command=command,
            bg="#EEF7FF",
            fg=COLORS["header"],
            activebackground="#DDEEFF",
            activeforeground=COLORS["primary_dark"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#C8DFF3",
            font=("Malgun Gothic", STYLE.action_font_size, "bold"),
            anchor="center",
            justify="center",
            pady=STYLE.action_button_pady,
            cursor="hand2",
            **icon_button_kwargs(app, icon_name, 14),
        )
        button.grid(row=index // 2, column=index % 2, sticky="nsew", padx=((0, 3) if index % 2 == 0 else (3, 0)), pady=3)
        app.home_quick_buttons.append(button)

    # R07: the primary cleanup action belongs with Home > 빠른 실행.
    primary_wrap = tk.Frame(grid, bg="white", bd=0, highlightthickness=0)
    primary_wrap.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(5, 2))
    app.dashboard_right_start = tk.Button(
        primary_wrap,
        text="선택 항목 정리 시작",
        command=app.start_workflow,
        bg="#0D70D5",
        fg="white",
        activebackground="#0A5DB4",
        activeforeground="white",
        disabledforeground="#EAF3FC",
        relief="flat",
        bd=0,
        highlightthickness=0,
        font=("Malgun Gothic", STYLE.primary_font_size, "bold"),
        anchor="center",
        justify="center",
        pady=STYLE.primary_button_pady,
        cursor="hand2",
        **icon_button_kwargs(app, "action_play", 17),
    )
    app.dashboard_right_start.pack(fill="x")

    # R05: move the former drive-detail command cluster into the intentionally
    # unused space under Home > 빠른 실행.  This keeps the detail sidebar
    # informational and gives the commands a wider, more legible home surface.
    drive_tools_separator = tk.Frame(grid, bg="#D8E1EA", height=1)
    drive_tools_separator.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 4))
    app.home_drive_tools_separator = drive_tools_separator
    drive_tools_title = tk.Label(grid, text="드라이브 도구", bg="white", fg=COLORS["header"], font=("Malgun Gothic", STYLE.section_title_font_size, "bold"), anchor="w")
    drive_tools_title.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 4))
    app.home_drive_tools_title = drive_tools_title
    drive_tools = tk.Frame(grid, bg="white")
    drive_tools.grid(row=6, column=0, columnspan=2, sticky="nsew")
    grid.grid_rowconfigure(6, weight=1)
    for column in range(2):
        drive_tools.grid_columnconfigure(column, weight=1, uniform="home_drive_tools")
    for row in range(3):
        drive_tools.grid_rowconfigure(row, weight=1, minsize=STYLE.small_button_height)
    app.home_drive_tools_frame = drive_tools
    drive_tool_defs = (
        ("전체 분석", "action_search", app.start_all_drive_analysis),
        ("결과 새로고침", "action_refresh", app.refresh_dashboard),
        ("리포트 저장", "action_report", app.save_report),
        ("드라이브 상세", "action_detail", app.show_drive_recommendations),
        ("설정 · 예약", "action_settings", app.show_settings),
        ("도구 모음", "action_tools", app.show_drive_recommendations),
    )
    app.home_drive_tool_buttons = []
    for index, (text, icon_name, command) in enumerate(drive_tool_defs):
        button = tk.Button(
            drive_tools,
            text=text,
            command=command,
            bg="#F7FAFD",
            fg=COLORS["header"],
            activebackground="#E5F2FD",
            activeforeground=COLORS["primary_dark"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#C8DFF3",
            font=("Malgun Gothic", STYLE.action_font_size, "bold"),
            anchor="center",
            justify="center",
            pady=STYLE.action_button_pady,
            cursor="hand2",
            **icon_button_kwargs(app, icon_name, 13),
        )
        col = index % 2
        button.grid(
            row=index // 2,
            column=col,
            sticky="nsew",
            padx=((0, 3) if col == 0 else (3, 0)),
            pady=2,
        )
        app.home_drive_tool_buttons.append(button)

    return page


def _prepare_file_analysis(app) -> None:
    app.opt_file_analysis.set(True)
    app.show_dashboard_tab("cleanup")
    app.workflow_status_var.set("파일 분석 준비됨 · 설정을 확인한 뒤 시작 버튼을 눌러 실행하세요")


def _prepare_diagnostics(app) -> None:
    app.opt_security_scan.set(True)
    app.opt_system_diagnostics.set(True)
    app.show_dashboard_tab("cleanup")
    app.workflow_status_var.set("보안·Windows 진단 준비됨 · 저장장치 진단은 드라이브를 직접 선택한 뒤 시작하세요")


def _file_analysis_summary(app) -> tuple[str, bool]:
    result = getattr(app, "last_file_analysis", None)
    if result is None:
        previous = latest_activity_component("file_analysis")
        if previous.get("available"):
            return (
                f"이전 세션 요약 · 파일 {int(previous.get('scanned_files', 0) or 0):,}개 · "
                f"대용량 {int(previous.get('large_file_count', 0) or 0):,}개 · "
                f"중복 {int(previous.get('duplicate_group_count', 0) or 0):,}그룹 · 상세 결과는 재실행 필요",
                False,
            )
        return "결과 없음 · ‘다시 준비’에서 분석 옵션을 선택할 수 있습니다.", False
    large_count = len(getattr(result, "large_files", ()) or ())
    groups = tuple(getattr(result, "duplicate_groups", ()) or ())
    reclaimable = sum(max(0, int(getattr(group, "reclaimable_bytes", 0) or 0)) for group in groups)
    scanned = max(0, int(getattr(result, "scanned_files", 0) or 0))
    suffix = " · 일부 분석" if bool(getattr(result, "truncated", False)) else ""
    return f"파일 {scanned:,}개 · 대용량 {large_count:,}개 · 중복 {len(groups):,}그룹 · 절감 추정 {format_size(reclaimable)}{suffix}", True


def _diagnostic_summary(app) -> tuple[str, bool]:
    rows = collect_diagnostic_rows(
        security_scan=getattr(app, "last_security_scan", None),
        system_diagnostics=getattr(app, "last_system_diagnostics", None),
        storage_diagnostics=getattr(app, "last_storage_diagnostics", None),
    )
    if not rows:
        previous = latest_activity_component("diagnostics")
        if previous.get("available"):
            return (
                f"이전 세션 요약 · 결과 {int(previous.get('row_count', 0) or 0):,}건 · "
                f"주의·검토 {int(previous.get('review_count', 0) or 0):,}건 · 상세 결과는 재실행 필요",
                False,
            )
        return "결과 없음 · 보안/Windows 진단을 준비하거나 드라이브 진단을 선택하세요.", False
    benign = {"정상", "완료", "낮음"}
    review_count = sum(1 for row in rows if str(getattr(row, "status", "")).strip() not in benign)
    categories = len({row.category for row in rows})
    return f"{categories}개 범위 · 결과 {len(rows):,}건 · 주의·검토 {review_count:,}건", True


def refresh_home_page(app, *, drive_usage: dict[str, tuple[int, int, int]] | None = None) -> None:
    if not hasattr(app, "home_recent_title_var"):
        return
    summary = latest_cleanup_summary()
    if summary.get("available"):
        status = str(summary.get("status") or "completed")
        status_label = {"failed": "실패", "cancelled": "중지", "completed": "완료"}.get(status, "완료")
        app.home_recent_title_var.set(f"{str(summary.get('date') or '최근 정리')} · {status_label}")
        app.home_recent_detail_var.set(
            f"삭제 {int(summary.get('deleted_count', 0)):,}개 · 격리 {int(summary.get('quarantined_count', 0)):,}개 · "
            f"실패 {int(summary.get('failed_count', 0)):,}개 · 확보 {format_size(int(summary.get('freed_bytes_estimate', 0)))}"
        )
    else:
        app.home_recent_title_var.set("기록 없음")
        app.home_recent_detail_var.set("최근 실행 기록이 없습니다.")

    file_text, file_available = _file_analysis_summary(app)
    diagnostic_text, diagnostic_available = _diagnostic_summary(app)
    if hasattr(app, "home_file_analysis_var"):
        app.home_file_analysis_var.set(file_text)
    if hasattr(app, "home_diagnostics_var"):
        app.home_diagnostics_var.set(diagnostic_text)
    if hasattr(app, "home_file_results_button"):
        app.home_file_results_button.configure(state="normal" if file_available else "disabled")
    if hasattr(app, "home_diagnostic_results_button"):
        app.home_diagnostic_results_button.configure(state="normal" if diagnostic_available else "disabled")

    refresh_home_drive(app, drive_usage=drive_usage)


def refresh_home_drive(app, *, drive_usage: dict[str, tuple[int, int, int]] | None = None) -> None:
    """Update only the focused drive card, without rereading activity history."""
    if not hasattr(app, "home_drive_title_var"):
        return
    drive = str(getattr(app, "dashboard_focus_drive_var").get() or "C:").upper().rstrip("\\")
    if drive_usage is not None and drive in drive_usage:
        total, used, free = drive_usage[drive]
    else:
        total, used, free = _safe_usage(drive)
    if total:
        pct = used / total * 100.0
        app.home_drive_title_var.set(f"{drive} · 사용률 {pct:.0f}%")
        app.home_drive_detail_var.set(f"전체 {format_size(total)} · 사용 {format_size(used)} · 여유 {format_size(free)}")
    else:
        app.home_drive_title_var.set(f"{drive} · 상태 확인 제한")
        app.home_drive_detail_var.set("현재 환경에서 드라이브 용량 정보를 확인할 수 없습니다.")


def apply_home_responsive_widths(app) -> None:
    """Update Home text wrapping once the top-level geometry has settled."""
    try:
        result_width = max(240, int(app.home_results_content.winfo_width()) - 22)
        if result_width > 240 and abs(result_width - int(getattr(app, "_home_result_wrap_width", 0) or 0)) >= 8:
            for detail, _open_btn, _prepare_btn in getattr(app, "home_result_rows", ()):
                detail.configure(wraplength=result_width)
            app._home_result_wrap_width = result_width
            app._home_result_wrap_apply_count = int(getattr(app, "_home_result_wrap_apply_count", 0) or 0) + 1
    except (tk.TclError, AttributeError, ValueError):
        pass
    try:
        notice_parent = app.home_notice_label.master
        notice_width = max(240, int(notice_parent.winfo_width()) - 22)
        if notice_width > 240 and abs(notice_width - int(getattr(app, "_home_notice_wrap_width", 0) or 0)) >= 8:
            app.home_notice_label.configure(wraplength=notice_width)
            app.home_notice_source_label.configure(wraplength=notice_width)
            app._home_notice_wrap_width = notice_width
            app._home_notice_wrap_apply_count = int(getattr(app, "_home_notice_wrap_apply_count", 0) or 0) + 1
    except (tk.TclError, AttributeError, ValueError):
        pass


def set_home_mode(app, mode: str) -> None:
    """Apply Home density without hiding core dashboard capabilities.

    R18 reverses the R13/R16 regression where minimum-floor/laptop mode hid
    Drive Tools, notice content and result summaries. Width alone selects a
    compact mode; resizing vertically leaves the content composition stable.
    """
    laptop = mode == "laptop"
    compact_density = laptop
    for detail, _open_btn, _prepare_btn in getattr(app, "home_result_rows", ()):
        detail.configure(font=("Malgun Gothic", STYLE.body_font_size))
        if not detail.winfo_manager():
            detail.grid()

    notice_label = getattr(app, "home_notice_label", None)
    notice_more = getattr(app, "home_notice_more_button", None)
    if hasattr(app, "home_notice_var") and hasattr(app, "home_notice_full_text"):
        app.home_notice_var.set(_notice_home_summary(app.home_notice_full_text, max_items=2 if compact_density else 3))
    if notice_label is not None:
        notice_label.configure(font=("Malgun Gothic", STYLE.body_font_size))
        if not notice_label.winfo_manager():
            notice_label.pack(fill="x", padx=9 if compact_density else 11, pady=(0, 4), before=notice_more if notice_more is not None else None)
        else:
            notice_label.pack_configure(padx=9 if compact_density else 11, pady=(0, 4 if compact_density else 5))

    action_size = STYLE.action_font_size
    action_pady = 2 if compact_density else STYLE.action_button_pady
    quick_title = getattr(app, "home_quick_title", None)
    if quick_title is not None:
        quick_title.configure(font=("Malgun Gothic", STYLE.section_title_font_size, "bold"))
    for button in getattr(app, "home_quick_buttons", ()):
        button.configure(font=("Malgun Gothic", action_size, "bold"), pady=action_pady)
    quick_grid = getattr(app, "home_quick_grid", None)
    if quick_grid is not None:
        for row in range(3):
            quick_grid.grid_rowconfigure(row, minsize=34 if compact_density else STYLE.small_button_height)

    drive_tools_title = getattr(app, "home_drive_tools_title", None)
    if drive_tools_title is not None:
        drive_tools_title.configure(font=("Malgun Gothic", STYLE.section_title_font_size, "bold"))
    home_start = getattr(app, "dashboard_right_start", None)
    if home_start is not None:
        home_start.configure(font=("Malgun Gothic", STYLE.primary_font_size, "bold"), pady=4 if compact_density else STYLE.primary_button_pady)
    for button in getattr(app, "home_drive_tool_buttons", ()):
        button.configure(font=("Malgun Gothic", action_size, "bold"), pady=2 if compact_density else STYLE.action_button_pady)

    # Drive Tools are a first-class Home section. Never hide them merely
    # because the window is at its supported minimum size.
    drive_tools_frame = getattr(app, "home_drive_tools_frame", None)
    drive_tools_separator = getattr(app, "home_drive_tools_separator", None)
    if drive_tools_separator is not None and not drive_tools_separator.winfo_manager():
        drive_tools_separator.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(4 if compact_density else 6, 3 if compact_density else 4))
    if drive_tools_title is not None and not drive_tools_title.winfo_manager():
        drive_tools_title.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 3 if compact_density else 4))
    if drive_tools_frame is not None and not drive_tools_frame.winfo_manager():
        drive_tools_frame.grid(row=6, column=0, columnspan=2, sticky="nsew")
    if drive_tools_frame is not None:
        for row in range(3):
            drive_tools_frame.grid_rowconfigure(row, weight=1, minsize=34 if compact_density else STYLE.small_button_height)

    for detail, open_btn, prepare_btn in getattr(app, "home_result_rows", ()):
        for button in (open_btn, prepare_btn):
            button.configure(font=("Malgun Gothic", STYLE.action_font_size, "bold"), padx=5 if compact_density else 7, pady=2 if compact_density else 4)
