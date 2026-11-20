import os
import threading
from datetime import datetime
from typing import Callable, Dict, List, Mapping

from system_optimizer.models import CleanupCandidate, DeleteRecord, ProgramInfo
from system_optimizer.utils.logger import Logger
from system_optimizer.utils.filesystem import format_size, safe_realpath
from system_optimizer.utils.paths import write_crash_log
from system_optimizer.config import APP_NAME, SECURITY_POLICY_NAME, SECURITY_POLICY_VERSION, SIZE_SCAN_MAX_WORKERS, UPDATE_POLICY
from system_optimizer.core.auto_cleanup import build_auto_cleanup_candidates
from system_optimizer.core.extra_cleanup import scan_extra_candidates
from system_optimizer.core.cleanup_report import build_deleted_records_text, summarize_deleted_records
from system_optimizer.core.selectable_cleanup import detect_selectable_cleanup_candidates
from system_optimizer.core.directory_analysis import scan_directory_detailed
from system_optimizer.core.scanner import fill_candidate_sizes
from system_optimizer.core.candidate_grouping import expanded_candidate_count, group_cleanup_candidates
from system_optimizer.core.security import cache_candidate_policies
from system_optimizer.core.workflow_contracts import WorkflowOptions
from system_optimizer.core.workflow_plan import build_workflow_plan
from system_optimizer.core.workflow_feature_steps import (
    run_disk_health_step,
    run_programs_activex_step,
    run_system_diagnostics_step,
    run_file_analysis_step,
)
from system_optimizer.core.workflow_commercial import run_security_performance_features, run_space_recovery_feature
from system_optimizer.core.workflow_disk import run_disk_analysis
from system_optimizer.core.capability_registry import capability_summary_lines
from system_optimizer.core.cleanup_history import record_cleanup_run
from system_optimizer.core.space_delta import capture_drive_space, compare_drive_space
from system_optimizer.core.workflow_selection import run_selected_cleanup_action, system_drive_free
from system_optimizer.core.system_maintenance import (
    build_windows_update_residue_candidates,
    scan_current_user_print_jobs,
)
class WorkflowManager:
    def __init__(
        self,
        logger: Logger,
        cancel_token: threading.Event,
        search_progress_cb: Callable[[float, str, str, str, str, str], None],
        delete_progress_cb: Callable[[float, str, str, str, str], None],
        summary_cb: Callable[[str], None],
        ask_select_cb: Callable[[List[CleanupCandidate]], List[CleanupCandidate]],
        show_deleted_cb: Callable[[str], None],
        done_cb: Callable[[bool], None],
    ) -> None:
        self.logger = logger
        self.cancel_token = cancel_token
        self.search_progress_cb = search_progress_cb
        self.delete_progress_cb = delete_progress_cb
        self.summary_cb = summary_cb
        self.ask_select_cb = ask_select_cb
        self.show_deleted_cb = show_deleted_cb
        self.done_cb = done_cb
        self.last_records: List[DeleteRecord] = []
        self.last_candidates: List[CleanupCandidate] = []
        self.last_storage_diagnostics = None
        self.last_space_recovery = None
        self.last_security_scan = None
        self.last_performance_result = None
        self.last_system_diagnostics = None
        self.last_file_analysis = None
        self.last_directory_analysis = {}
        self.last_space_delta = None
        self.space_before_run = ()
        self.space_after_run = ()
        self.free_before_delete: int = 0
        self.had_fatal_error = False

    @staticmethod
    def _dedupe_candidates(candidates: List[CleanupCandidate]) -> List[CleanupCandidate]:
        deduped: Dict[str, CleanupCandidate] = {}
        for candidate in candidates:
            key = safe_realpath(candidate.path)
            old = deduped.get(key)
            if old is None:
                deduped[key] = candidate
                continue
            # 같은 경로가 자동 후보와 선택 후보에 동시에 잡히면 더 보수적인 선택값은 유지하되,
            # 삭제 권한 판단에 필요한 allow_under_protected=True는 잃지 않는다.
            # Prefer an exact measurement over a larger threshold estimate.
            if old.size_is_estimate and not candidate.size_is_estimate:
                old.size = candidate.size
                old.size_is_estimate = False
                old.size_scan_status = candidate.size_scan_status
            elif candidate.size_is_estimate == old.size_is_estimate and candidate.size > old.size:
                old.size = candidate.size
                old.size_is_estimate = candidate.size_is_estimate
                old.size_scan_status = candidate.size_scan_status
            elif candidate.size == old.size:
                old.size_is_estimate = old.size_is_estimate and candidate.size_is_estimate
            old.selected_by_default = old.selected_by_default or candidate.selected_by_default
            old.allow_under_protected = old.allow_under_protected or candidate.allow_under_protected
            old.requires_admin = old.requires_admin or candidate.requires_admin
            old.requires_services = tuple(dict.fromkeys(old.requires_services + candidate.requires_services))
            old.warning = old.warning or candidate.warning
            if old.category != candidate.category:
                old.category = f"{old.category} / {candidate.category}"
        result = list(deduped.values())
        result.sort(key=lambda x: (x.selected_by_default, x.size), reverse=True)
        return result

    def run(self, options: WorkflowOptions | Mapping[str, object]) -> None:
        options = WorkflowOptions.normalize(options)
        plan = build_workflow_plan(options)
        offsets: Dict[str, tuple[float, float]] = {
            name: (span.start, span.width) for name, span in plan.items()
        }

        summary_lines = [
            f"=== {APP_NAME} 실행 결과 ===",
            f"일시: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            f"[정책 요약] {SECURITY_POLICY_NAME} v{SECURITY_POLICY_VERSION} / {UPDATE_POLICY}",
            "- 검색/검토 단계에서는 삭제하지 않습니다.",
            "- 임시 파일, 캐시, 오류 덤프, 선택형 잔여 데이터는 후보로만 수집합니다.",
            "- 사용자가 선택 창에서 [선택 항목 삭제 시작]을 누른 뒤에만 실제 삭제가 진행됩니다.",
            "- 브라우저 캐시는 수동 선택 후보로 표시하며, 현재 사용자 DNS/휴지통/LOCALAPPDATA 폰트 캐시는 일반 권한에서 선택할 수 있습니다.",
            "- Microsoft Store/UWP 앱의 오래된 TempState·LocalCache\\Temp·AC\\Temp 하위 항목은 안전범위 후보로 추가합니다.",
            "- ActiveX는 마지막 사용일 없음 또는 6개월 이상 미사용 기준으로 후보화하며, 최근 사용 흔적이 있으면 제외합니다.",
            "- ActiveX는 기본 미선택입니다. Downloaded Program Files의 OCX/DLL만 등록 해제 후 제거할 수 있고 나머지는 수동 제거 안내로 잠급니다.",
            "- 디스크 상태 점검은 WMIC 물리 디스크 상태를 별도 조회하고, 선택한 고정 드라이브별로 더티 비트와 CHKDSK 읽기 전용 검사를 실행합니다. /f, /r, /x 복구·분리 옵션은 사용하지 않습니다.",
            "- 용량 확보 센터는 재생성 가능 후보와 드라이브 상위 사용처를 bounded 분석하고, 실제 삭제는 기존 사용자 승인·재검증 흐름으로만 연결합니다.",
            "- 보안 노출 점검은 Windows 보안 공급자와 사용자 실행 표면을 읽기 전용으로 확인하며 악성코드 확정 진단으로 표시하지 않습니다.",
            "- Defender 빠른 검사는 별도 사용자 승인 후 Microsoft 공식 도구만 실행하며, 드라이브 성능 검사는 최대 64MiB 임시 샘플을 즉시 삭제합니다.",
            "- 드라이브 용량 전후 비교는 볼륨 메타데이터만 읽으며, 다른 프로세스의 변동이 포함될 수 있습니다.",
            "- 격리 기능은 사용자 영역의 일반 파일만 복사본 SHA-256 검증 후 이동하고, 실패 시 원본을 보존합니다.",
            "- 관리자 권한 상승은 요청하지 않습니다. 선택한 작업은 현재 사용자 토큰으로 시도하며 Windows가 거부하면 실패 사유를 기록합니다.",
            "- 제외 정책: Prefetch, WinSxS, SoftwareDistribution 전체/DataStore, Windows.old 직접 삭제, Roaming/Programs/Packages 광역 스캔, ProgramData 광역 스캔",
            "",
        ]
        all_candidates: List[CleanupCandidate] = []
        all_delete_records: List[DeleteRecord] = []
        installed_programs: List[ProgramInfo] = []
        summary_lines.extend(capability_summary_lines())
        summary_lines.append("")

        tracked_drives = tuple(options.disk_health_drives or ())
        try:
            self.space_before_run = capture_drive_space(tracked_drives)
        except Exception as exc:
            self.space_before_run = ()
            self.logger.log(f"드라이브 전후 비교용 시작 스냅샷 실패: {exc}", "WARN")
        summary_lines.append("[권한 처리] Sunrise Cleaner는 UAC/관리자 권한 상승을 요청하지 않습니다. 작업은 현재 사용자 토큰으로 시도하고 Windows의 접근 거부를 그대로 기록합니다.")
        summary_lines.append("")

        try:
            self.search_progress_cb(0.0, "검색/검토 준비 중...", "-", "-", "-", "run")
            self.delete_progress_cb(0.0, "삭제 대기 - 검색 완료 후 선택 삭제", "-", "0/0", "idle")

            if options.auto_cleanup and not self.cancel_token.is_set():
                start, width = offsets["cleanup"]
                self.logger.log("자동 안전 정리 후보를 검색합니다. 이 단계에서는 삭제하지 않습니다.", "INFO")
                self.search_progress_cb(start, "자동 안전 정리 후보 검색 중...", "-", "-", "임시 파일/캐시/덤프 후보 수집", "run")
                candidates = build_auto_cleanup_candidates(self.cancel_token)
                extra_candidates = scan_extra_candidates(self.cancel_token)
                if extra_candidates:
                    self.logger.log(f"추가 캐시/덤프 후보 {len(extra_candidates)}개 수집", "INFO")
                candidates.extend(extra_candidates)
                all_candidates.extend(candidates)
                total_size = sum(candidate.size for candidate in candidates)
                self.logger.log(f"자동 안전 정리 후보 {len(candidates)}개 수집 / 예상 {format_size(total_size)}", "INFO")
                self.search_progress_cb(start + width, "자동 안전 정리 후보 검토 완료", "-", "-", f"후보 {len(candidates)}개 / {format_size(total_size)}", "run")
                summary_lines.append(f"🧹 [자동 안전 정리 후보] {len(candidates)}개 / 예상 {format_size(total_size)}")
                summary_lines.append("  - 이 항목도 즉시 삭제하지 않고 최종 선택 창에서 사용자가 확인합니다.")
                summary_lines.append("  - 브라우저 캐시, 폰트 캐시, DNS 캐시는 기본 미선택 수동 후보입니다. 휴지통은 드라이브별 실제 용량을 조회해 비어 있지 않은 드라이브만 후보로 표시합니다.")
                summary_lines.append("")

            if options.space_recovery and not self.cancel_token.is_set():
                space_step = run_space_recovery_feature(
                    manager=self,
                    selected_drives=options.disk_health_drives,
                    offsets=offsets,
                )
                self.last_space_recovery = space_step.result
                all_candidates.extend(space_step.result.candidates)
                summary_lines.extend(space_step.result.summary_lines)

            if options.print_queue and not self.cancel_token.is_set():
                start, width = offsets["print_queue"]
                self.logger.log("현재 사용자 계정의 인쇄 작업을 조회합니다. 다른 사용자 작업이나 스풀 파일은 건드리지 않습니다.", "INFO")
                self.search_progress_cb(start, "내 인쇄 대기열 조회 중...", "현재 사용자 인쇄 작업", "Windows PrintManagement", "다른 사용자 작업 제외", "run")
                queue_scan = scan_current_user_print_jobs(self.cancel_token)
                all_candidates.extend(queue_scan.candidates)
                self.search_progress_cb(
                    start + width,
                    "내 인쇄 대기열 조회 완료" if queue_scan.status == "completed" else "내 인쇄 대기열 조회 제한",
                    "-",
                    "현재 사용자 토큰",
                    f"작업 {len(queue_scan.candidates)}개 / {queue_scan.status}",
                    "run" if queue_scan.status == "completed" else "warn",
                )
                summary_lines.append(f"🖨️ [내 인쇄 대기열] {queue_scan.summary}")
                if queue_scan.detail:
                    summary_lines.append(f"  - 상세: {queue_scan.detail[:500]}")
                summary_lines.append("  - 실제 취소는 사용자가 선택 창에서 고른 현재 사용자 작업에만 적용합니다. 관리자 권한 상승을 요청하지 않습니다.")
                summary_lines.append("")

            if options.update_residue and not self.cancel_token.is_set():
                start, width = offsets["update_residue"]
                self.logger.log("Windows Update Download 아래 오래된 항목만 검색합니다. 이 단계에서는 삭제하지 않습니다.", "INFO")
                update_root = os.path.join(os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT") or r"C:\Windows", "SoftwareDistribution", "Download")
                self.search_progress_cb(start, "Windows 업데이트 잔여 후보 검색 중...", update_root, "현재 사용자 토큰", "오래된 Download 하위 후보만", "run")
                candidates = build_windows_update_residue_candidates(self.cancel_token)
                all_candidates.extend(candidates)
                total_size = sum(candidate.size for candidate in candidates)
                self.search_progress_cb(start + width, "Windows 업데이트 잔여 후보 검토 완료", "-", "-", f"후보 {len(candidates)}개 / {format_size(total_size)}", "run")
                summary_lines.append(f"🪟 [Windows 업데이트 다운로드 잔여] {len(candidates)}개 / 예상 {format_size(total_size)}")
                summary_lines.append("  - Download 하위의 오래된 항목만 후보화합니다. 실제 삭제는 사용자 승인 후 현재 권한으로 시도합니다.")
                summary_lines.append("  - Windows 서비스 또는 파일 권한이 거부하면 해당 항목을 실패로 기록하고 넘어갑니다. DataStore, WinSxS, Windows.old는 제외합니다.")
                summary_lines.append("")

            if options.programs and not self.cancel_token.is_set():
                start, width = offsets["programs"]
                feature = run_programs_activex_step(
                    cancel_token=self.cancel_token,
                    search_progress_cb=self.search_progress_cb,
                    start=start,
                    width=width,
                )
                installed_programs = feature.installed_programs
                all_candidates.extend(feature.candidates)
                summary_lines.extend(feature.summary_lines)

            if options.disk_health and not self.cancel_token.is_set():
                start, width = offsets["disk_health"]
                health_step = run_disk_health_step(
                    selected_drives=options.disk_health_drives,
                    include_fragmentation=options.disk_fragmentation_analysis,
                    cancel_token=self.cancel_token,
                    logger=self.logger,
                    search_progress_cb=self.search_progress_cb,
                    start=start,
                    width=width,
                )
                summary_lines.extend(health_step.summary_lines)
                self.last_storage_diagnostics = health_step.diagnostics

            if (options.security_scan or options.performance_test) and not self.cancel_token.is_set():
                security_step, performance_step = run_security_performance_features(
                    manager=self,
                    selected_drives=options.disk_health_drives,
                    security_enabled=options.security_scan,
                    performance_enabled=options.performance_test,
                    offsets=offsets,
                )
                if security_step is not None:
                    self.last_security_scan = security_step.result
                    summary_lines.extend(security_step.result.summary_lines)
                if performance_step is not None:
                    self.last_performance_result = performance_step.result
                    summary_lines.extend(performance_step.result.summary_lines)

            if options.system_diagnostics and not self.cancel_token.is_set():
                start, width = offsets["system_diagnostics"]
                diagnostic_step = run_system_diagnostics_step(
                    cancel_token=self.cancel_token,
                    logger=self.logger,
                    search_progress_cb=self.search_progress_cb,
                    start=start,
                    width=width,
                )
                self.last_system_diagnostics = diagnostic_step.result
                summary_lines.extend(diagnostic_step.summary_lines)

            if options.file_analysis and not self.cancel_token.is_set():
                start, width = offsets["file_analysis"]
                file_step = run_file_analysis_step(
                    cancel_token=self.cancel_token,
                    logger=self.logger,
                    search_progress_cb=self.search_progress_cb,
                    start=start,
                    width=width,
                )
                self.last_file_analysis = file_step.result
                summary_lines.extend(file_step.summary_lines)

            if options.disk and not self.cancel_token.is_set():
                start, width = offsets["disk"]
                run_disk_analysis(
                    self,
                    summary_lines,
                    start,
                    width,
                    drives=options.disk_analysis_drives,
                )

            if options.selectable and not self.cancel_token.is_set():
                start, width = offsets["selectable"]
                self.logger.log("선택형 앱 캐시/잔여 데이터 후보 분석 시작", "INFO")
                if not installed_programs:
                    installed_programs = analyze_programs(self.cancel_token)

                last_selectable_ratio = 0.0

                def selectable_search_progress(path: str, visited_dirs: int, max_dirs: int, elapsed_ratio: float) -> None:
                    nonlocal last_selectable_ratio
                    dirs_ratio = min(float(visited_dirs) / float(max(1, max_dirs)), 1.0)
                    # 시간 제한과 디렉터리 제한이 있는 탐색이므로 실제 방문 디렉터리 수를 주 지표로 삼고,
                    # 시간 경과율은 보조 지표로만 반영한다.
                    ratio = min((dirs_ratio * 0.85) + (elapsed_ratio * 0.15), 0.95)
                    if ratio < last_selectable_ratio:
                        ratio = last_selectable_ratio
                    last_selectable_ratio = ratio
                    scan_text = f"AppData 후보 탐색: 방문 폴더 {visited_dirs:,}/{max_dirs:,}"
                    self.search_progress_cb(start + (width * ratio), "선택형 후보 탐색 중...", path, "-", scan_text, "run")

                candidates = detect_selectable_cleanup_candidates(self.cancel_token, installed_programs, selectable_search_progress)
                all_candidates.extend(candidates)
                total_size = sum(candidate.size for candidate in candidates)
                self.logger.log(f"선택형 후보 {len(candidates)}개 수집 / 예상 {format_size(total_size)}", "INFO")
                self.search_progress_cb(start + width, "선택형 후보 검토 완료", "-", "-", f"후보 {len(candidates)}개 / {format_size(total_size)}", "run")
                summary_lines.append(f"🗂️ [선택형 삭제 후보] {len(candidates)}개 / 예상 {format_size(total_size)}")
                summary_lines.append("  - 앱 캐시/로그, 삭제된 앱 빈 폴더, 잔여 데이터 후보입니다.")
                summary_lines.append("")

            all_candidates = self._dedupe_candidates(all_candidates)
            leaf_count_before_grouping = len(all_candidates)
            all_candidates = group_cleanup_candidates(all_candidates)
            grouped_member_count = expanded_candidate_count(all_candidates)
            if len(all_candidates) < leaf_count_before_grouping:
                self.logger.log(
                    f"대량 삭제 후보 그룹화 완료: 개별 후보 {leaf_count_before_grouping:,}개 → "
                    f"표시 후보 {len(all_candidates):,}개 / 실제 하위 항목 {grouped_member_count:,}개",
                    "INFO",
                )
                summary_lines.append(
                    f"📦 [후보 그룹화] 개별 후보 {leaf_count_before_grouping:,}개를 "
                    f"{len(all_candidates):,}개 표시 그룹으로 축약"
                )
                summary_lines.append("  - 실제 삭제 시 그룹 내부 경로를 다시 개별 검증합니다.")
                summary_lines.append("")

            deletable_groups, locked_groups = cache_candidate_policies(all_candidates)
            self.logger.log(
                f"선택 창 정책 상태 준비 완료: 선택 가능 {deletable_groups:,}개 / 제외 {locked_groups:,}개",
                "INFO",
            )
            if all_candidates and not self.cancel_token.is_set():
                self.search_progress_cb(98.0, "삭제 후보 용량 계산 중...", "-", "-", f"I/O 워커 최대 {SIZE_SCAN_MAX_WORKERS}개 / 기존 계산값 재사용", "run")
                self.logger.log(f"삭제 후보 용량 계산 시작: 기존 계산값 재사용 / 디렉터리 I/O 워커 최대 {SIZE_SCAN_MAX_WORKERS}개", "INFO")

                def size_progress(done: int, total: int, path: str, measured: int, status: str) -> None:
                    ratio = min(float(done) / float(max(1, total)), 1.0)
                    pct = 98.0 + (ratio * 1.5)
                    scan_text = f"용량 계산 {done:,}/{total:,} / 현재 {format_size(measured)} / {status}"
                    self.search_progress_cb(pct, "삭제 후보 용량 계산 중...", path, "디스크 부하 제한 모드", scan_text, "run")

                size_candidates = all_candidates
                size_stats = fill_candidate_sizes(size_candidates, self.cancel_token, progress_cb=size_progress)
                limited = int(size_stats.get("limited", 0) or 0)
                elapsed = float(size_stats.get("elapsed", 0.0) or 0.0)
                self.logger.log(
                    f"삭제 후보 용량 계산 완료: 대상 {int(size_stats.get('targets', 0) or 0)}개 / "
                    f"제한 내 추정 {limited}개 / {elapsed:.1f}초",
                    "WARN" if limited else "INFO",
                )
                all_candidates.sort(
                    key=lambda x: (x.selected_by_default, x.size, len(getattr(x, "member_paths", ()) or ())),
                    reverse=True,
                )
            # Size calculation does not alter path/security policy, but caching
            # again keeps the dialog contract explicit for every final candidate.
            cache_candidate_policies(all_candidates)
            self.last_candidates = all_candidates
            free, total = system_drive_free()
            if total > 0:
                self.logger.log(f"현재 {os.environ.get('SystemDrive', 'C:')} 여유: {format_size(free)} / {format_size(total)}", "INFO")
            self.search_progress_cb(
                100.0,
                "검색/검토 완료 - 삭제 후보 선택 대기",
                "-",
                "-",
                f"표시 후보 {len(all_candidates):,}개 / 실제 하위 {expanded_candidate_count(all_candidates):,}개",
                "done",
            )
            self.delete_progress_cb(0.0, "삭제 대기 - 선택 창에서 삭제 시작 필요", "-", "0/0", "idle")

            if self.cancel_token.is_set():
                summary_lines.append("🛑 사용자에 의해 작업이 중단되었습니다.")
                self.logger.log("작업이 중단되었습니다.", "WARN")
                self.search_progress_cb(100.0, "작업 중단", "-", "-", "-", "warn")
                self.delete_progress_cb(0.0, "삭제 중단", "-", "0/0", "warn")
            elif all_candidates:
                summary_lines.append(
                    f"📌 [최종 삭제 후보] 표시 그룹 {len(all_candidates):,}개 / "
                    f"실제 하위 항목 {expanded_candidate_count(all_candidates):,}개"
                )
                summary_lines.append("  - 검색은 완료되었습니다. 실제 삭제는 선택 창에서 사용자가 선택한 항목만 진행됩니다.")
                summary_lines.append("")
                self.summary_cb("\n".join(summary_lines))
                selected = self.ask_select_cb(all_candidates)

                if selected and not self.cancel_token.is_set():
                    all_delete_records = run_selected_cleanup_action(self, selected, summary_lines)
                else:
                    self.logger.log("사용자가 삭제 항목을 선택하지 않았거나 삭제를 취소했습니다.", "WARN")
                    self.delete_progress_cb(0.0, "삭제 항목 없음 또는 사용자 취소", "-", "0/0", "idle")
                    summary_lines.append("🗂️ [삭제] 사용자가 삭제 항목을 선택하지 않았거나 취소했습니다.")
                    summary_lines.append("")
            else:
                self.logger.log("삭제 후보를 찾지 못했습니다.", "INFO")
                self.delete_progress_cb(0.0, "삭제 항목 없음", "-", "0/0", "idle")
                summary_lines.append("🗂️ [삭제] 삭제 후보를 찾지 못했습니다.")
                summary_lines.append("")

            self.last_records = all_delete_records
            if not self.cancel_token.is_set():
                summary_lines.append(summarize_deleted_records(all_delete_records))
                summary_lines.append("")
                summary_lines.append("🎉 검색/검토 및 선택 삭제 작업이 완료되었습니다.")
                self.logger.log("작업 완료!", "SUCCESS")
                self.show_deleted_cb(build_deleted_records_text(all_delete_records))
        except Exception as exc:
            self.had_fatal_error = True
            self.logger.log(f"치명적 오류 발생: {exc}", "ERROR")
            try:
                import traceback
                crash_path = write_crash_log(traceback.format_exc())
                summary_lines.append(f"❌ 오류 발생: {exc}")
                summary_lines.append(f"크래시 로그: {crash_path}")
            except Exception:
                summary_lines.append(f"❌ 오류 발생: {exc}")
            self.search_progress_cb(100.0, "오류 발생", "-", "-", "-", "warn")
            self.delete_progress_cb(0.0, "삭제 중단", "-", "0/0", "warn")
        finally:
            try:
                self.space_after_run = capture_drive_space(tracked_drives)
                self.last_space_delta = compare_drive_space(
                    self.space_before_run,
                    self.space_after_run,
                )
                summary_lines.extend(self.last_space_delta.summary_lines)
            except Exception as space_exc:
                self.last_space_delta = None
                self.logger.log(f"드라이브 전후 비교용 종료 스냅샷 실패: {space_exc}", "WARN")
            try:
                history_file = record_cleanup_run(
                    candidate_count=expanded_candidate_count(self.last_candidates),
                    records=list(self.last_records or all_delete_records),
                    interrupted=self.cancel_token.is_set(),
                    status="failed" if self.had_fatal_error else "cancelled" if self.cancel_token.is_set() else "completed",
                )
                self.logger.log(f"정리 실행 이력 저장: {history_file}", "INFO")
            except Exception as history_exc:
                self.logger.log(f"정리 실행 이력 저장 실패: {history_exc}", "WARN")
            self.summary_cb("\n".join(summary_lines))
            self.done_cb(self.cancel_token.is_set())
