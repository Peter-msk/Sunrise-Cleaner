from __future__ import annotations

import os
import shutil
import threading
import time
from typing import Callable, Optional, Tuple

from system_optimizer.config import (
    DELETE_CANDIDATE_MAX_SECONDS,
    DELETE_COOPERATIVE_ALL_DIRECTORIES,
    DELETE_COOPERATIVE_ALWAYS_FOR_CONTENTS,
    DELETE_COOPERATIVE_THRESHOLD_BYTES,
    DELETE_FAST_PATH_ENABLED,
    DELETE_FAST_PATH_FALLBACK_ENABLED,
    DELETE_HEARTBEAT_SECONDS,
    DELETE_INTERNAL_PROGRESS_EVERY_ITEMS,
)
from system_optimizer.core.path_safety import TargetIdentity, identity_matches
from system_optimizer.utils.filesystem import (
    is_reparse_or_symlink,
    is_reparse_stat,
    long_path,
    safe_exists,
)

HeartbeatCB = Callable[[str], None]
StageCB = Callable[[str, float, str], None]

def _chmod_retry(func, path, exc_info) -> None:
    try:
        os.chmod(path, 0o666)
        func(path)
    except Exception:
        raise


def _remove_file(path: str) -> bool:
    target = long_path(path)
    try:
        os.chmod(target, 0o666)
    except Exception:
        pass
    try:
        os.remove(target)
        return True
    except FileNotFoundError:
        return True
    except PermissionError:
        try:
            os.chmod(target, 0o666)
            os.remove(target)
            return True
        except Exception:
            return False
    except Exception:
        return False


def _remove_empty_dir(path: str) -> bool:
    target = long_path(path)
    try:
        os.rmdir(target)
        return True
    except FileNotFoundError:
        return True
    except PermissionError:
        try:
            os.chmod(target, 0o777)
            os.rmdir(target)
            return True
        except Exception:
            return False
    except Exception:
        return False


def _delete_tree_fast(
    path: str,
    cancel_token: Optional[threading.Event],
    *,
    delete_root: bool,
    heartbeat_cb: Optional[HeartbeatCB] = None,
) -> tuple[bool, int, int, str]:
    """Use the OS/Python optimized remover for small trees only."""
    if cancel_token and cancel_token.is_set():
        return False, 0, 0, "사용자 중지 요청"

    removed = 0
    failed = 0
    started = time.monotonic()
    last_heartbeat = started

    def maybe_heartbeat(label: str) -> None:
        nonlocal last_heartbeat
        if not heartbeat_cb:
            return
        now = time.monotonic()
        if now - last_heartbeat >= DELETE_HEARTBEAT_SECONDS:
            heartbeat_cb(
                f"{label} | 소형 폴더 고속 정리 중: 처리 {removed + failed}개 / "
                f"삭제 {removed}개 / 실패 {failed}개 / {now - started:.1f}초"
            )
            last_heartbeat = now

    try:
        if delete_root:
            # This path is reserved for small directories. Large directories use
            # the cooperative walker so progress and cancellation remain visible.
            shutil.rmtree(long_path(path), onerror=_chmod_retry)
            if not safe_exists(path):
                return True, 1, 0, "고속 삭제 완료"
            return False, 0, 1, "고속 삭제 후 대상이 남아 있어 협력형 삭제로 전환"

        with os.scandir(long_path(path)) as it:
            for entry in it:
                if cancel_token and cancel_token.is_set():
                    return removed > 0, removed, failed, "사용자 중지 요청으로 삭제 중단"
                maybe_heartbeat(path)
                try:
                    if entry.is_symlink() or is_reparse_stat(entry.stat(follow_symlinks=False)):
                        failed += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        shutil.rmtree(long_path(entry.path), onerror=_chmod_retry)
                        removed += 1
                    elif _remove_file(entry.path):
                        removed += 1
                    else:
                        failed += 1
                except FileNotFoundError:
                    removed += 1
                except Exception:
                    failed += 1

        if failed and removed:
            return True, removed, failed, f"고속 부분 삭제 완료: 삭제 {removed}개 / 협력형 재시도 대상 {failed}개"
        if failed and not removed:
            return False, removed, failed, f"고속 삭제 실패 또는 전부 사용 중: 실패 {failed}개"
        return True, removed, failed, "고속 삭제 완료"
    except FileNotFoundError:
        return True, max(1, removed), failed, "대상이 이미 삭제됨"
    except Exception as exc:
        return removed > 0, removed, failed + 1, f"고속 삭제 실패: {exc}"


def _delete_tree_cooperative(
    path: str,
    cancel_token: Optional[threading.Event],
    *,
    delete_root: bool,
    heartbeat_cb: Optional[HeartbeatCB] = None,
) -> tuple[bool, int, int, str]:
    """Delete a tree with bounded time, cancellation and frequent heartbeat.

    DirEntry metadata is reused to avoid the repeated islink/stat/isdir calls of
    v2.8.1. Locked children are skipped in one pass instead of running a full
    shutil.rmtree pass and rescanning the same tree from the beginning.
    """
    started = time.monotonic()
    last_heartbeat = started
    processed = 0
    removed = 0
    failed = 0
    root = os.path.abspath(path)
    stack: list[tuple[str, bool]] = [(root, False)]

    def emit(force: bool = False) -> None:
        nonlocal last_heartbeat
        if not heartbeat_cb:
            return
        now = time.monotonic()
        if force or now - last_heartbeat >= DELETE_HEARTBEAT_SECONDS:
            heartbeat_cb(
                f"{path} | 협력형 내부 정리 중: 처리 {processed}개 / 삭제 {removed}개 / "
                f"실패 {failed}개 / {now - started:.1f}초"
            )
            last_heartbeat = now

    while stack:
        if cancel_token and cancel_token.is_set():
            emit(force=True)
            return removed > 0, removed, failed, "사용자 중지 요청으로 삭제 중단"
        now = time.monotonic()
        if DELETE_CANDIDATE_MAX_SECONDS > 0 and now - started > DELETE_CANDIDATE_MAX_SECONDS:
            emit(force=True)
            return (
                removed > 0,
                removed,
                failed,
                f"대용량/잠금 후보 제한 시간 초과({int(DELETE_CANDIDATE_MAX_SECONDS)}초)로 다음 항목으로 이동",
            )
        emit()

        current, visited = stack.pop()
        try:
            if visited:
                if delete_root or os.path.normcase(current) != os.path.normcase(root):
                    if _remove_empty_dir(current):
                        removed += 1
                    else:
                        failed += 1
                processed += 1
                if processed % max(1, DELETE_INTERNAL_PROGRESS_EVERY_ITEMS) == 0:
                    emit()
                continue

            # Revalidate the directory immediately before traversal. Nested
            # entries were already checked through DirEntry metadata, but this
            # also protects against a race that swaps a directory for a link.
            try:
                st_current = os.stat(long_path(current), follow_symlinks=False)
                if is_reparse_stat(st_current) or os.path.islink(long_path(current)):
                    failed += 1
                    processed += 1
                    continue
            except FileNotFoundError:
                removed += 1
                processed += 1
                continue
            except Exception:
                failed += 1
                processed += 1
                continue

            stack.append((current, True))
            try:
                with os.scandir(long_path(current)) as it:
                    for entry in it:
                        if cancel_token and cancel_token.is_set():
                            break
                        try:
                            st = entry.stat(follow_symlinks=False)
                            if entry.is_symlink() or is_reparse_stat(st):
                                failed += 1
                                processed += 1
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                stack.append((entry.path, False))
                            else:
                                if _remove_file(entry.path):
                                    removed += 1
                                else:
                                    failed += 1
                                processed += 1
                                if processed % max(1, DELETE_INTERNAL_PROGRESS_EVERY_ITEMS) == 0:
                                    emit()
                        except FileNotFoundError:
                            removed += 1
                            processed += 1
                        except Exception:
                            failed += 1
                            processed += 1
            except FileNotFoundError:
                removed += 1
            except Exception:
                failed += 1
        except Exception:
            failed += 1
            processed += 1

    emit(force=True)
    if failed and removed:
        return True, removed, failed, f"부분 삭제 완료: 삭제 {removed}개 / 제외·실패 {failed}개"
    if failed and not removed:
        return False, removed, failed, f"삭제 실패 또는 전부 사용 중: 실패 {failed}개"
    return True, removed, failed, "삭제 완료"


def robust_delete(
    path: str,
    cancel_token: Optional[threading.Event] = None,
    size_hint: int = 0,
    *,
    delete_root: bool = True,
    heartbeat_cb: Optional[HeartbeatCB] = None,
    stage_cb: Optional[StageCB] = None,
    expected_identity: TargetIdentity | None = None,
) -> Tuple[bool, int, str]:
    """Delete a file or directory after policy checks have already passed."""
    try:
        if cancel_token and cancel_token.is_set():
            return False, 0, "사용자 중지 요청"
        if not safe_exists(path) or is_reparse_or_symlink(path):
            return False, 0, "대상이 없거나 reparse/symlink 경로"
        if expected_identity is not None:
            identity_ok, identity_reason = identity_matches(path, expected_identity)
            if not identity_ok:
                return False, 0, f"검토 이후 대상 변경 감지: {identity_reason}"

        freed = max(0, int(size_hint or 0))
        target = long_path(path)
        if os.path.isdir(target):
            use_cooperative = (
                DELETE_COOPERATIVE_ALL_DIRECTORIES
                or int(size_hint or 0) >= max(0, int(DELETE_COOPERATIVE_THRESHOLD_BYTES))
                or (DELETE_COOPERATIVE_ALWAYS_FOR_CONTENTS and not delete_root)
            )
            fast_message = ""
            fast_removed = 0
            fast_failed = 0

            if DELETE_FAST_PATH_ENABLED and not use_cooperative:
                stage_started = time.monotonic()
                fast_ok, fast_removed, fast_failed, fast_message = _delete_tree_fast(
                    path,
                    cancel_token,
                    delete_root=delete_root,
                    heartbeat_cb=heartbeat_cb,
                )
                if stage_cb:
                    stage_cb("delete_fast", time.monotonic() - stage_started, fast_message)
                if fast_ok and (fast_failed == 0 or not DELETE_FAST_PATH_FALLBACK_ENABLED):
                    return True, freed, fast_message
                if not safe_exists(path):
                    return True, freed, fast_message or "고속 삭제 완료"
                if heartbeat_cb and DELETE_FAST_PATH_FALLBACK_ENABLED:
                    heartbeat_cb(f"{path} | 고속 삭제 후 남은 항목 협력형 재시도 중")

            if use_cooperative or DELETE_FAST_PATH_FALLBACK_ENABLED or not DELETE_FAST_PATH_ENABLED:
                stage_name = "delete_cooperative" if use_cooperative else "delete_fallback"
                stage_started = time.monotonic()
                ok, removed_count, failed_count, message = _delete_tree_cooperative(
                    path,
                    cancel_token,
                    delete_root=delete_root,
                    heartbeat_cb=heartbeat_cb,
                )
                if stage_cb:
                    stage_cb(stage_name, time.monotonic() - stage_started, message)
                if ok or fast_removed > 0:
                    if fast_message and message and message != fast_message:
                        return True, freed, f"{fast_message} / 협력형 재시도: {message}"
                    return True, freed, message or fast_message
                return False, 0, message or fast_message

            return False, 0, fast_message or "삭제 실패"

        stage_started = time.monotonic()
        ok = _remove_file(path)
        elapsed = time.monotonic() - stage_started
        if stage_cb:
            stage_cb("delete_file", elapsed, "삭제 완료" if ok else "삭제 실패")
        if ok:
            return (not safe_exists(path)), freed, "삭제 완료"
        return False, 0, "파일이 사용 중이거나 권한 문제로 삭제되지 않음"
    except Exception as exc:
        return False, 0, f"삭제 중 예외: {exc}"


def _build_record(
    candidate: CleanupCandidate,
    mode: str,
    status: str,
    detail_reason: str,
    size: int | None = None,
) -> DeleteRecord:
    return DeleteRecord(
        category=candidate.category,
        path=candidate.path,
        size=candidate.size if size is None else size,
        source=candidate.source,
        mode=mode,
        status=status,
        detail_reason=detail_reason,
    )


