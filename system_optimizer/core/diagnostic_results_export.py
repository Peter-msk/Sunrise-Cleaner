from __future__ import annotations

"""Read-only normalization/export for security/system/storage diagnostics."""

import csv
import dataclasses
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from system_optimizer.core.diagnostic_models import SystemDiagnosticResult
from system_optimizer.core.security_scan import SecurityScanResult
from system_optimizer.core.storage_models import StorageDiagnosticsResult


@dataclass(frozen=True)
class DiagnosticResultRow:
    category: str
    item_type: str
    status: str
    title: str
    summary: str
    detail: str = ""
    target: str = ""
    source: str = ""
    confidence: str = ""

    def searchable_text(self) -> str:
        return " ".join((
            self.category, self.item_type, self.status, self.title,
            self.summary, self.detail, self.target, self.source, self.confidence,
        )).casefold()


def _text(value: Any) -> str:
    return "" if value is None else str(value)

_STATUS_LABELS = {
    "normal": "정상", "warning": "주의", "warn": "주의", "observe": "관찰",
    "unknown": "확인 제한", "unsupported": "지원 안 함", "requires_admin": "관리자 필요", "permission_denied": "현재 권한으로 제한",
    "failed": "실패", "timeout": "시간 초과", "cancelled": "취소", "done": "완료",
    "low": "낮음", "medium": "중간", "high": "높음", "critical": "심각", "immediate": "즉시",
}


def _status_label(value: Any) -> str:
    text = _text(value).strip()
    return _STATUS_LABELS.get(text.casefold(), text)


def collect_diagnostic_rows(
    *,
    security_scan: SecurityScanResult | None = None,
    system_diagnostics: SystemDiagnosticResult | None = None,
    storage_diagnostics: StorageDiagnosticsResult | None = None,
) -> tuple[DiagnosticResultRow, ...]:
    rows: list[DiagnosticResultRow] = []

    if security_scan is not None:
        for provider in security_scan.providers:
            if provider.enabled is False or provider.up_to_date is False:
                status = "주의"
            elif provider.enabled is True and provider.up_to_date is not False:
                status = "정상"
            else:
                status = "관찰"
            state_parts = []
            if provider.enabled is not None:
                state_parts.append("보호 활성" if provider.enabled else "보호 비활성")
            if provider.up_to_date is not None:
                state_parts.append("최신" if provider.up_to_date else "업데이트 필요")
            if provider.state_code:
                state_parts.append(f"상태코드 {provider.state_code}")
            rows.append(DiagnosticResultRow(
                "보안 노출", "보안 공급자", status, provider.name,
                " / ".join(state_parts) or provider.detail,
                provider.detail, source=provider.source,
            ))
        for finding in security_scan.findings:
            rows.append(DiagnosticResultRow(
                "보안 노출", "검토 파일", finding.severity or "관찰", finding.title,
                finding.reason,
                f"서명: {finding.signature_status} / 격리: {finding.quarantine_status}",
                target=finding.path,
                source=finding.source,
                confidence=finding.confidence,
            ))

    if system_diagnostics is not None:
        for check in system_diagnostics.checks:
            rows.append(DiagnosticResultRow(
                "Windows 시스템", "진단 항목", _status_label(check.status), check.title,
                check.summary,
                check.detail,
                source=check.key,
            ))
        for card in system_diagnostics.cards:
            rows.append(DiagnosticResultRow(
                "Windows 시스템", "문제 카드", card.severity, card.title,
                card.evidence,
                card.recommendation,
                confidence=card.confidence,
            ))

    if storage_diagnostics is not None:
        assessment = storage_diagnostics.assessment
        rows.append(DiagnosticResultRow(
            "저장장치", "종합 평가", assessment.grade, assessment.title,
            " / ".join(assessment.reasons) or assessment.coverage_summary,
            assessment.coverage_summary,
            target=", ".join(storage_diagnostics.drives),
            confidence=assessment.confidence,
        ))
        for volume in storage_diagnostics.volumes:
            rows.append(DiagnosticResultRow(
                "저장장치", "볼륨", _status_label(volume.space_status), volume.drive,
                volume.space_reason or f"사용률 {volume.used_percent:.1f}%",
                f"파일시스템 {volume.file_system} / 여유 {volume.free_bytes} / 전체 {volume.total_bytes}",
                target=volume.drive,
            ))
        for disk in storage_diagnostics.physical_disks:
            rows.append(DiagnosticResultRow(
                "저장장치", "물리 디스크", _status_label(disk.health_status or "unknown"),
                disk.friendly_name or disk.model or disk.device_id,
                f"상태 {disk.health_status} / 동작 {disk.operational_status}",
                f"미디어 {disk.media_type} / 버스 {disk.bus_type} / 펌웨어 {disk.firmware_version}",
                target=", ".join(disk.volumes),
                source=disk.stable_id,
            ))
        for event in storage_diagnostics.events.records:
            rows.append(DiagnosticResultRow(
                "저장장치", "이벤트", _status_label(event.risk or str(event.level)),
                f"{event.provider} · ID {event.event_id}",
                event.meaning or event.detail,
                event.detail,
                target=event.related_target,
                source=event.time_created,
            ))
        for check in storage_diagnostics.chkdsk_results:
            rows.append(DiagnosticResultRow(
                "저장장치", "파일시스템", _status_label(getattr(check, "status", "unknown")),
                _text(getattr(check, "drive", "CHKDSK")),
                _text(getattr(check, "summary", "")),
                _text(getattr(check, "detail", "")),
                target=_text(getattr(check, "drive", "")),
            ))
        for fragment in storage_diagnostics.fragmentation:
            percent = "" if fragment.fragmented_percent is None else f" / 조각화 {fragment.fragmented_percent:.1f}%"
            rows.append(DiagnosticResultRow(
                "저장장치", "조각화", _status_label(fragment.status), fragment.drive,
                fragment.summary + percent,
                fragment.detail,
                target=fragment.drive,
            ))
        for notice in storage_diagnostics.provider_notices:
            rows.append(DiagnosticResultRow(
                "저장장치", "공급자 알림", "관찰", "진단 공급자 알림", notice,
            ))
    return tuple(rows)


CSV_FIELDS = (
    "category", "item_type", "status", "title", "summary", "detail",
    "target", "source", "confidence",
)


def export_diagnostic_results_csv(output_path: str | os.PathLike[str], rows: Iterable[DiagnosticResultRow]) -> Path:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.unlink(missing_ok=True)
    try:
        with temp.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow(dataclasses.asdict(row))
        os.replace(temp, target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def export_diagnostic_results_json(output_path: str | os.PathLike[str], rows: Iterable[DiagnosticResultRow]) -> Path:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.unlink(missing_ok=True)
    try:
        payload = [dataclasses.asdict(row) for row in rows]
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, target)
        return target
    finally:
        temp.unlink(missing_ok=True)
