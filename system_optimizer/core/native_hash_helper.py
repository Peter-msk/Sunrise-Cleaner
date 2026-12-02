from __future__ import annotations

import os
import math
import queue
import threading
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence


ProgressCB = Callable[[float, str], None]
_MAX_RECORDS = 75_000
_MAX_PATH_BYTES = 1_048_576


@dataclass(frozen=True)
class NativeDuplicateGroup:
    sha256: str
    size_each: int
    paths: tuple[str, ...]


@dataclass(frozen=True)
class NativeHashResult:
    groups: tuple[NativeDuplicateGroup, ...]
    hashed_partial: int
    hashed_full: int
    truncated: bool
    cancelled: bool


def _helper_path() -> Path | None:
    if os.name != "nt":
        return None
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = Path(getattr(sys, "_MEIPASS")) / "native" / "SunriseCleanerHash.exe"
    else:
        project_root = Path(__file__).resolve().parents[2]
        candidate = project_root / "native" / "rust_hash_helper" / "target" / "x86_64-pc-windows-msvc" / "release" / "SunriseCleanerHash.exe"
    return candidate if candidate.is_file() else None


def run_native_duplicate_hash(
    by_size: Mapping[int, Sequence[object]],
    *,
    cancel_token,
    progress_cb: ProgressCB | None,
    started: float,
    max_seconds: float,
    max_duplicate_groups: int,
) -> NativeHashResult | None:
    """Use the optional Windows Rust helper; return None to request Python fallback."""
    helper = _helper_path()
    if helper is None:
        return None
    if cancel_token.is_set():
        return NativeHashResult((), 0, 0, True, True)
    if time.monotonic() - started >= max_seconds:
        return NativeHashResult((), 0, 0, True, False)

    deadline = started + max_seconds

    def stopped_before_spawn() -> NativeHashResult | None:
        if cancel_token.is_set() or time.monotonic() >= deadline:
            return NativeHashResult((), 0, 0, True, bool(cancel_token.is_set()))
        return None

    # Count eligible records before allocating path storage or opening a payload.
    # Keep only references to eligible groups; do not duplicate the file inventory.
    candidate_groups: list[tuple[int, Sequence[object]]] = []
    total_files = 0
    if max_duplicate_groups < 1:
        return None
    for size, items in by_size.items():
        early = stopped_before_spawn()
        if early is not None:
            return early
        count = len(items)
        if count < 2:
            continue
        total_files += count
        if total_files > _MAX_RECORDS:
            return None
        candidate_groups.append((size, items))
    if not total_files:
        return NativeHashResult((), 0, 0, False, False)
    candidate_groups.sort(key=lambda pair: pair[0], reverse=True)
    allowed: set[tuple[int, str]] = set()
    groups: dict[tuple[int, str], list[str]] = {}
    partial_done = 0
    completed_members = 0
    full_done = 0
    ended = False
    rust_truncated = False
    stopped = False
    pending_group: tuple[int, str, int, list[str]] | None = None
    reported_ratio = 0.94
    process: subprocess.Popen[str] | None = None
    reader: threading.Thread | None = None
    reader_stop = threading.Event()
    messages: queue.Queue[str | BaseException | None] = queue.Queue(maxsize=256)

    try:
        with tempfile.TemporaryFile(mode="w+t", encoding="ascii", newline="\n") as payload:
            payload.write(f"SC_HASH_HELPER\t1\t{int(max_duplicate_groups)}\t{total_files}\n")
            for size, items in candidate_groups:
                size = int(size)
                if not 0 <= size <= (1 << 64) - 1:
                    return None
                for item in items:
                    early = stopped_before_spawn()
                    if early is not None:
                        return early
                    path = str(getattr(item, "path", "") or "")
                    if not path:
                        return None
                    encoded = path.encode("utf-8", errors="strict")
                    if len(encoded) > _MAX_PATH_BYTES:
                        return None
                    key = (size, path)
                    if key in allowed:
                        # Overlapping roots: keep legacy Python fallback rather
                        # than accepting a self-match from native output.
                        return None
                    allowed.add(key)
                    if len(allowed) > total_files:
                        return None
                    payload.write(f"{size}\t{encoded.hex()}\n")
            if len(allowed) != total_files:
                return None
            payload.flush()
            payload.seek(0)
            early = stopped_before_spawn()
            if early is not None:
                return early

            process = subprocess.Popen(
                [str(helper)],
                stdin=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="ascii",
                errors="strict",
                bufsize=1,
                creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0),
            )
            assert process.stdout is not None
            # Pipe reads may block on a slow disk or a stalled native process.
            # Keep deadline/cancellation on the calling worker, not the reader.
            reader = threading.Thread(
                target=_read_helper_output,
                args=(process.stdout, messages, reader_stop),
                name="sunrise-hash-output", daemon=True,
            )
            reader.start()
            while True:
                if cancel_token.is_set() or time.monotonic() >= deadline:
                    stopped = True
                    break
                try:
                    line = messages.get(timeout=min(0.05, max(0.001, deadline - time.monotonic())))
                except queue.Empty:
                    continue
                if line is None:
                    break
                if isinstance(line, BaseException):
                    return None
                fields = line.rstrip("\r\n").split("\t")
                if not fields:
                    continue
                if ended:
                    return None
                if fields[0] == "P" and len(fields) == 5:
                    phase = fields[1]
                    done = int(fields[2])
                    total = int(fields[3])
                    current = float(fields[4])
                    if total != total_files or not 0 <= done <= total or not math.isfinite(current) or not 0.0 <= current <= 1.0:
                        return None
                    if phase == "input":
                        ratio = 0.94 + 0.01 * min(1.0, done / total)
                        label = f"중복 후보 준비 · {done:,}/{total_files:,}개"
                    elif phase == "partial":
                        partial_done = max(partial_done, done)
                        ratio = 0.95 + 0.02 * min(1.0, done / total)
                        label = f"중복 후보 확인 · 부분 해시 {done:,}/{total_files:,}"
                    elif phase == "full":
                        full_done = max(full_done, done)
                        # A full hash attempt requires a partial hash attempt.
                        # Coalesced progress may omit the latest partial count.
                        partial_done = max(partial_done, full_done)
                        ratio = 0.97 + 0.02 * min(1.0, (done + current) / total)
                        label = f"중복 정밀 확인 · 전체 SHA-256 {done:,}/{total_files:,}"
                    else:
                        return None
                    if progress_cb:
                        reported_ratio = max(reported_ratio, ratio)
                        progress_cb(reported_ratio, label)
                elif fields[0] == "B" and len(fields) == 4:
                    if pending_group is not None:
                        return None
                    size = int(fields[1])
                    digest = fields[2].lower()
                    count = int(fields[3])
                    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                        return None
                    if not 2 <= count <= total_files or len(groups) >= max_duplicate_groups or (size, digest) in groups:
                        return None
                    pending_group = (size, digest, count, [])
                elif fields[0] == "M" and len(fields) == 2:
                    if pending_group is None:
                        return None
                    size, digest, count, paths = pending_group
                    path = bytes.fromhex(fields[1]).decode("utf-8")
                    key = (size, path)
                    if key not in allowed or len(paths) >= count:
                        return None
                    allowed.remove(key)
                    paths.append(path)
                elif fields[0] == "E" and len(fields) == 1:
                    if pending_group is None:
                        return None
                    size, digest, count, paths = pending_group
                    if len(paths) != count or completed_members + count > full_done:
                        return None
                    completed_members += count
                    groups[(size, digest)] = paths
                    pending_group = None
                elif fields[0] == "END" and len(fields) == 4:
                    if pending_group is not None:
                        return None
                    end_partial = int(fields[1])
                    end_full = int(fields[2])
                    if (
                        end_partial < partial_done
                        or end_full < full_done
                        or end_partial > total_files
                        or end_full > end_partial
                        or completed_members > end_full
                        or (fields[3] == "0" and end_partial != total_files)
                        or fields[3] not in {"0", "1"}
                    ):
                        return None
                    partial_done = end_partial
                    full_done = end_full
                    rust_truncated = fields[3] == "1"
                    ended = True
                    # Require EOF after END; trailing output is a protocol error.
                elif fields[0] == "ERR":
                    return None
                else:
                    return None

                if cancel_token.is_set():
                    stopped = True
                    break
                if time.monotonic() >= deadline:
                    stopped = True
                    break

            # EOF does not guarantee process exit. Keep cancellation and the
            # analysis deadline active during the bounded exit grace period.
            exit_deadline = min(deadline, time.monotonic() + 2.0)
            while not stopped and process.poll() is None:
                if cancel_token.is_set() or time.monotonic() >= deadline:
                    stopped = True
                    break
                remaining = exit_deadline - time.monotonic()
                if remaining <= 0:
                    if time.monotonic() >= deadline:
                        stopped = True
                        break
                    return None
                try:
                    process.wait(timeout=min(0.05, remaining))
                except subprocess.TimeoutExpired:
                    continue
            if stopped:
                _stop_process(process)
            return_code = process.returncode

        if not stopped and (not ended or return_code != 0):
            return None
        result_groups = tuple(
            NativeDuplicateGroup(digest, size, tuple(paths))
            for (size, digest), paths in groups.items()
            if len(paths) >= 2
        )
        return NativeHashResult(
            groups=result_groups,
            hashed_partial=partial_done,
            hashed_full=full_done,
            truncated=bool(stopped or rust_truncated),
            cancelled=bool(cancel_token.is_set()),
        )
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        return None
    finally:
        reader_stop.set()
        if process is not None:
            _stop_process(process)
        if reader is not None:
            reader.join(timeout=1.0)
        if process is not None and process.stdout is not None and (reader is None or not reader.is_alive()):
            process.stdout.close()


def _read_helper_output(stream, messages, stop: threading.Event) -> None:
    def send(value) -> bool:
        while not stop.is_set():
            try:
                messages.put(value, timeout=0.05)
                return True
            except queue.Full:
                pass
        return False

    try:
        while not stop.is_set():
            line = stream.readline(2_097_200)
            if not line:
                send(None)
                return
            if not line.endswith("\n"):
                send(ValueError("invalid or oversized helper record"))
                return
            if not send(line):
                return
    except (OSError, UnicodeError, ValueError) as error:
        send(error)


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        try:
            process.terminate()
            process.wait(timeout=0.5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
                process.wait(timeout=0.5)
            except (OSError, subprocess.TimeoutExpired):
                pass

