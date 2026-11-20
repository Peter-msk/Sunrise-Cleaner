from __future__ import annotations

import json
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from system_optimizer.config import (
    APP_DISPLAY_NAME,
    APP_VERSION,
    COMPANY_NAME,
    AUTO_DOWNLOAD_UPDATE,
    AUTO_EXECUTE_UPDATE,
    LEGACY_RELEASE_EXE_NAME,
    OFFICIAL_RELEASE_EXE_NAME,
    PRODUCT_ID,
    SELF_UPDATE_MAX_EXE_BYTES,
    SELF_UPDATE_REQUIRE_SHA256,
    UPDATE_ALLOWED_SCHEMES,
    UPDATE_CHECK_TIMEOUT_SECONDS,
    UPDATE_ENABLED,
    UPDATE_MANIFEST_URL,
    UPDATE_MANIFEST_URLS,
    UPDATE_NOTICE_URL,
    UPDATE_NOTICE_URLS,
    UPDATE_RELEASE_TAG_URL,
    UPDATE_MAX_MANIFEST_BYTES,
)
from system_optimizer.utils.filesystem import safe_exists
from system_optimizer.utils.resources import resource_path


LATEST_FIELD_ORDER = (
    "app_name",
    "product_id",
    "company",
    "version",
    "release_url",
    "download_url",
    "sha256",
    "notes",
)
LATEST_REQUIRED_FIELDS = set(LATEST_FIELD_ORDER)
LATEST_ALLOWED_FIELDS = set(LATEST_FIELD_ORDER)

# v2.9.0 SC031 클라이언트가 사용한 전환용 12필드 형식.
# v2.9.1은 읽기 호환만 제공하며 새 배포 JSON은 위 8필드 형식으로 생성한다.
V290_BRIDGE_FIELD_ORDER = (
    "schema_version",
    "app_id",
    "app_name",
    "latest_version",
    "latest_version_display",
    "release_date",
    "download_url",
    "download_file_name",
    "sha256",
    "file_size_bytes",
    "notice_url",
    "minimum_supported_version",
)
V290_BRIDGE_FIELDS = set(V290_BRIDGE_FIELD_ORDER)

@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    update_available: bool
    source: str
    message: str
    release_url: str = ""
    download_url: str = ""
    notes: str = ""
    manifest: Optional[Dict[str, Any]] = None


def parse_version(value: str) -> Tuple[int, ...]:
    parts = []
    for token in str(value).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits or 0))
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    return parse_version(latest) > parse_version(current)


def _is_https_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme.lower() in UPDATE_ALLOWED_SCHEMES and bool(parsed.netloc)




def _is_allowed_metadata_url(url: str, candidates: tuple[str, ...]) -> bool:
    """Validate the final manifest/notice location after redirects.

    Metadata endpoints are fixed product contracts. Queries may change for
    cache busting, but scheme/host/path must remain one of the configured
    endpoints so a redirect cannot silently move update metadata to another
    origin.
    """
    parsed = urlparse(url or "")
    if parsed.scheme.lower() not in UPDATE_ALLOWED_SCHEMES or not parsed.netloc:
        return False
    actual = (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/")
    allowed = set()
    for candidate in candidates:
        ref = urlparse(str(candidate or ""))
        if ref.scheme and ref.netloc:
            allowed.add((ref.scheme.lower(), ref.netloc.lower(), ref.path or "/"))
    return actual in allowed

def _cache_busted_url(url: str) -> str:
    parsed = urlparse(url or "")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["sc_check"] = str(int(time.time()))
    return urlunparse(parsed._replace(query=urlencode(query)))


def _normalize_url_list(primary: str, candidates: tuple[str, ...]) -> tuple[str, ...]:
    ordered: list[str] = []
    for url in (primary, *candidates):
        value = str(url or "").strip()
        if value and value not in ordered:
            ordered.append(value)
    return tuple(ordered)


def get_manifest_urls() -> tuple[str, ...]:
    return _normalize_url_list(UPDATE_MANIFEST_URL, tuple(UPDATE_MANIFEST_URLS))


def get_notice_urls() -> tuple[str, ...]:
    return _normalize_url_list(UPDATE_NOTICE_URL, tuple(UPDATE_NOTICE_URLS))


def _validate_sha256_value(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-fA-F]{64}", str(value or "").strip()))


def _expected_download_url(version: str) -> str:
    return _expected_download_urls(version)[0]


def _expected_download_urls(version: str) -> tuple[str, ...]:
    """Return canonical and v3.3 migration-bridge asset URLs for a version."""
    base = "https://github.com/Peter-msk/Sunrise-Cleaner/releases/download/"
    return (
        f"{base}v{version}/{OFFICIAL_RELEASE_EXE_NAME}",
        f"{base}v{version}/{LEGACY_RELEASE_EXE_NAME}",
    )


def _validate_legacy_manifest(data: Dict[str, Any]) -> Dict[str, Any]:
    actual_order = tuple(data.keys())
    if actual_order != LATEST_FIELD_ORDER:
        raise ValueError(
            "Sunrise Cleaner latest.json은 v2.8.0 호환 8필드 순서를 유지해야 합니다: "
            + ", ".join(LATEST_FIELD_ORDER)
        )
    if str(data.get("app_name", "")).strip() != APP_DISPLAY_NAME:
        raise ValueError("업데이트 정보의 app_name이 현재 프로그램과 맞지 않습니다.")
    if str(data.get("product_id", "")).strip() != PRODUCT_ID:
        raise ValueError("업데이트 정보의 product_id가 현재 프로그램과 맞지 않습니다.")
    if str(data.get("company", "")).strip() != COMPANY_NAME:
        raise ValueError("업데이트 정보의 company가 현재 프로그램과 맞지 않습니다.")

    latest_version = str(data.get("version", "")).strip().lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", latest_version):
        raise ValueError("업데이트 버전 형식이 올바르지 않습니다.")

    release_url = str(data.get("release_url", "")).strip()
    expected_release_url = (
        "https://github.com/Peter-msk/Sunrise-Cleaner/releases/tag/"
        f"v{latest_version}"
    )
    if release_url != expected_release_url or not _is_https_url(release_url):
        raise ValueError("release_url은 해당 버전의 GitHub Release 태그 주소여야 합니다.")

    download_url = str(data.get("download_url", "")).strip()
    expected_urls = _expected_download_urls(latest_version)
    if download_url not in expected_urls:
        raise ValueError("download_url은 버전 고정 GitHub Release 공식/구형 호환 경로와 정확히 일치해야 합니다.")
    if "/releases/latest/" in download_url.lower() or "%20" in download_url.lower() or " " in download_url:
        raise ValueError("download_url에 latest 경로, %20 또는 공백을 사용할 수 없습니다.")

    sha256 = str(data.get("sha256", "")).strip().lower()
    if SELF_UPDATE_REQUIRE_SHA256 and not _validate_sha256_value(sha256):
        raise ValueError("업데이트 파일 SHA-256 정보가 올바르지 않습니다.")

    notes = str(data.get("notes", "")).strip()
    if not notes:
        raise ValueError("업데이트 notes가 비어 있습니다.")

    normalized = dict(data)
    normalized["version"] = latest_version
    normalized["latest_version"] = latest_version
    normalized["release_url"] = release_url
    normalized["download_url"] = download_url
    normalized["sha256"] = sha256
    normalized["notes"] = notes
    normalized["download_file_name"] = download_url.rsplit("/", 1)[-1]
    normalized["migration_bridge"] = download_url == expected_urls[1]
    normalized["manifest_format"] = "legacy_8field"
    return normalized


def _validate_v290_bridge_manifest(data: Dict[str, Any]) -> Dict[str, Any]:
    """v2.9.0 -> v2.9.1 전환 기간에만 읽는 SC031 12필드 형식."""
    if tuple(data.keys()) != V290_BRIDGE_FIELD_ORDER:
        raise ValueError("v2.9.0 전환용 latest.json 12필드 순서가 올바르지 않습니다.")
    if str(data.get("schema_version", "")).strip() != "1.0":
        raise ValueError("전환용 schema_version은 1.0이어야 합니다.")
    if str(data.get("app_id", "")).strip() != PRODUCT_ID:
        raise ValueError("전환용 app_id가 현재 프로그램과 맞지 않습니다.")
    if str(data.get("app_name", "")).strip() != APP_DISPLAY_NAME:
        raise ValueError("전환용 app_name이 현재 프로그램과 맞지 않습니다.")

    latest_version = str(data.get("latest_version", "")).strip().lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", latest_version):
        raise ValueError("전환용 최신 버전 형식이 올바르지 않습니다.")
    if str(data.get("latest_version_display", "")).strip() != f"v{latest_version}":
        raise ValueError("전환용 latest_version_display가 일치하지 않습니다.")
    download_file_name = str(data.get("download_file_name", "")).strip()
    if download_file_name.lower() not in {OFFICIAL_RELEASE_EXE_NAME.lower(), LEGACY_RELEASE_EXE_NAME.lower()}:
        raise ValueError("전환용 공식 실행파일명이 일치하지 않습니다.")

    download_url = str(data.get("download_url", "")).strip()
    expected_urls = _expected_download_urls(latest_version)
    if download_url not in expected_urls or download_url.rsplit("/", 1)[-1].lower() != download_file_name.lower():
        raise ValueError("전환용 download_url이 버전 고정 공식/구형 호환 주소와 일치하지 않습니다.")
    sha256 = str(data.get("sha256", "")).strip().lower()
    if SELF_UPDATE_REQUIRE_SHA256 and not _validate_sha256_value(sha256):
        raise ValueError("전환용 SHA-256 형식이 올바르지 않습니다.")
    try:
        file_size = int(data.get("file_size_bytes", 0) or 0)
    except Exception as exc:
        raise ValueError("전환용 파일 크기 정보가 올바르지 않습니다.") from exc
    if file_size <= 0 or file_size > SELF_UPDATE_MAX_EXE_BYTES:
        raise ValueError("전환용 파일 크기가 허용 범위를 벗어났습니다.")
    if str(data.get("notice_url", "")).strip() != UPDATE_NOTICE_URL:
        raise ValueError("전환용 notice_url이 공식 주소와 일치하지 않습니다.")

    return {
        **data,
        "version": latest_version,
        "latest_version": latest_version,
        "release_url": (
            "https://github.com/Peter-msk/Sunrise-Cleaner/releases/tag/"
            f"v{latest_version}"
        ),
        "download_url": download_url,
        "download_file_name": download_file_name,
        "migration_bridge": download_url == expected_urls[1],
        "sha256": sha256,
        "file_size_bytes": file_size,
        "notes": f"Sunrise Cleaner v{latest_version} 전환 릴리즈",
        "manifest_format": "v290_bridge_12field",
    }


def _validate_manifest(data: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("업데이트 정보 형식이 올바르지 않습니다.")
    keys = tuple(data.keys())
    if keys == LATEST_FIELD_ORDER:
        return _validate_legacy_manifest(data)
    if keys == V290_BRIDGE_FIELD_ORDER:
        return _validate_v290_bridge_manifest(data)
    raise ValueError(
        "지원하지 않는 latest.json 형식입니다. 영구 형식은 v2.8.0 호환 8필드이며, "
        "v2.9.0 전환용 12필드는 읽기 호환만 제공합니다."
    )


def _read_packaged_manifest() -> Optional[Dict[str, Any]]:
    path = resource_path("latest.json")
    if safe_exists(path):
        with open(path, "r", encoding="utf-8") as stream:
            return _validate_manifest(json.load(stream))
    return None


def _fetch_manifest_from_url(url: str) -> Dict[str, Any]:
    if not _is_https_url(url):
        raise RuntimeError("업데이트 manifest URL이 설정되지 않았거나 HTTPS가 아닙니다.")
    request = urllib.request.Request(
        _cache_busted_url(url),
        headers={
            "User-Agent": f"{APP_DISPLAY_NAME}/{APP_VERSION} ({PRODUCT_ID})",
            "Accept": "application/json,text/plain,*/*",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=UPDATE_CHECK_TIMEOUT_SECONDS) as response:
        final_url = str(response.geturl() or "")
        if not _is_allowed_metadata_url(final_url, get_manifest_urls()):
            raise RuntimeError("업데이트 manifest redirect 최종 위치가 허용된 endpoint가 아닙니다.")
        raw = response.read(UPDATE_MAX_MANIFEST_BYTES + 1)
    if len(raw) > UPDATE_MAX_MANIFEST_BYTES:
        raise ValueError("업데이트 정보 크기가 허용 범위를 초과했습니다.")
    text = raw.decode("utf-8-sig", errors="replace")
    if not text.strip():
        raise ValueError("업데이트 정보가 비어 있습니다.")
    return _validate_manifest(json.loads(text))


def _fetch_remote_manifest() -> tuple[Dict[str, Any], str]:
    if not UPDATE_ENABLED:
        raise RuntimeError("업데이트 확인 기능이 비활성화되어 있습니다.")
    errors: list[str] = []
    for url in get_manifest_urls():
        try:
            return _fetch_manifest_from_url(url), url
        except Exception as exc:
            errors.append(f"{url} -> {exc}")
    raise RuntimeError("업데이트 정보를 확인하지 못했습니다. 잠시 후 다시 시도하세요.")


def check_for_updates() -> UpdateInfo:
    """자동 다운로드·자동 실행 없이 latest.json만 확인한다."""
    candidates: list[tuple[Dict[str, Any], str]] = []
    try:
        candidates.append(_fetch_remote_manifest())
    except Exception:
        pass

    # A stale GitHub Pages file must not hide a newer manifest embedded in the
    # executable.  This is especially useful during a versioned release
    # publication window; the highest validated version wins, while the
    # remote manifest remains preferred when both versions are equal.
    try:
        packaged = _read_packaged_manifest()
        if packaged is not None:
            candidates.append((packaged, "packaged latest.json fallback"))
    except Exception:
        pass

    if not candidates:
        return UpdateInfo(
            current_version=APP_VERSION,
            latest_version="",
            update_available=False,
            source=UPDATE_MANIFEST_URL,
            message="최신 버전 정보를 확인하지 못했습니다.",
        )

    manifest, source = max(candidates, key=lambda item: parse_version(str(item[0].get("version", ""))))
    latest_version = str(manifest["version"])
    available = is_newer_version(latest_version, APP_VERSION)
    return UpdateInfo(
        current_version=APP_VERSION,
        latest_version=latest_version,
        update_available=available,
        source=source,
        message="새 버전을 사용할 수 있습니다." if available else "현재 버전이 최신입니다.",
        release_url=str(manifest["release_url"]),
        download_url=str(manifest["download_url"]),
        notes=str(manifest["notes"]),
        manifest=manifest,
    )


def security_policy_text() -> str:
    return "\n".join([
        "Sunrise Cleaner 사용자 보호 정책",
        "",
        f"프로그램: {APP_DISPLAY_NAME} v{APP_VERSION}",
        "",
        "[업데이트 원칙]",
        "- 업데이트는 사용자가 직접 확인하고 승인한 경우에만 진행됩니다.",
        "- 다운로드는 버전이 고정된 공식 GitHub HTTPS 주소만 허용합니다.",
        "- 파일 크기, SHA-256, Windows MZ 헤더를 확인한 뒤에만 교체합니다.",
        "- 기존 실행파일은 교체 중에만 SunriseCleaner.previous.exe로 임시 백업하고, 새 UI 정상 시작 후 자동 삭제합니다. 교체 helper는 SunriseCleanerUpdater.exe입니다.",
        "- 파일 전환 또는 새 프로세스 생성 API 자체가 실패하면 이전 버전을 즉시 원복합니다.",
        "- 업데이트 실패 원인은 update.log와 update_helper.log에 기록합니다.",
        "- 사용자 PC 업데이트 과정에서는 인증서 생성·저장소 변경·PKCS#7·격리 preflight·health marker를 사용하지 않습니다.",
        "- 공식 EXE는 빌드 PC에서 Sunrise Group Authenticode 서명을 적용한 뒤 SHA-256을 계산합니다.",
        "",
        "[정리 작업 원칙]",
        "- 검색/검토 단계에서는 삭제하지 않습니다.",
        "- 삭제는 사용자가 선택 창에서 확정한 항목에 대해서만 수행합니다.",
        "- 시스템 보호 경로와 실행 중인 프로그램 관련 항목은 삭제 대상에서 제외될 수 있습니다.",
        "- 삭제 완료, 삭제 제외, 삭제 실패 항목은 결과 화면과 리포트에서 확인할 수 있습니다.",
    ])


assert AUTO_DOWNLOAD_UPDATE is False
assert AUTO_EXECUTE_UPDATE is False
