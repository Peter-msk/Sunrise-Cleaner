from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import threading
import time
import ctypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from system_optimizer.config import (
    SECURITY_SCAN_DEFENDER_TIMEOUT_SECONDS,
    SECURITY_SCAN_HASH_MAX_BYTES,
    SECURITY_SCAN_MAX_FILES,
    SECURITY_SCAN_MAX_FINDINGS,
    SECURITY_SCAN_MAX_SECONDS,
    SECURITY_SCAN_ROOT_NAMES,
    SECURITY_SCAN_SUSPICIOUS_EXTENSIONS,
)
from system_optimizer.core.startup_analysis import collect_startup_entries
from system_optimizer.core.windows_query import run_cancellable, run_quiet, system32_tool
from system_optimizer.utils.filesystem import (
    is_reparse_or_symlink,
    is_reparse_or_symlink_stat,
    safe_realpath,
    stat_no_follow,
)


SecurityProgressCB = Callable[[float, str, str], None]


@dataclass(frozen=True)
class SecurityProviderStatus:
    name: str
    enabled: bool | None
    up_to_date: bool | None
    source: str
    detail: str
    state_code: str = ""


@dataclass(frozen=True)
class SecurityFinding:
    key: str
    title: str
    severity: str
    path: str
    reason: str
    source: str
    extension: str = ""
    sha256: str = ""
    zone_identifier: bool = False
    confidence: str = "보통"
    signature_status: str = "확인 제한"
    quarantine_status: str = "확인 제한"


@dataclass(frozen=True)
class SecurityScanResult:
    providers: tuple[SecurityProviderStatus, ...]
    findings: tuple[SecurityFinding, ...]
    scanned_files: int
    skipped_files: int
    elapsed_seconds: float
    final_state: str
    summary_lines: tuple[str, ...]
    signature_checked: int = 0
    signature_valid: int = 0
    quarantine_checked: int = 0


@dataclass(frozen=True)
class DefenderScanResult:
    ok: bool
    status: str
    return_code: int
    output: str
    elapsed_seconds: float
    message: str


def parse_antivirus_product_output(output: str) -> tuple[SecurityProviderStatus, ...]:
    """Parse SecurityCenter2 output without treating an opaque state code as proof.

    Windows productState encodings differ between vendors and releases. The
    scanner therefore preserves the raw code and leaves enabled/up-to-date
    unknown unless a provider explicitly exposes a reliable field. Defender's
    service state is handled separately below.
    """
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw in (output or "").replace("\ufeff", "").splitlines():
        line = raw.strip()
        if not line:
            if current:
                records.append(current)
                current = {}
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        current[key.strip().lower()] = value.strip()
    if current:
        records.append(current)

    providers: list[SecurityProviderStatus] = []
    for record in records:
        name = (record.get("displayname") or record.get("name") or "등록된 백신 제품").strip()
        state = (record.get("productstate") or record.get("state") or "").strip()
        state_code = state
        if state:
            try:
                state_code = f"0x{int(state, 0):06X}"
            except ValueError:
                state_code = state
        providers.append(
            SecurityProviderStatus(
                name=name,
                enabled=None,
                up_to_date=None,
                source="Windows Security Center",
                detail="공급자가 보고한 상태 코드만 확인했습니다. 실제 보호·업데이트 상태는 Windows 보안에서 확인하세요.",
                state_code=state_code,
            )
        )
    return tuple(providers)


def parse_service_state(output: str) -> str:
    upper = (output or "").upper()
    if "RUNNING" in upper:
        return "running"
    if "STOPPED" in upper:
        return "stopped"
    if "FAILED" in upper or "1060" in upper or "NOT_FOUND" in upper:
        return "not_found"
    return "unknown"


def _query_windows_security_providers(cancel_token: threading.Event) -> tuple[SecurityProviderStatus, ...]:
    if os.name != "nt":
        return (
            SecurityProviderStatus(
                "Windows 보안 공급자",
                None,
                None,
                "unsupported",
                "Windows 전용 기능입니다.",
            ),
        )
    if cancel_token.is_set():
        return ()

    providers: list[SecurityProviderStatus] = []
    wmic = system32_tool("wbem\\wmic.exe")
    try:
        code, output = run_quiet(
            [wmic, "/namespace:\\\\root\\SecurityCenter2", "path", "AntiVirusProduct", "get", "displayName,productState", "/format:list"],
            timeout=12,
        )
        if code == 0:
            providers.extend(parse_antivirus_product_output(output))
    except Exception:
        pass

    sc = system32_tool("sc.exe")
    try:
        code, output = run_quiet([sc, "query", "WinDefend"], timeout=10)
        state = parse_service_state(output) if code == 0 else "not_found"
        providers.append(
            SecurityProviderStatus(
                "Microsoft Defender Antivirus",
                state == "running" if state != "unknown" and state != "not_found" else None,
                None,
                "WinDefend 서비스",
                {
                    "running": "WinDefend 서비스가 실행 중입니다.",
                    "stopped": "WinDefend 서비스가 중지 상태입니다. Windows 보안 앱에서 원인을 확인하세요.",
                    "not_found": "WinDefend 서비스를 확인하지 못했습니다.",
                }.get(state, "WinDefend 서비스 상태를 판별하지 못했습니다."),
            )
        )
    except Exception as exc:
        providers.append(SecurityProviderStatus("Microsoft Defender Antivirus", None, None, "WinDefend 서비스", str(exc)))

    try:
        code, output = run_quiet([sc, "query", "wscsvc"], timeout=10)
        state = parse_service_state(output) if code == 0 else "not_found"
        providers.append(
            SecurityProviderStatus(
                "Windows Security Center",
                state == "running" if state not in {"unknown", "not_found"} else None,
                None,
                "wscsvc 서비스",
                "Security Center 서비스 실행 상태를 확인했습니다." if state == "running" else f"Security Center 상태: {state}",
            )
        )
    except Exception:
        pass
    return tuple(providers)


def defender_command() -> str:
    if os.name != "nt":
        return ""
    candidate = system32_tool(r"Microsoft\Windows Defender\MpCmdRun.exe")
    return candidate if os.path.isfile(candidate) else ""


def run_windows_defender_quick_scan(
    cancel_token: threading.Event,
    progress_cb: Callable[[float, str], None] | None = None,
) -> DefenderScanResult:
    """Run the vendor tool only after the UI has obtained explicit approval."""
    started = time.monotonic()
    command_path = defender_command()
    if not command_path:
        return DefenderScanResult(False, "unsupported", -1, "", 0.0, "Microsoft Defender 명령 도구를 찾지 못했습니다.")
    result = run_cancellable(
        [command_path, "-Scan", "-ScanType", "1"],
        cancel_token,
        timeout_seconds=SECURITY_SCAN_DEFENDER_TIMEOUT_SECONDS,
        label="Microsoft Defender 빠른 검사 진행 중...",
        progress_cb=progress_cb,
    )
    if result.status == "cancelled":
        message = "사용자 요청으로 Microsoft Defender 빠른 검사를 중단했습니다."
    elif result.status == "timeout":
        message = "Microsoft Defender 빠른 검사가 제한 시간을 초과했습니다. Windows 보안 앱에서 상태를 확인하세요."
    elif result.status != "completed":
        message = "Microsoft Defender 빠른 검사를 실행하지 못했습니다."
    elif result.return_code == 0:
        message = "Microsoft Defender 빠른 검사가 완료되었습니다. 상세 결과는 Windows 보안 앱에서 확인하세요."
    else:
        message = f"Microsoft Defender 빠른 검사가 코드 {result.return_code}로 종료되었습니다."
    return DefenderScanResult(
        result.return_code == 0 and result.status == "completed",
        result.status,
        result.return_code,
        result.output[-8_000:],
        time.monotonic() - started,
        message,
    )


def _zone_identifier_exists(path: str) -> bool:
    if os.name != "nt":
        return False
    try:
        with open(path + ":Zone.Identifier", "rb") as stream:
            return bool(stream.read(1))
    except OSError:
        return False


def read_authenticode_status(path: str) -> str:
    """Read a file's Authenticode status without PowerShell or registry writes.

    WinVerifyTrust is deliberately used only as a status query.  If the native
    API, file type, certificate chain or platform cannot be inspected, the UI
    reports ``확인 제한`` rather than treating the file as safe or malicious.
    """
    if os.name != "nt":
        return "지원되지 않음"
    try:
        if not os.path.isfile(path):
            return "확인 제한"

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class _WINTRUST_FILE_INFO(ctypes.Structure):
            _fields_ = [
                ("cbStruct", ctypes.c_uint32),
                ("pcwszFilePath", ctypes.c_wchar_p),
                ("hFile", ctypes.c_void_p),
                ("pgKnownSubject", ctypes.POINTER(_GUID)),
            ]

        class _WINTRUST_DATA(ctypes.Structure):
            _fields_ = [
                ("cbStruct", ctypes.c_uint32),
                ("pPolicyCallbackData", ctypes.c_void_p),
                ("pSIPClientData", ctypes.c_void_p),
                ("dwUIChoice", ctypes.c_uint32),
                ("fdwRevocationChecks", ctypes.c_uint32),
                ("dwUnionChoice", ctypes.c_uint32),
                ("pFile", ctypes.POINTER(_WINTRUST_FILE_INFO)),
                ("dwStateAction", ctypes.c_uint32),
                ("hWVTStateData", ctypes.c_void_p),
                ("pwszURLReference", ctypes.c_wchar_p),
                ("dwProvFlags", ctypes.c_uint32),
                ("dwUIContext", ctypes.c_uint32),
                ("pSignatureSettings", ctypes.c_void_p),
            ]

        action = _GUID(0x00AAC56B, 0xCD44, 0x11D0, (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
        file_info = _WINTRUST_FILE_INFO(
            ctypes.sizeof(_WINTRUST_FILE_INFO),
            os.path.abspath(path),
            None,
            None,
        )
        data = _WINTRUST_DATA(
            ctypes.sizeof(_WINTRUST_DATA),
            None,
            None,
            2,  # WTD_UI_NONE
            0,  # WTD_REVOKE_NONE: bounded local status query
            1,  # WTD_CHOICE_FILE
            ctypes.pointer(file_info),
            0,  # WTD_STATEACTION_IGNORE
            None,
            None,
            0x00000100,  # WTD_SAFER_FLAG
            0,
            None,
        )
        wintrust = ctypes.WinDLL("wintrust", use_last_error=True)
        verify = wintrust.WinVerifyTrust
        verify.argtypes = [ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.c_void_p]
        verify.restype = ctypes.c_long
        code = int(verify(None, ctypes.byref(action), ctypes.byref(data))) & 0xFFFFFFFF
        if code == 0:
            return "서명 유효"
        if code in {0x800B0100, 0x800B0101, 0x800B0108}:
            return "서명 없음"
        if code in {0x800B0109, 0x800B0111, 0x80096010, 0x800B010A}:
            return "서명 검증 실패"
        return f"확인 제한(0x{code:08X})"
    except Exception:
        return "확인 제한"


def read_quarantine_status(path: str) -> str:
    """Report only whether a path is inside a known Defender quarantine root.

    Defender's private quarantine store is not decoded or modified.  This
    keeps the check read-only and avoids exposing or corrupting vendor data.
    """
    try:
        target = os.path.normcase(os.path.abspath(path))
        program_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
        roots = (
            os.path.join(program_data, "Microsoft", "Windows Defender", "Quarantine"),
            os.path.join(program_data, "Microsoft", "Windows Defender Advanced Threat Protection", "Quarantine"),
        )
        for root in roots:
            root_abs = os.path.normcase(os.path.abspath(root))
            try:
                if os.path.commonpath((target, root_abs)) == root_abs:
                    return "Windows 보안 격리 저장소 경로"
            except ValueError:
                continue
        return "격리 표시 없음·Windows 보안에서 확인"
    except (OSError, ValueError):
        return "확인 제한"


def _hash_small_file(path: str, size: int) -> str:
    if size < 0 or size > SECURITY_SCAN_HASH_MAX_BYTES:
        return ""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return ""


def _security_roots(root_overrides: Mapping[str, str] | None = None) -> tuple[tuple[str, str], ...]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    candidates: list[tuple[str, str]] = []
    for name in SECURITY_SCAN_ROOT_NAMES:
        value = str((root_overrides or {}).get(name, home / name))
        candidates.append((name, value))
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    candidates.extend(
        [
            ("Temp", str((root_overrides or {}).get("Temp", tempfile.gettempdir()))),
            ("사용자 Startup", str((root_overrides or {}).get("사용자 Startup", Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup" if appdata else ""))),
            ("공용 Startup", str((root_overrides or {}).get("공용 Startup", Path(programdata) / "Microsoft/Windows/Start Menu/Programs/StartUp" if programdata else ""))),
        ]
    )
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, raw in candidates:
        if not raw:
            continue
        try:
            path = os.path.abspath(os.fspath(raw))
            if not os.path.isdir(path) or is_reparse_or_symlink(path):
                continue
            key = safe_realpath(path)
            if key in seen:
                continue
            seen.add(key)
            result.append((label, path))
        except OSError:
            continue
    return tuple(result)


def _finding_for_file(path: str, source: str, size: int) -> SecurityFinding | None:
    extension = Path(path).suffix.lower()
    if extension not in SECURITY_SCAN_SUSPICIOUS_EXTENSIONS:
        return None
    script_extensions = {".bat", ".cmd", ".com", ".hta", ".js", ".jse", ".ps1", ".scr", ".vbe", ".vbs", ".wsf"}
    severity = "warning" if extension in script_extensions or extension == ".lnk" else "observe"
    title = "스크립트·바로가기 실행 위험 검토" if severity == "warning" else "실행 파일 사용자 확인 필요"
    reason = f"{source}에서 {extension} 파일을 확인했습니다. 악성코드 확정 진단이 아니므로 출처와 서명을 직접 확인하세요."
    zone = _zone_identifier_exists(path)
    if zone:
        severity = "warning"
        reason += " 인터넷에서 내려받은 표시(Mark of the Web)가 함께 확인되었습니다."
    signature_status = read_authenticode_status(path) if extension in {".exe", ".dll", ".ocx", ".scr", ".sys", ".com"} else "해당 없음"
    quarantine_status = read_quarantine_status(path)
    if signature_status in {"서명 없음", "서명 검증 실패"}:
        reason += f" Authenticode: {signature_status}."
    return SecurityFinding(
        key="suspicious_extension",
        title=title,
        severity=severity,
        path=path,
        reason=reason,
        source=source,
        extension=extension,
        sha256=_hash_small_file(path, size),
        zone_identifier=zone,
        confidence="낮음·사용자 확인 필요",
        signature_status=signature_status,
        quarantine_status=quarantine_status,
    )


def _startup_findings() -> list[SecurityFinding]:
    findings: list[SecurityFinding] = []
    try:
        entries = collect_startup_entries()
    except Exception:
        return findings
    for entry in entries:
        if not entry.exists:
            findings.append(
                SecurityFinding(
                    key="startup_missing",
                    title="시작프로그램 끊어진 대상",
                    severity="warning",
                    path=entry.target_path,
                    reason=f"{entry.source}의 시작 항목 '{entry.name}'이 존재하지 않는 대상을 가리킵니다.",
                    source=entry.source,
                    confidence="보통",
                )
            )
    duplicate_targets: dict[str, int] = {}
    for entry in entries:
        key = entry.target_path.strip().lower()
        if key:
            duplicate_targets[key] = duplicate_targets.get(key, 0) + 1
    for target, count in duplicate_targets.items():
        if count > 1 and target:
            findings.append(
                SecurityFinding(
                    key="startup_duplicate",
                    title="중복 시작프로그램 대상",
                    severity="observe",
                    path=target,
                    reason=f"동일 실행 경로가 시작 항목 {count}개에서 반복됩니다. 필요 여부를 검토하세요.",
                    source="Startup 분석",
                    confidence="낮음·정보성",
                )
            )
    return findings


def _scan_security_files(
    cancel_token: threading.Event,
    progress_cb: SecurityProgressCB | None,
    root_overrides: Mapping[str, str] | None,
    started: float,
) -> tuple[list[SecurityFinding], int, int, bool]:
    findings: list[SecurityFinding] = []
    scanned = 0
    skipped = 0
    truncated = False
    roots = _security_roots(root_overrides)
    for root_index, (label, root) in enumerate(roots, start=1):
        for current, dirs, names in os.walk(root, followlinks=False):
            if cancel_token.is_set() or time.monotonic() - started >= SECURITY_SCAN_MAX_SECONDS or scanned >= SECURITY_SCAN_MAX_FILES:
                truncated = True
                break
            safe_dirs: list[str] = []
            for name in dirs:
                child = os.path.join(current, name)
                try:
                    if not is_reparse_or_symlink(child):
                        safe_dirs.append(name)
                except OSError:
                    skipped += 1
            dirs[:] = safe_dirs
            for name in names:
                if cancel_token.is_set() or time.monotonic() - started >= SECURITY_SCAN_MAX_SECONDS or scanned >= SECURITY_SCAN_MAX_FILES:
                    truncated = True
                    break
                path = os.path.join(current, name)
                try:
                    stat_result = stat_no_follow(path)
                    if is_reparse_or_symlink_stat(stat_result) or not stat.S_ISREG(stat_result.st_mode):
                        skipped += 1
                        continue
                    scanned += 1
                    finding = _finding_for_file(path, label, int(stat_result.st_size))
                    if finding is not None and len(findings) < SECURITY_SCAN_MAX_FINDINGS:
                        if "Startup" in label:
                            finding = SecurityFinding(
                                **{**finding.__dict__, "severity": "warning", "reason": finding.reason + " 시작프로그램 폴더에 있어 실행 시점을 추가 확인하세요."}
                            )
                        findings.append(finding)
                except Exception:
                    skipped += 1
            if progress_cb:
                ratio = min(scanned / max(1, SECURITY_SCAN_MAX_FILES), 0.95)
                progress_cb(ratio, f"{label} 보안 노출 항목 확인 중...", current)
        if truncated:
            break
        if progress_cb:
            progress_cb(min(0.95, root_index / max(1, len(roots))), f"{label} 보안 노출 확인 완료", root)
    return findings, scanned, skipped, truncated


def run_security_scan(
    cancel_token: threading.Event,
    progress_cb: SecurityProgressCB | None = None,
    *,
    root_overrides: Mapping[str, str] | None = None,
) -> SecurityScanResult:
    started = time.monotonic()
    providers = _query_windows_security_providers(cancel_token)
    if progress_cb:
        progress_cb(0.12, "백신·Windows 보안 공급자 상태 확인 완료", "Windows Security Center")
    findings, scanned, skipped, truncated = _scan_security_files(cancel_token, progress_cb, root_overrides, started)
    findings.extend(_startup_findings())
    findings.sort(key=lambda item: ({"warning": 0, "observe": 1, "info": 2}.get(item.severity, 3), item.path.lower()))
    findings = findings[:SECURITY_SCAN_MAX_FINDINGS]

    lines = [
        "🛡️ [보안 노출·백신 상태 점검] 읽기 전용 bounded 검사",
        "  - Windows Security Center/WinDefend 상태와 Downloads·Desktop·Temp·Startup의 실행 위험 표면을 확인했습니다.",
    ]
    if providers:
        lines.append("  - 보안 공급자 상태:")
        for provider in providers:
            enabled = "실행" if provider.enabled is True else "중지" if provider.enabled is False else "확인 불가"
            freshness = "최신 보고" if provider.up_to_date is True else "업데이트 확인 불가"
            code = f" / 코드 {provider.state_code}" if provider.state_code else ""
            lines.append(f"      · {provider.name}: {enabled} / {freshness} / {provider.detail}{code}")
    lines.append(f"  - 파일 검사: {scanned:,}개 / 접근 건너뜀 {skipped:,}개 / 검토 항목 {len(findings):,}개")
    signature_checked = sum(1 for item in findings if item.signature_status not in {"해당 없음", "지원되지 않음", "확인 제한"})
    signature_valid = sum(1 for item in findings if item.signature_status == "서명 유효")
    quarantine_checked = sum(1 for item in findings if item.quarantine_status not in {"확인 제한"})
    lines.append(
        f"  - Authenticode 서명 읽기: {signature_checked:,}개 확인 / 유효 {signature_valid:,}개 · "
        f"격리 표시 읽기: {quarantine_checked:,}개 (읽기 전용)"
    )
    for finding in findings[:12]:
        security_detail = f" / 서명 {finding.signature_status} / {finding.quarantine_status}"
        lines.append(f"      · [{finding.severity}] {finding.title}: {finding.path} — {finding.reason}{security_detail}")
    if truncated:
        lines.append("  - 시간·파일 수 제한에 도달해 일부 경로만 확인했습니다.")
    lines.extend(
        [
            "  - 이 결과는 악성코드 확정 진단이나 파일 삭제 승인이 아닙니다. 파일 내용은 전송하지 않고, 작은 의심 파일만 SHA-256을 로컬 계산합니다.",
            "  - [Defender 빠른 검사]는 별도 사용자 승인 후 Microsoft 공식 MpCmdRun.exe를 실행합니다.",
            "",
        ]
    )
    if progress_cb:
        progress_cb(1.0, "보안 노출·백신 상태 점검 완료", f"파일 {scanned:,}개 / 검토 {len(findings):,}개")
    provider_warning = any(item.enabled is False or item.source == "unsupported" for item in providers)
    final_state = "warn" if truncated or provider_warning or any(item.severity == "warning" for item in findings) else "done"
    return SecurityScanResult(
        providers=providers,
        findings=tuple(findings),
        scanned_files=scanned,
        skipped_files=skipped,
        elapsed_seconds=time.monotonic() - started,
        final_state=final_state,
        summary_lines=tuple(lines),
        signature_checked=signature_checked,
        signature_valid=signature_valid,
        quarantine_checked=quarantine_checked,
    )
