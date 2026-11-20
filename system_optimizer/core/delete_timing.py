from __future__ import annotations

import json
import os
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from system_optimizer.config import APP_DISPLAY_NAME, APP_VERSION, DELETE_TIMING_TOP_N
from system_optimizer.utils.paths import get_app_log_dir


@dataclass
class DeleteTimingEntry:
    stage: str
    elapsed_seconds: float
    item_index: int = 0
    item_total: int = 0
    category: str = ""
    path: str = ""
    status: str = ""
    detail: str = ""


class DeleteTimingProfiler:
    """Collect deletion-stage timings without affecting the deletion policy.

    The profiler is deliberately append-only and lightweight. It records major
    stage boundaries and candidate totals, then writes JSON + human-readable TXT
    reports into the normal Sunrise Cleaner log directory.
    """

    def __init__(self, total_candidates: int, mode: str) -> None:
        self.total_candidates = max(0, int(total_candidates))
        self.mode = str(mode)
        self.started_at = time.monotonic()
        self.entries: list[DeleteTimingEntry] = []
        self.stage_totals: dict[str, float] = defaultdict(float)
        self.report_json_path = ""
        self.report_text_path = ""

    def record(
        self,
        stage: str,
        elapsed_seconds: float,
        *,
        item_index: int = 0,
        item_total: int = 0,
        category: str = "",
        path: str = "",
        status: str = "",
        detail: str = "",
    ) -> None:
        elapsed = max(0.0, float(elapsed_seconds or 0.0))
        stage_name = str(stage or "unknown")
        self.stage_totals[stage_name] += elapsed
        self.entries.append(
            DeleteTimingEntry(
                stage=stage_name,
                elapsed_seconds=elapsed,
                item_index=max(0, int(item_index or 0)),
                item_total=max(0, int(item_total or 0)),
                category=str(category or ""),
                path=str(path or ""),
                status=str(status or ""),
                detail=str(detail or ""),
            )
        )

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, time.monotonic() - self.started_at)

    def _candidate_totals(self) -> list[dict[str, Any]]:
        grouped: dict[tuple[int, str, str], dict[str, Any]] = {}
        for entry in self.entries:
            if entry.item_index <= 0 or not entry.path:
                continue
            key = (entry.item_index, entry.category, entry.path)
            item = grouped.setdefault(
                key,
                {
                    "item_index": entry.item_index,
                    "item_total": entry.item_total,
                    "category": entry.category,
                    "path": entry.path,
                    "elapsed_seconds": 0.0,
                    "stages": defaultdict(float),
                    "status": "",
                },
            )
            item["elapsed_seconds"] += entry.elapsed_seconds
            item["stages"][entry.stage] += entry.elapsed_seconds
            if entry.status:
                item["status"] = entry.status
        results: list[dict[str, Any]] = []
        for item in grouped.values():
            item["stages"] = dict(sorted(item["stages"].items(), key=lambda pair: pair[1], reverse=True))
            results.append(item)
        results.sort(key=lambda value: float(value["elapsed_seconds"]), reverse=True)
        return results

    def build_payload(self) -> dict[str, Any]:
        candidate_totals = self._candidate_totals()
        elapsed = self.elapsed_seconds
        tracked = sum(max(0.0, value) for value in self.stage_totals.values())
        unattributed = max(0.0, elapsed - tracked)
        longest_entry = max(self.entries, key=lambda entry: entry.elapsed_seconds, default=None)
        return {
            "schema_version": "1.1",
            "app_name": APP_DISPLAY_NAME,
            "app_version": APP_VERSION,
            "mode": self.mode,
            "total_candidates": self.total_candidates,
            "elapsed_seconds": round(elapsed, 6),
            "tracked_seconds": round(tracked, 6),
            "unattributed_seconds": round(unattributed, 6),
            "longest_stage_entry": asdict(longest_entry) if longest_entry else None,
            "stage_totals": {
                name: round(seconds, 6)
                for name, seconds in sorted(self.stage_totals.items(), key=lambda pair: pair[1], reverse=True)
            },
            "slow_candidates": candidate_totals[: max(1, DELETE_TIMING_TOP_N)],
            "entries": [asdict(entry) for entry in self.entries],
        }

    def build_text(self) -> str:
        payload = self.build_payload()
        lines = [
            f"{APP_DISPLAY_NAME} v{APP_VERSION} 삭제 시간 분석 보고서",
            "=" * 72,
            f"모드: {self.mode}",
            f"후보 수: {self.total_candidates}",
            f"총 소요: {payload['elapsed_seconds']:.3f}초",
            f"계측 단계 합계: {payload['tracked_seconds']:.3f}초",
            f"미분류 간격: {payload['unattributed_seconds']:.3f}초",
            "",
            "[단계별 누적 시간]",
        ]
        for stage, seconds in payload["stage_totals"].items():
            pct = (seconds / max(0.000001, float(payload["elapsed_seconds"]))) * 100.0
            lines.append(f"- {stage}: {seconds:.3f}초 ({pct:.1f}%)")

        longest = payload.get("longest_stage_entry") or {}
        lines.extend(["", "[가장 긴 단일 구간]"])
        if longest:
            lines.append(
                f"- {float(longest.get('elapsed_seconds', 0.0)):.3f}초 | "
                f"{longest.get('stage') or '-'} | {longest.get('category') or '-'} | "
                f"{longest.get('path') or '-'}"
            )
        else:
            lines.append("- 기록 없음")

        lines.extend(["", f"[느린 후보 상위 {max(1, DELETE_TIMING_TOP_N)}개]"])
        slow = payload["slow_candidates"]
        if not slow:
            lines.append("- 기록 없음")
        for rank, item in enumerate(slow, start=1):
            lines.append(
                f"{rank}. {item['elapsed_seconds']:.3f}초 | {item.get('status') or '-'} | "
                f"{item.get('category') or '-'} | {item.get('path') or '-'}"
            )
            stage_text = ", ".join(
                f"{stage} {seconds:.3f}초" for stage, seconds in list(item.get("stages", {}).items())[:5]
            )
            if stage_text:
                lines.append(f"   단계: {stage_text}")

        lines.extend(
            [
                "",
                "[판단 기준]",
                "- service_stop/service_restart가 크면 Windows 서비스 응답 대기 병목입니다.",
                "- delete_cooperative가 크면 작은 파일이 매우 많은 폴더의 실제 삭제 I/O 병목입니다.",
                "- delete_fast가 크면 OS 고속 삭제 호출 자체가 오래 걸린 것입니다.",
                "- process_snapshot이 크면 실행 중 앱 목록 조회 병목입니다.",
                "- policy_check가 크면 보호경로/재파스/허용경로 검증 비용이 큰 것입니다.",
                "- special_operation이 크면 DNS/휴지통 Windows API 대기 병목입니다.",
                "- 미분류 간격이 크면 아직 계측되지 않은 UI/로그/운영체제 지연이 있다는 뜻입니다.",
            ]
        )
        return "\n".join(lines) + "\n"

    def write_reports(self) -> tuple[str, str]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        log_dir = get_app_log_dir()
        json_path = os.path.join(log_dir, f"delete_timing_{stamp}.json")
        text_path = os.path.join(log_dir, f"delete_timing_{stamp}.txt")
        payload = self.build_payload()
        with open(json_path, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
        with open(text_path, "w", encoding="utf-8") as stream:
            stream.write(self.build_text())
        self.report_json_path = json_path
        self.report_text_path = text_path
        return json_path, text_path
