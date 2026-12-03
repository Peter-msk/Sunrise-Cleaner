from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from system_optimizer.config import (
    APP_DISPLAY_NAME,
    APP_VERSION,
    NOTICE_MAX_BYTES,
    NOTICE_NOTIFY_ON_FIRST_RUN_UPDATE_ONLY,
    PRODUCT_ID,
    UPDATE_ALLOWED_SCHEMES,
    UPDATE_CHECK_TIMEOUT_SECONDS,
)
from system_optimizer.core.update import UpdateInfo, check_for_updates, get_notice_urls, _is_allowed_metadata_url
from system_optimizer.utils.filesystem import safe_exists
from system_optimizer.utils.paths import get_update_state_path
from system_optimizer.utils.resources import resource_path


@dataclass
class NoticeDocument:
    notice_id: str
    title: str
    date: str
    level: str
    target_app: str
    target_version: str
    show_once: bool
    body: str
    raw_text: str = ""

    def applies_to_current_app(self) -> bool:
        app_ok = self.target_app.lower() in {"all", PRODUCT_ID.lower(), APP_DISPLAY_NAME.lower()}
        version_ok = self.target_version.lower() == "all" or self.target_version.lstrip("vV") == APP_VERSION
        return app_ok and version_ok

    def display_text(self) -> str:
        if self.raw_text.strip():
            return self.raw_text.strip()
        heading = self.title.strip() or f"{APP_DISPLAY_NAME} 공지사항"
        return f"{heading}\n{self.date}\n\n{self.body.strip()}".strip()


@dataclass
class NoticeMonitorResult:
    ok: bool
    changed: bool = False
    should_notify: bool = False
    update_available: bool = False
    current_version: str = APP_VERSION
    latest_version: str = ""
    title: str = APP_DISPLAY_NAME
    message: str = ""
    notice_text: str = ""
    source: str = ""
    signature: str = ""
    error: str = ""


def parse_notice_document(text: str) -> NoticeDocument:
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    lines = normalized.split("\n")
    if len(lines) < 3 or lines[0].strip() != "Sunrise Cleaner 공지사항":
        raise ValueError("notice.txt 첫 줄은 'Sunrise Cleaner 공지사항'이어야 합니다.")

    version_line_index = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip():
            version_line_index = index
            break
    if version_line_index is None:
        raise ValueError("notice.txt 최신 버전 줄이 없습니다.")
    version_line = lines[version_line_index].strip()
    match = re.fullmatch(r"현재 최신 버전:\s*v(\d+\.\d+\.\d+)", version_line)
    if not match:
        raise ValueError("notice.txt 최신 버전 줄 형식이 올바르지 않습니다.")

    body_lines = lines[version_line_index + 1:]
    body = "\n".join(body_lines).strip()
    if not body or not any(line.strip().startswith("-") for line in body_lines):
        raise ValueError("notice.txt 변경사항 하이픈 목록이 없습니다.")

    signature = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return NoticeDocument(
        notice_id=signature,
        title="Sunrise Cleaner 공지사항",
        date="",
        level="info",
        target_app=PRODUCT_ID,
        target_version="all",
        show_once=True,
        body=body,
        raw_text=normalized,
    )

def _is_https_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme.lower() in UPDATE_ALLOWED_SCHEMES and bool(parsed.netloc)


def _cache_busted_url(url: str) -> str:
    parsed = urlparse(url or "")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["sc_notice_check"] = str(int(time.time() // 3600))
    return urlunparse(parsed._replace(query=urlencode(query)))


def _fetch_notice_from_url(url: str) -> tuple[NoticeDocument, str]:
    if not _is_https_url(url):
        raise RuntimeError("공지사항 URL이 설정되지 않았거나 HTTPS가 아닙니다.")
    request = urllib.request.Request(
        _cache_busted_url(url),
        headers={
            "User-Agent": f"{APP_DISPLAY_NAME}/{APP_VERSION} ({PRODUCT_ID})",
            "Accept": "text/plain,text/*,*/*",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=UPDATE_CHECK_TIMEOUT_SECONDS) as response:
        final_url = str(response.geturl() or "")
        if not _is_allowed_metadata_url(final_url, get_notice_urls()):
            raise RuntimeError("공지사항 redirect 최종 위치가 허용된 endpoint가 아닙니다.")
        raw = response.read(NOTICE_MAX_BYTES + 1)
    if len(raw) > NOTICE_MAX_BYTES:
        raise ValueError("공지사항 파일이 허용 크기를 초과했습니다.")
    text = raw.decode("utf-8-sig", errors="replace")
    return parse_notice_document(text), url


def _fetch_remote_notice() -> tuple[NoticeDocument, str]:
    errors: list[str] = []
    for url in get_notice_urls():
        try:
            return _fetch_notice_from_url(url)
        except Exception as exc:
            errors.append(f"{url} -> {exc}")
    raise RuntimeError("모든 원격 notice.txt URL 확인 실패: " + " | ".join(errors))


def _read_packaged_notice() -> tuple[NoticeDocument, str]:
    path = resource_path("notice.txt")
    if safe_exists(path):
        with open(path, "r", encoding="utf-8-sig", errors="replace") as stream:
            return parse_notice_document(stream.read()), "packaged notice.txt fallback"
    raise FileNotFoundError("packaged notice.txt missing")


def _read_state() -> Dict[str, Any]:
    path = get_update_state_path()
    try:
        if safe_exists(path):
            with open(path, "r", encoding="utf-8") as stream:
                data = json.load(stream)
                return data if isinstance(data, dict) else {}
    except Exception:
        return {}
    return {}


def _write_state(state: Dict[str, Any]) -> None:
    path = get_update_state_path()
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(state, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except Exception:
        pass


def _make_signature(update_info: UpdateInfo, notice: NoticeDocument) -> str:
    payload = "\n".join([
        notice.notice_id,
        notice.title,
        notice.date,
        notice.body.strip(),
        str(update_info.latest_version or "확인 실패"),
    ])
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def fetch_notice_for_display() -> tuple[str, str, str]:
    notice_error = ""
    try:
        notice, notice_source = _fetch_remote_notice()
    except Exception as exc:
        notice_error = str(exc)
        try:
            notice, notice_source = _read_packaged_notice()
        except Exception as packaged_exc:
            return "표시할 공지사항이 없습니다.", "notice unavailable", f"{notice_error}; {packaged_exc}"
    if not notice.applies_to_current_app():
        return "현재 버전에 적용되는 공지사항이 없습니다.", notice_source, notice_error
    return notice.display_text(), notice_source, notice_error


def check_notice_and_update(initial: bool = False) -> NoticeMonitorResult:
    try:
        update_info = check_for_updates()
    except Exception as exc:
        update_info = UpdateInfo(
            current_version=APP_VERSION,
            latest_version="",
            update_available=False,
            source="update check failed",
            message=f"업데이트 정보 확인 실패: {exc}",
        )

    notice_error = ""
    try:
        notice, notice_source = _fetch_remote_notice()
    except Exception as exc:
        notice_error = str(exc)
        try:
            notice, notice_source = _read_packaged_notice()
        except Exception:
            notice = NoticeDocument("none", APP_DISPLAY_NAME, "", "info", "all", "all", True, "", "")
            notice_source = "notice unavailable"

    applies = bool(notice.body and notice.applies_to_current_app())
    signature = _make_signature(update_info, notice) if applies else ""
    state = _read_state()
    last_seen = str(state.get("last_seen_signature", ""))
    last_notified = str(state.get("last_notified_signature", ""))
    first_run = not bool(last_seen)
    changed = bool(signature and signature != last_seen)
    update_available = bool(update_info.update_available)

    should_notify = False
    if signature and signature != last_notified:
        if update_available:
            should_notify = True
        elif changed and not (first_run and NOTICE_NOTIFY_ON_FIRST_RUN_UPDATE_ONLY):
            should_notify = True
        elif changed and not first_run:
            should_notify = True
    if applies and not notice.show_once and changed:
        should_notify = True

    title = notice.title if applies else f"{APP_DISPLAY_NAME} 업데이트 공지"
    if update_available:
        message = f"새 버전 v{update_info.latest_version}을 사용할 수 있습니다. 업데이트 버튼으로 확인하세요."
    elif changed:
        message = "업데이트 공지사항이 변경되었습니다. 공지사항 보기에서 확인하세요."
    else:
        message = "업데이트 공지 변경사항이 없습니다."

    state.update({
        "last_seen_signature": signature,
        "last_seen_notice_id": notice.notice_id if applies else "",
        "last_seen_at": datetime.now().isoformat(timespec="seconds"),
        "last_latest_version": str(update_info.latest_version or "확인 실패"),
        "last_notice_source": notice_source,
        "last_manifest_source": update_info.source,
    })
    if should_notify:
        state["last_notified_signature"] = signature
        state["last_notified_notice_id"] = notice.notice_id
        state["last_notified_at"] = datetime.now().isoformat(timespec="seconds")
    _write_state(state)

    return NoticeMonitorResult(
        ok=bool(update_info.latest_version) and not notice_error,
        changed=changed,
        should_notify=should_notify,
        update_available=update_available,
        current_version=APP_VERSION,
        latest_version=str(update_info.latest_version or "확인 실패"),
        title=title,
        message=message,
        notice_text=notice.display_text() if applies else "",
        source=f"manifest: {update_info.source} / notice: {notice_source}" + (f" / notice error: {notice_error}" if notice_error else ""),
        signature=signature,
        error="; ".join(filter(None, [update_info.message if not update_info.latest_version else "", notice_error])),
    )
