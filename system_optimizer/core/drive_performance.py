from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import median
from pathlib import Path
from typing import Callable, Mapping

from system_optimizer.config import (
    PERFORMANCE_CHUNK_BYTES,
    PERFORMANCE_HISTORY_MAX_SNAPSHOTS,
    PERFORMANCE_MAX_SAMPLE_BYTES,
    PERFORMANCE_MIN_FREE_BYTES,
    PERFORMANCE_SAMPLE_BYTES,
    PERFORMANCE_TEST_TIMEOUT_SECONDS,
)
from system_optimizer.core.disk_health import normalize_drive, order_selected_drives
from system_optimizer.utils.filesystem import format_size, is_reparse_or_symlink
from system_optimizer.utils.paths import get_app_state_dir


PerformanceProgressCB = Callable[[float, str, str], None]


@dataclass(frozen=True)
class PerformanceSample:
    drive: str
    status: str
    sample_size_bytes: int
    write_mb_s: float
    read_mb_s: float
    write_seconds: float
    read_seconds: float
    classification: str
    comparison: str = ""
    detail: str = ""
    profile_name: str = "반복 안정성 프로필"
    iteration: int = 1
    iteration_count: int = 1


@dataclass(frozen=True)
class PerformanceProfileSummary:
    drive: str
    profile_name: str
    iterations: int
    completed_iterations: int
    sample_size_bytes_total: int
    write_median_mb_s: float
    read_median_mb_s: float
    write_min_mb_s: float
    write_max_mb_s: float
    read_min_mb_s: float
    read_max_mb_s: float
    stability_percent: float
    comparison: str = ""
    detail: str = ""


@dataclass(frozen=True)
class DrivePerformanceResult:
    drives: tuple[str, ...]
    samples: tuple[PerformanceSample, ...]
    elapsed_seconds: float
    final_state: str
    summary_lines: tuple[str, ...]
    profiles: tuple[PerformanceProfileSummary, ...] = ()


def _root_for_drive(drive: str, root_overrides: Mapping[str, str] | None) -> str:
    normalized = normalize_drive(drive)
    if root_overrides:
        for key, value in root_overrides.items():
            if normalize_drive(str(key)) == normalized or str(key).strip() == drive:
                return os.path.abspath(os.fspath(value))
    if os.name == "nt":
        return normalized + "\\"
    return os.getcwd()


def _history_path() -> str:
    return os.path.join(get_app_state_dir(), "drive_performance_history.json")


def _load_history() -> list[dict[str, object]]:
    try:
        with open(_history_path(), "r", encoding="utf-8") as stream:
            value = json.load(stream)
        return value if isinstance(value, list) else []
    except (OSError, ValueError, TypeError):
        return []


def _save_history(samples: list[PerformanceSample]) -> None:
    if not samples:
        return
    existing = _load_history()
    timestamp = datetime.now(timezone.utc).isoformat()
    for sample in samples:
        existing.append(
            {
                "timestamp": timestamp,
                "drive": sample.drive,
                "status": sample.status,
                "sample_size_bytes": sample.sample_size_bytes,
                "write_mb_s": round(sample.write_mb_s, 3),
                "read_mb_s": round(sample.read_mb_s, 3),
                "classification": sample.classification,
                "profile_name": sample.profile_name,
                "iteration": sample.iteration,
                "iteration_count": sample.iteration_count,
            }
        )
    temp_path = ""
    try:
        os.makedirs(os.path.dirname(_history_path()), exist_ok=True)
        temp_path = _history_path() + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as stream:
            json.dump(existing[-PERFORMANCE_HISTORY_MAX_SNAPSHOTS:], stream, ensure_ascii=False, indent=2)
        os.replace(temp_path, _history_path())
    except OSError:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass


def _comparison(drive: str, write_speed: float, read_speed: float, history: list[dict[str, object]]) -> str:
    previous = next(
        (
            item
            for item in reversed(history)
            if str(item.get("drive", "")).lower() == drive.lower() and item.get("status") == "completed"
        ),
        None,
    )
    if not previous:
        return "이전 측정 기록 없음"
    try:
        old_write = float(previous.get("write_mb_s", 0.0) or 0.0)
        old_read = float(previous.get("read_mb_s", 0.0) or 0.0)
    except (TypeError, ValueError):
        return "이전 측정값 비교 불가"
    if old_write <= 0 or old_read <= 0:
        return "이전 측정값 비교 불가"
    write_delta = (write_speed - old_write) / old_write * 100.0
    read_delta = (read_speed - old_read) / old_read * 100.0
    return f"이전 대비 쓰기 {write_delta:+.1f}% / 읽기 {read_delta:+.1f}%"


def _speed_classification(write_speed: float, read_speed: float) -> str:
    if write_speed < 20.0 or read_speed < 50.0:
        return "낮은 샘플 속도·추가 점검 권장"
    return "측정 완료·환경 비교용"


def _write_and_read_sample(
    root: str,
    drive: str,
    cancel_token: threading.Event,
    sample_bytes: int,
    deadline: float,
    progress_cb: PerformanceProgressCB | None,
    progress_start: float,
    progress_width: float,
) -> PerformanceSample:
    if not os.path.isdir(root) or is_reparse_or_symlink(root):
        return PerformanceSample(drive, "skipped", 0, 0.0, 0.0, 0.0, 0.0, "검사 불가", detail="대상 드라이브 루트를 확인하지 못했습니다.")
    try:
        usage = shutil.disk_usage(root)
    except OSError as exc:
        return PerformanceSample(drive, "failed", 0, 0.0, 0.0, 0.0, 0.0, "검사 실패", detail=f"디스크 용량 조회 실패: {exc}")
    required_free = max(PERFORMANCE_MIN_FREE_BYTES, sample_bytes * 2 + PERFORMANCE_CHUNK_BYTES)
    if int(usage.free) < required_free:
        return PerformanceSample(drive, "insufficient_space", 0, 0.0, 0.0, 0.0, 0.0, "공간 부족", detail=f"안전 여유 {format_size(required_free)} 미만")

    temp_path = ""
    write_seconds = read_seconds = 0.0
    pattern = bytes((index % 251 for index in range(PERFORMANCE_CHUNK_BYTES)))
    try:
        fd, temp_path = tempfile.mkstemp(prefix=".sunrise-performance-", suffix=".tmp", dir=root)
        os.close(fd)
        written = 0
        started = time.monotonic()
        with open(temp_path, "wb", buffering=0) as stream:
            while written < sample_bytes:
                if cancel_token.is_set():
                    return PerformanceSample(drive, "cancelled", written, 0.0, 0.0, 0.0, 0.0, "사용자 취소", detail="성능 샘플 검사를 중단했습니다.")
                if time.monotonic() >= deadline:
                    return PerformanceSample(drive, "timeout", written, 0.0, 0.0, 0.0, 0.0, "시간 초과", detail="드라이브 성능 샘플 검사 제한시간 초과")
                chunk = pattern[: min(len(pattern), sample_bytes - written)]
                stream.write(chunk)
                written += len(chunk)
                if progress_cb:
                    progress_cb(progress_start + progress_width * 0.45 * written / max(1, sample_bytes), f"{drive} 임시 샘플 쓰기 중...", f"{written:,}/{sample_bytes:,} bytes")
            stream.flush()
            os.fsync(stream.fileno())
        write_seconds = max(time.monotonic() - started, 0.000001)

        read_bytes = 0
        started = time.monotonic()
        with open(temp_path, "rb", buffering=0) as stream:
            while True:
                if cancel_token.is_set():
                    return PerformanceSample(drive, "cancelled", written, 0.0, 0.0, write_seconds, 0.0, "사용자 취소", detail="성능 샘플 검사를 중단했습니다.")
                if time.monotonic() >= deadline:
                    return PerformanceSample(drive, "timeout", written, 0.0, 0.0, write_seconds, 0.0, "시간 초과", detail="드라이브 성능 샘플 검사 제한시간 초과")
                chunk = stream.read(PERFORMANCE_CHUNK_BYTES)
                if not chunk:
                    break
                read_bytes += len(chunk)
                if progress_cb:
                    progress_cb(progress_start + progress_width * (0.45 + 0.45 * read_bytes / max(1, sample_bytes)), f"{drive} 임시 샘플 읽기 중...", f"{read_bytes:,}/{sample_bytes:,} bytes")
        read_seconds = max(time.monotonic() - started, 0.000001)
        write_speed = sample_bytes / (1024 * 1024) / write_seconds
        read_speed = read_bytes / (1024 * 1024) / read_seconds
        return PerformanceSample(
            drive,
            "completed",
            sample_bytes,
            write_speed,
            read_speed,
            write_seconds,
            read_seconds,
            _speed_classification(write_speed, read_speed),
            detail="임시 샘플은 검사 직후 삭제되었습니다.",
        )
    except (OSError, PermissionError) as exc:
        return PerformanceSample(drive, "failed", 0, 0.0, 0.0, write_seconds, read_seconds, "검사 실패", detail=str(exc))
    finally:
        if temp_path:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass


def run_drive_performance_test(
    selected_drives: tuple[str, ...],
    cancel_token: threading.Event,
    progress_cb: PerformanceProgressCB | None = None,
    *,
    root_overrides: Mapping[str, str] | None = None,
    sample_bytes: int = PERFORMANCE_SAMPLE_BYTES,
    profile_name: str = "반복 안정성 프로필",
    repeat_count: int = 3,
) -> DrivePerformanceResult:
    """Run a bounded repeated temporary-file profile, never a stress test.

    ``sample_bytes`` is a total budget per drive.  It is divided across at
    most three iterations (with a 1 MiB minimum iteration), so the feature
    remains bounded even when the user selects multiple drives.
    """
    started = time.monotonic()
    system_drive = normalize_drive(os.environ.get("SystemDrive", "C:"))
    drives = order_selected_drives(selected_drives, system_drive)
    sample_budget = max(1 * 1024 * 1024, min(int(sample_bytes or PERFORMANCE_SAMPLE_BYTES), PERFORMANCE_MAX_SAMPLE_BYTES))
    requested_iterations = max(1, min(int(repeat_count or 3), 3))
    iterations = min(requested_iterations, max(1, sample_budget // (1 * 1024 * 1024)))
    per_iteration_bytes = max(1 * 1024 * 1024, sample_budget // max(1, iterations))
    history = _load_history()
    samples: list[PerformanceSample] = []
    profiles: list[PerformanceProfileSummary] = []
    per_width = 1.0 / max(1, len(drives))
    for index, drive in enumerate(drives):
        if cancel_token.is_set():
            samples.append(PerformanceSample(drive, "cancelled", 0, 0.0, 0.0, 0.0, 0.0, "사용자 취소", profile_name=profile_name, iteration=1, iteration_count=iterations))
            continue
        root = _root_for_drive(drive, root_overrides)
        if progress_cb:
            progress_cb(index * per_width, f"{drive} 드라이브 성능 샘플 준비 중...", root)
        drive_samples: list[PerformanceSample] = []
        for iteration in range(1, iterations + 1):
            if cancel_token.is_set():
                sample = PerformanceSample(drive, "cancelled", 0, 0.0, 0.0, 0.0, 0.0, "사용자 취소", profile_name=profile_name, iteration=iteration, iteration_count=iterations)
            else:
                iteration_width = per_width / max(1, iterations)
                sample = _write_and_read_sample(
                    root,
                    drive,
                    cancel_token,
                    per_iteration_bytes,
                    time.monotonic() + PERFORMANCE_TEST_TIMEOUT_SECONDS,
                    progress_cb,
                    index * per_width + (iteration - 1) * iteration_width,
                    iteration_width,
                )
                sample = PerformanceSample(
                    **{
                        **sample.__dict__,
                        "profile_name": profile_name,
                        "iteration": iteration,
                        "iteration_count": iterations,
                    }
                )
            drive_samples.append(sample)
            if sample.status != "completed" and cancel_token.is_set():
                break
        completed = [sample for sample in drive_samples if sample.status == "completed"]
        if completed:
            write_values = [sample.write_mb_s for sample in completed]
            read_values = [sample.read_mb_s for sample in completed]
            write_median = float(median(write_values))
            read_median = float(median(read_values))
            comparison = _comparison(drive, write_median, read_median, history)
            stability_values = [
                max(0.0, 100.0 - abs(value - write_median) / max(write_median, 0.001) * 100.0)
                for value in write_values
            ] + [
                max(0.0, 100.0 - abs(value - read_median) / max(read_median, 0.001) * 100.0)
                for value in read_values
            ]
            profile = PerformanceProfileSummary(
                drive=drive,
                profile_name=profile_name,
                iterations=iterations,
                completed_iterations=len(completed),
                sample_size_bytes_total=sum(sample.sample_size_bytes for sample in completed),
                write_median_mb_s=write_median,
                read_median_mb_s=read_median,
                write_min_mb_s=min(write_values),
                write_max_mb_s=max(write_values),
                read_min_mb_s=min(read_values),
                read_max_mb_s=max(read_values),
                stability_percent=float(median(stability_values)) if stability_values else 0.0,
                comparison=comparison,
                detail="반복 측정의 중앙값과 범위를 사용한 환경 비교용 프로필",
            )
            profiles.append(profile)
            drive_samples = [
                PerformanceSample(**{**sample.__dict__, "comparison": comparison}) for sample in drive_samples
            ]
        samples.extend(drive_samples)
        if progress_cb:
            progress_cb((index + 1) * per_width, f"{drive} 드라이브 성능 프로필 완료", f"반복 {len(drive_samples)}/{iterations}")
    _save_history(samples)

    lines = [
        "⚡ [드라이브 성능 반복 프로필] 사용자 승인·비파괴 bounded 측정",
        f"  - 드라이브별 총 {format_size(sample_budget)} 이내를 {iterations}회 반복해 쓰기·읽기 후 각 임시 파일을 즉시 삭제했습니다.",
        "  - 중앙값·최소·최대·안정성 지표를 저장해 다음 실행과 비교할 수 있습니다.",
        "  - 전체 용량 스트레스 테스트, 불량 확정, 조각모음·최적화·복구 작업은 수행하지 않습니다.",
    ]
    for profile in profiles:
        lines.append(
            f"  - {profile.drive}: {profile.profile_name} {profile.completed_iterations}/{profile.iterations}회 / "
            f"쓰기 중앙값 {profile.write_median_mb_s:.1f} MB/s "
            f"({profile.write_min_mb_s:.1f}~{profile.write_max_mb_s:.1f}) / "
            f"읽기 중앙값 {profile.read_median_mb_s:.1f} MB/s "
            f"({profile.read_min_mb_s:.1f}~{profile.read_max_mb_s:.1f}) / "
            f"안정성 {profile.stability_percent:.1f}% / {profile.comparison}"
        )
    for sample in samples:
        if sample.status != "completed":
            lines.append(f"  - {sample.drive} 반복 {sample.iteration}: {sample.status} / {sample.classification} / {sample.detail}")
    if not profiles:
        for sample in samples:
            if sample.status == "completed":
                lines.append(
                    f"  - {sample.drive}: 쓰기 {sample.write_mb_s:.1f} MB/s / 읽기 {sample.read_mb_s:.1f} MB/s / "
                    f"{sample.classification} / {sample.comparison}"
                )
    lines.extend(
        [
            "  - 결과는 인터페이스·백그라운드 작업·암호화·파일시스템 상태의 영향을 받는 참고값입니다. 건강 판정은 저장장치 진단 결과와 함께 해석하세요.",
            "",
        ]
    )
    if progress_cb:
        progress_cb(1.0, "드라이브 성능 샘플 검사 완료", f"샘플 {len(samples)}개")
    final_state = "warn" if any(sample.status != "completed" or "낮은" in sample.classification for sample in samples) else "done"
    return DrivePerformanceResult(tuple(drives), tuple(samples), time.monotonic() - started, final_state, tuple(lines), tuple(profiles))
