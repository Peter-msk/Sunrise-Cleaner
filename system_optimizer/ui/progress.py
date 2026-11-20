from __future__ import annotations

import re
import threading
import time

from system_optimizer.ui.theme import set_progress_style

_GENERIC_WHITESPACE = re.compile(r"\s+")
_COUNT_PAIR_RE = re.compile(r"(?P<done>[\d,]+)\s*/\s*(?P<total>[\d,]+)")
_CANDIDATE_RE = re.compile(r"(?:표시\s*후보|후보|파일)\s*(?P<count>[\d,]+)개")
_SIZE_RE = re.compile(r"(?P<size>\d+(?:\.\d+)?\s*(?:B|KB|MB|GB|TB|PB))", re.IGNORECASE)


def _clean_display_text(value: object) -> str:
    text = str(value or "-")
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return _GENERIC_WHITESPACE.sub(" ", text).strip() or "-"


def _compact_display_text(value: object, max_chars: int = 96) -> str:
    text = _clean_display_text(value)
    if len(text) <= max_chars:
        return text
    keep = max(16, (max_chars - 3) // 2)
    return f"{text[:keep]}...{text[-keep:]}"


def _task_display_text(value: object) -> str:
    """Return a concise one-line stage name for the metric row.

    The complete phase text is already shown above the progress bar.  Keeping
    this duplicate metric to one semantic line prevents a long stage name from
    consuming the two-line path/detail area at the bottom of the fixed-height
    progress card.
    """
    text = _clean_display_text(value).replace("...", "").replace("…", "").strip()
    keyword_labels = (
        (("저장장치 인벤토리", "건강정보"), "저장장치 진단"),
        (("파일시스템", "점검"), "파일시스템 점검"),
        (("종합 건강등급",), "건강등급 계산"),
        (("Windows 시스템 건강",), "시스템 진단"),
        (("대용량", "중복"), "대용량·중복"),
        (("대용량",), "대용량 분석"),
        (("중복",), "중복 분석"),
        (("디스크 정밀",), "디스크 정밀"),
        (("선택형",), "앱 캐시·잔여"),
        (("ActiveX",), "프로그램·AX"),
        (("인쇄 대기열",), "인쇄 대기열"),
        (("업데이트", "잔여"), "업데이트 잔여"),
        (("자동 안전",), "자동 정리"),
        (("삭제 후보 용량",), "삭제 후보 용량"),
    )
    for keywords, label in keyword_labels:
        if all(keyword in text for keyword in keywords):
            return label
    compact = text
    for token in (" 진행 중", " 수행 중", " 검색 중", " 분석 중", " 준비 중", " 완료"):
        compact = compact.replace(token, "")
    compact = compact.strip(" .") or "-"
    return compact if len(compact) <= 8 else compact[:7] + "…"


def _wrap_metric_text(value: object, line_chars: int = 14, max_lines: int = 2) -> str:
    text = _clean_display_text(value)
    if len(text) <= line_chars:
        return text
    lines: list[str] = []
    rest = text
    while rest and len(lines) < max_lines:
        if len(rest) <= line_chars:
            lines.append(rest)
            break
        if len(lines) == max_lines - 1:
            lines.append(rest[: max(4, line_chars - 1)] + "…")
            break
        cut = rest.rfind(" ", 0, line_chars + 1)
        if cut < max(6, line_chars // 2):
            cut = line_chars
        lines.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return "\n".join(lines) if lines else "-"


def _wrap_long_text(value: object, line_chars: int = 68, max_lines: int = 2) -> str:
    text = _clean_display_text(value)
    if len(text) <= line_chars:
        return text

    lines: list[str] = []
    rest = text
    separators = ("\\", "/", " ", "-", "_")
    while rest and len(lines) < max_lines:
        if len(rest) <= line_chars:
            lines.append(rest)
            break
        if len(lines) == max_lines - 1:
            lines.append("…" + rest[-max(8, line_chars - 1):])
            break
        cut = -1
        window = rest[: line_chars + 1]
        lower_bound = max(20, int(line_chars * 0.45))
        for sep in separators:
            pos = window.rfind(sep)
            if pos >= lower_bound:
                cut = max(cut, pos + (1 if sep in ("\\", "/") else 0))
        if cut <= 0:
            cut = line_chars
        lines.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return "\n".join(lines) if lines else "-"


def _path_display_text(value: object, prefix: str = "현재 위치") -> str:
    text = _clean_display_text(value)
    if text in {"-", "경로: -", "현재 위치: -"}:
        return f"{prefix}: -"
    if text.startswith("경로:"):
        text = text.split(":", 1)[1].strip()
    wrapped = _wrap_long_text(text, line_chars=44, max_lines=2)
    lines = wrapped.splitlines() or ["-"]
    if len(lines) == 1:
        return f"{prefix}: {lines[0]}"
    indent = " " * (len(prefix) + 2)
    return f"{prefix}: {lines[0]}\n" + "\n".join(f"{indent}{line}" for line in lines[1:])


def _format_elapsed(started_at, finished_at=None) -> str:
    if not started_at:
        return "00:00:00"
    end = finished_at or time.monotonic()
    total = max(0, int(end - started_at))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _set_var_if_changed(variable, value: str) -> None:
    if variable.get() != value:
        variable.set(value)


def refresh_elapsed_labels(app) -> None:
    _set_var_if_changed(
        app.search_metric_elapsed_var,
        _format_elapsed(app.search_started_at, app.search_finished_at),
    )
    _set_var_if_changed(
        app.delete_metric_elapsed_var,
        _format_elapsed(app.delete_started_at, app.delete_finished_at),
    )


def _progress_lock(app) -> threading.Lock:
    lock = getattr(app, "_sunrise_progress_lock", None)
    if lock is None:
        lock = threading.Lock()
        setattr(app, "_sunrise_progress_lock", lock)
    return lock


def _emit_latest(app, kind: str, data: dict) -> None:
    latest_attr = f"_sunrise_latest_{kind}"
    pending_attr = f"_sunrise_pending_{kind}"
    lock = _progress_lock(app)
    with lock:
        setattr(app, latest_attr, data)
        if getattr(app, pending_attr, False):
            return
        setattr(app, pending_attr, True)
    app.ui_queue.put((kind, None))


def take_latest_progress(app, kind: str, fallback: object = None) -> dict | None:
    latest_attr = f"_sunrise_latest_{kind}"
    pending_attr = f"_sunrise_pending_{kind}"
    lock = _progress_lock(app)
    with lock:
        data = getattr(app, latest_attr, None)
        setattr(app, latest_attr, None)
        setattr(app, pending_attr, False)
    if isinstance(data, dict):
        return data
    return fallback if isinstance(fallback, dict) else None


def emit_search_progress(app, pct: float, phase: str, path: str = "-", drive: str = "-", scan: str = "-", state: str = "run") -> None:
    _emit_latest(app, "search_progress", {"pct": pct, "phase": phase, "path": path, "drive": drive, "scan": scan, "state": state})


def emit_delete_progress(app, pct: float, phase: str, path: str = "-", count: str = "-", state: str = "run") -> None:
    _emit_latest(app, "delete_progress", {"pct": pct, "phase": phase, "path": path, "count": count, "state": state})


def _update_search_metrics(app, phase: str, drive: str, scan: str) -> None:
    _set_var_if_changed(app.search_metric_task_var, _task_display_text(phase))
    combined = f"{drive} {scan}"
    candidate = _CANDIDATE_RE.search(combined)
    if candidate:
        _set_var_if_changed(app.search_metric_items_var, f"{int(candidate.group('count').replace(',', '')):,}개")
    sizes = _SIZE_RE.findall(scan)
    if sizes:
        _set_var_if_changed(app.search_metric_size_var, sizes[-1].upper().replace("  ", " "))


def _update_delete_metrics(app, phase: str, count_text: str) -> None:
    pair = _COUNT_PAIR_RE.search(count_text)
    if pair:
        done = int(pair.group("done").replace(",", ""))
        total = int(pair.group("total").replace(",", ""))
        _set_var_if_changed(app.delete_metric_pending_var, f"{max(total - done, 0):,}개")
        _set_var_if_changed(app.delete_metric_processed_var, f"{done:,} / {total:,}")
    sizes = _SIZE_RE.findall(count_text)
    if sizes:
        _set_var_if_changed(app.delete_metric_size_var, sizes[-1].upper().replace("  ", " "))
    if "대기" in phase and not pair:
        _set_var_if_changed(app.delete_metric_processed_var, "0 / 0")



def _sync_dashboard_progress(app, pct: float, phase: str, state: str, *, title: str) -> None:
    """Update the Drive Analysis workspace progress control only.

    Home owns its primary action button and never receives in-place progress
    text or a progressbar. Drive workflows navigate to the Drive Analysis page
    before they start, so the live phase has a stable, domain-appropriate home.
    """
    bar = getattr(app, "dashboard_workflow_progress", None)
    if bar is None:
        return
    value = max(0.0, min(100.0, float(pct)))
    if float(bar["value"]) != value:
        bar["value"] = value
    title_var = getattr(app, "dashboard_progress_title_var", None)
    phase_var = getattr(app, "dashboard_progress_phase_var", None)
    percent_var = getattr(app, "dashboard_progress_percent_var", None)
    if title_var is not None:
        _set_var_if_changed(title_var, title)
    if phase_var is not None:
        _set_var_if_changed(phase_var, phase or "진행 중")
    if percent_var is not None:
        _set_var_if_changed(percent_var, f"{value:.0f}%")
    set_progress_style(bar, state)

def apply_search_progress(app, data: dict) -> None:
    pct = float(data.get("pct", 0))
    phase = _compact_display_text(data.get("phase", ""), 96)
    drive = _compact_display_text(data.get("drive", "-"), 100)
    scan = _compact_display_text(data.get("scan", "-"), 120)
    state = str(data.get("state", "run"))

    if float(app.search_progress["value"]) != pct:
        app.search_progress["value"] = pct
    _set_var_if_changed(app.search_phase_var, phase)
    _set_var_if_changed(app.search_percent_var, f"{pct:.1f}%")
    raw_path = _clean_display_text(data.get("path", "-"))
    _set_var_if_changed(app.search_path_var, _path_display_text(raw_path))
    detail_full_var = getattr(getattr(app, "search_progress_card", None), "detail_full_var", None)
    if detail_full_var is not None:
        _set_var_if_changed(detail_full_var, f"현재 위치: {raw_path}")
    _set_var_if_changed(app.drive_var, drive)
    _set_var_if_changed(app.scan_var, scan)
    _update_search_metrics(app, phase, drive, scan)
    if state in {"done", "warn"} and app.search_started_at and app.search_finished_at is None:
        app.search_finished_at = time.monotonic()
    # Progress messages arrive throughout a scan. Keep them local to the
    # progress card; on_workflow_done refreshes dashboard data after the final
    # workflow results have been stored.
    refresh_elapsed_labels(app)
    set_progress_style(app.search_progress, state)
    _sync_dashboard_progress(app, pct, phase, state, title="검사 진행률")


def apply_delete_progress(app, data: dict) -> None:
    pct = float(data.get("pct", 0))
    phase = _compact_display_text(data.get("phase", ""), 96)
    count_text = _compact_display_text(data.get("count", "-"), 96)
    state = str(data.get("state", "run"))

    if state == "run" and app.delete_started_at is None:
        app.delete_started_at = time.monotonic()
    if float(app.delete_progress["value"]) != pct:
        app.delete_progress["value"] = pct
    _set_var_if_changed(app.delete_phase_var, phase)
    _set_var_if_changed(app.delete_percent_var, f"{pct:.1f}%")
    path = data.get("path", "-")
    if _clean_display_text(path) == "-" and "대기" in phase:
        _set_var_if_changed(app.delete_path_var, "검색·검토 완료 후 항목 검토 및 승인 대기")
        full_detail = "검색·검토 완료 후 항목 검토 및 승인 대기"
    else:
        raw_path = _clean_display_text(path)
        _set_var_if_changed(app.delete_path_var, _path_display_text(raw_path, prefix="현재 처리"))
        full_detail = f"현재 처리: {raw_path}"
    detail_full_var = getattr(getattr(app, "delete_progress_card", None), "detail_full_var", None)
    if detail_full_var is not None:
        _set_var_if_changed(detail_full_var, full_detail)
    _set_var_if_changed(app.delete_count_var, f"진행: {count_text}")
    _update_delete_metrics(app, phase, count_text)
    if state in {"done", "warn"} and app.delete_started_at and app.delete_finished_at is None:
        app.delete_finished_at = time.monotonic()
    refresh_elapsed_labels(app)
    set_progress_style(app.delete_progress, state)
    if state != "idle":
        _sync_dashboard_progress(app, pct, phase, state, title="정리 진행률")
