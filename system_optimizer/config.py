from __future__ import annotations

import os

APP_NAME = "Sunrise Cleaner"
APP_DISPLAY_NAME = "Sunrise Cleaner"
# 제품 표시명과 실제 배포 파일명은 별도 계약으로 관리한다.
# Sunrise Cleaner의 공식 onefile/업데이트/VersionInfo 이름은 역사적으로
# Sunrise_cleaner.exe이며 릴리즈 간 변경하지 않는다.
APP_EXE_NAME = "Sunrise_cleaner"
APP_VERSION = "3.8.1"
APP_VERSION_DISPLAY = "3.8.1"
RELEASE_DATE = "2026-12-03"
RELEASE_STAGE = "FINAL"
RELEASE_CODE_NAME = "V381_FINAL_RAW_UPDATE"
SOURCE_REVISION = "SC-V381-R00-RAW-UPDATE-20261203"
OFFICIAL_RELEASE_ALLOWED = True
# R28 accepted by the operator for release preparation; actual publication
# requires the signed Windows artifact and release qualification.
RUST_PORT_CHECKPOINT = ""
COMPANY_NAME = "Sunrise Group"
GROUP_FOLDER_NAME = "Sunrise Group"
PRODUCT_FOLDER_NAME = "Sunrise Cleaner"
# Group filesystem contract: every product lives below the Sunrise Group vendor
# folder. Installer products use Program Files; non-elevated onefile products use
# LocalAppData\Programs. User data always stays under LocalAppData\Sunrise Group.
GROUP_INSTALL_POLICY = "SUNRISE_GROUP_VENDOR_ROOT_REQUIRED"
USER_DATA_POLICY = "LOCALAPPDATA_SUNRISE_GROUP_PRODUCT"
ONEFILE_INSTALL_POLICY = "LOCALAPPDATA_PROGRAMS_SUNRISE_GROUP_PRODUCT"
INSTALLER_INSTALL_POLICY = "PROGRAMFILES_SUNRISE_GROUP_PRODUCT"
PRODUCT_ID = "SUNRISE-CLEANER-WIN-DESKTOP"
SECURITY_PROFILE = "MINIMAL_SAFE_UPDATE_POLICY"
RUNTIME_POLICY = "NO_POWERSHELL_NO_DIRECT_REGISTRY_WRITE"

# Sunrise Cleaner 단일 EXE 최소 업데이트 정책
SECURITY_POLICY_NAME = "Sunrise Cleaner Minimal Update Policy"
SECURITY_POLICY_VERSION = "2026.08.28.1"
SECURITY_POLICY_SUMMARY = "사용자 승인 / GitHub HTTPS / SHA-256·MZ / SunriseCleanerUpdater.exe 일회성 교체 helper / previous EXE 임시 백업·새 UI 정상 시작 후 자동삭제·실패 즉시 원복 / 공식 빌드 Authenticode 그룹서명 / 상세 로그"
UPDATE_POLICY = "USER_CONFIRMED_MANDATORY_WHEN_NEWER_SINGLE_EXE_SELF_UPDATE"
UPDATE_CHANNEL = "stable"
UPDATE_ENABLED = True
GITHUB_RAW_BASE_URL = "https://raw.githubusercontent.com/Peter-msk/Sunrise-Cleaner/main"
# Legacy notice URL is accepted as bridge metadata, never queried by v3.8.1.
LEGACY_BRIDGE_NOTICE_URL = "https://peter-msk.github.io/Sunrise-Cleaner/notice.txt"
UPDATE_MANIFEST_URL = f"{GITHUB_RAW_BASE_URL}/latest.json"
UPDATE_NOTICE_URL = f"{GITHUB_RAW_BASE_URL}/notice.txt"
UPDATE_MANIFEST_URLS = (UPDATE_MANIFEST_URL,)
UPDATE_NOTICE_URLS = (UPDATE_NOTICE_URL,)
UPDATE_RELEASE_URL = "https://github.com/Peter-msk/Sunrise-Cleaner"
UPDATE_RELEASE_TAG_URL = f"https://github.com/Peter-msk/Sunrise-Cleaner/releases/tag/v{APP_VERSION}"
UPDATE_CHECK_TIMEOUT_SECONDS = 8
UPDATE_ALLOWED_SCHEMES = ("https",)
UPDATE_MAX_MANIFEST_BYTES = 256 * 1024
UPDATE_REPOSITORY_URL = UPDATE_RELEASE_URL
UPDATE_ALLOWED_RELEASE_NETLOCS = ("github.com",)
UPDATE_ALLOWED_RELEASE_PATH_PREFIXES = ("/Peter-msk/Sunrise-Cleaner/releases",)
UPDATE_ALLOWED_DOWNLOAD_NETLOCS = ("github.com",)
UPDATE_ALLOWED_DOWNLOAD_PATH_PREFIXES = ("/Peter-msk/Sunrise-Cleaner/releases/download/",)
UPDATE_ALLOWED_DOWNLOAD_REDIRECT_NETLOCS = (
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
)
OFFICIAL_RELEASE_EXE_NAME = "Sunrise_cleaner.exe"
OFFICIAL_RELEASE_DOWNLOAD_URL = (
    "https://github.com/Peter-msk/Sunrise-Cleaner/releases/download/"
    f"v{APP_VERSION}/{OFFICIAL_RELEASE_EXE_NAME}"
)
# v3.4~v3.7 개발 과정에서 잘못 사용했던 PascalCase 이름은 이미 만들어진
# manifest/EXE를 읽는 호환성에만 허용한다. 새 공식 빌드·manifest·ZIP은
# 반드시 Sunrise_cleaner.exe 하나만 생성한다.
LEGACY_RELEASE_EXE_NAME = "SunriseCleaner.exe"
LEGACY_RELEASE_DOWNLOAD_URL = (
    "https://github.com/Peter-msk/Sunrise-Cleaner/releases/download/"
    f"v{APP_VERSION}/{LEGACY_RELEASE_EXE_NAME}"
)
UPDATE_COMPATIBLE_EXE_NAMES = (
    OFFICIAL_RELEASE_EXE_NAME,
    LEGACY_RELEASE_EXE_NAME,
)
UPDATE_COMPATIBLE_DOWNLOAD_URLS = (
    OFFICIAL_RELEASE_DOWNLOAD_URL,
    LEGACY_RELEASE_DOWNLOAD_URL,
)
OFFICIAL_RELEASE_ZIP_NAME = f"Sunrise_Cleaner_v{APP_VERSION}.zip"
OFFICIAL_SOURCE_ZIP_NAME = f"Sunrise_Cleaner_v{APP_VERSION}_FINAL_SOURCE.zip"
OFFICIAL_HANDOVER_FILE_NAME = f"Sunrise_Cleaner_v{APP_VERSION}_HANDOVER_KR.md"
OFFICIAL_RELEASE_ROOT_NAME = "Sunrise_Cleaner"
OFFICIAL_BINARY_DISTRIBUTION_POLICY = "GITHUB_VERSIONED_RELEASE_SINGLE_EXE_ASSET_ONLY"
VIRUS_FALSE_POSITIVE_GUIDE_POLICY = "AHNLAB_V3_REPUTATION_SAFE_BUILD_AND_FALSE_POSITIVE_SUBMISSION_GUIDE"
NOTICE_CHECK_INTERVAL_SECONDS = 60 * 60
NOTICE_MAX_BYTES = 64 * 1024
NOTICE_NOTIFY_ON_FIRST_RUN_UPDATE_ONLY = True
RUNTIME_POWERSHELL_POLICY = "DISABLED"
BUILD_POWERSHELL_POLICY = "DISABLED"
RUNTIME_REGISTRY_WRITE_POLICY = "DIRECT_WRITE_DISABLED_OS_UNREGISTER_USER_APPROVED_ONLY"
AUTO_DOWNLOAD_UPDATE = False
AUTO_EXECUTE_UPDATE = False
ALLOW_INSECURE_UPDATE_URL = False
ALLOW_BACKGROUND_INSTALL = False

# 단일 EXE 자체 업데이트: 다운로드 검증은 본 프로그램, 파일 교체는 단순 helper가 담당한다.
SELF_UPDATE_ENABLED = True
SELF_UPDATE_REQUIRE_SHA256 = True
SELF_UPDATE_HELPER_EXE_NAME = "SunriseCleanerUpdater.exe"
SELF_UPDATE_TEMP_SUFFIX = ".sunrise_update_new.exe"
SELF_UPDATE_BACKUP_SUFFIX = ".previous.exe"
SELF_UPDATE_COPY_SUFFIX = ".sunrise_copying"
SELF_UPDATE_DOWNLOAD_CHUNK_SIZE = 1024 * 1024
SELF_UPDATE_MAX_EXE_BYTES = 300 * 1024 * 1024
SELF_UPDATE_STALE_FILE_MAX_AGE_SECONDS = 24 * 60 * 60
SELF_UPDATE_PROCESS_EXIT_TIMEOUT_SECONDS = 45
SELF_UPDATE_INITIAL_WATCH_SECONDS = 0  # v1.7: no startup health watch
SELF_UPDATE_BACKUP_CLEANUP_DELAY_SECONDS = 1  # 새 UI 첫 이벤트 처리 후 previous backup 자동삭제
SELF_UPDATE_ALLOWED_LEGACY_UNSIGNED_SOURCE_VERSIONS = ("2.8.0", "2.8.1")

ASSET_DIR_NAME = "assets"
ICON_ICO_PATH = os.path.join(ASSET_DIR_NAME, "app.ico")
ICON_PNG_PATH = os.path.join(ASSET_DIR_NAME, "app.png")
ICON_UI_PATH = os.path.join(ASSET_DIR_NAME, "app_ui.png")
LEGACY_ICON_ICO_PATH = os.path.join("system_optimizer", "assets", "app.ico")
LEGACY_ICON_PNG_PATH = os.path.join("system_optimizer", "assets", "app.png")
LEGACY_ICON_UI_PATH = os.path.join("system_optimizer", "assets", "app_ui.png")
ICON_ICO_CANDIDATES = [ICON_ICO_PATH, LEGACY_ICON_ICO_PATH]
ICON_PNG_CANDIDATES = [ICON_UI_PATH, ICON_PNG_PATH, LEGACY_ICON_UI_PATH, LEGACY_ICON_PNG_PATH]
EMBEDDED_APP_ICON_PNG_BASE64 = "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"

USAGE_GUIDE_TEXT = """=== Sunrise Cleaner 사용 방법 ===

1. 작업 선택
- 자동 안전 정리: Temp, Explorer 캐시, D3DSCache, WER, CrashDumps, 앱 패키지 임시영역 등의 안전 후보를 검색합니다.
- 선택형 앱 캐시/잔여 데이터 정리: AppData 캐시/로그, 제거된 앱의 빈 폴더/잔여 후보를 검색합니다.
- 오래된 설치 프로그램/ActiveX 분석: 설치 프로그램과 등록된 ActiveX의 사용 흔적을 분석하고, 마지막 사용일이 없거나 6개월 이상 지난 ActiveX를 기본 미선택 제거 후보로 표시합니다.
- 용량 확보 센터: 재생성 가능 후보의 예상 확보 용량, 드라이브 여유 공간 위험도, 제한된 깊이의 상위 사용처를 분석합니다. 분석 중에는 삭제하지 않습니다.
- 보안 노출·백신 상태 점검: Windows Security Center/WinDefend 상태와 Downloads/Desktop/Temp/Startup의 실행 표면을 읽기 전용으로 확인하고, 실행 파일 Authenticode 서명·Windows 보안 격리 표시를 함께 보여줍니다. 악성코드 확정 진단은 아닙니다.
- Defender 빠른 검사: 별도 사용자 확인 후 Microsoft 공식 MpCmdRun.exe의 빠른 검사를 실행합니다. 검사 중에는 다른 최적화 작업을 시작할 수 없습니다.
- 드라이브 성능 샘플 검사: 별도 사용자 확인 후 선택 드라이브마다 최대 64MiB 임시 파일을 반복 쓰기·읽기하고 즉시 삭제하며, 중앙값·범위·안정성·이전 실행 비교를 제공합니다. 전체 스트레스 테스트는 하지 않습니다.
- 후보 선택 창: 경로·구분·사유 검색과 선택 가능/제외 필터를 사용하고, 선택한 사용자 영역 일반 파일은 [선택 항목 격리]로 복원 가능한 격리함에 보낼 수 있습니다.
- C드라이브 정밀 분석: C드라이브의 용량, 주요 확장자 그룹, 상위 폴더/파일을 분석합니다.
- 드라이브 및 저장장치 건강 진단: 물리 디스크-드라이브 연결 관계, 최근 오류 이벤트, SSD/NVMe 건강정보, 여유 공간 위험도, 종합등급, 이전 검사 추세를 읽기 전용으로 확인합니다.
- 파일시스템 점검은 현재 Windows 권한으로 가능한 범위에서 CHKDSK 읽기 전용 온라인 검사를 실행합니다. 권한이 부족하면 생략 사유를 표시하며 /f, /r, /x 같은 복구·분리 옵션은 사용하지 않습니다.
- 인쇄 대기열 오류 정리: 멈춘 인쇄 작업 파일(.SPL/.SHD/.TMP) 후보를 일반 작업에서 선택·검토할 수 있습니다. 실제 실행 직전 Windows 권한을 다시 확인합니다.
- Windows 업데이트 잔여 정리: SoftwareDistribution\\Download 하위의 오래된 업데이트 다운로드 캐시 후보를 일반 작업에서 선택·검토할 수 있습니다. 실제 실행 직전 Windows 권한을 다시 확인합니다.

2. 최적화 시작
- [최적화 시작]을 누르면 먼저 검색/검토만 진행합니다.
- 이 단계에서는 아무것도 삭제하지 않습니다.
- 검색/검토 진행률과 삭제 진행률은 서로 분리되어 표시됩니다.

3. 삭제 후보 최종 선택
- 검색이 끝나면 삭제 후보 선택 창이 열립니다. 대량 개별 파일은 안전 그룹으로 묶고 목록을 분할 표시합니다.
- 기본 선택 항목을 그대로 쓰거나, 원하는 항목만 직접 선택/해제할 수 있습니다.
- [선택 항목 삭제 시작]을 눌러야만 실제 삭제가 진행됩니다.

4. 결과 확인
- [삭제/제외 결과 보기]에서 삭제 성공/삭제 제외/삭제 실패 항목을 모두 볼 수 있습니다.
- 삭제가 안 된 항목은 이유(실행 중 앱, 보호 정책, 서비스 제어 실패, 삭제 실패 등)까지 함께 기록됩니다.
- [리포트 저장]을 누르면 작업 요약 + 삭제/제외 결과 + 상세 로그와 선택 기능별 `feature_results.json`을 바탕화면에 저장합니다.
- [파일 분석 결과]에서는 최근 대용량·중복 분석을 검색·정렬하고 경로를 복사하거나 전체 CSV로 내보낼 수 있습니다. 이 화면은 읽기 전용이며 분석 결과를 삭제 후보로 자동 전환하지 않습니다.
- [진단 결과]에서는 보안 노출·Windows 시스템·저장장치 진단을 한 화면에서 검색·범위 필터하고 선택 내용을 복사하거나 CSV/JSON으로 내보낼 수 있습니다. 자동 복구·자동 삭제는 수행하지 않습니다.
- [격리·복원 센터]에서 격리 목록, 원래 경로, 보존 만료일을 확인하고 SHA-256 검증 후 복원할 수 있습니다. 보존 만료 항목의 영구 삭제도 별도 승인입니다.
- [운영 설정·예약]에서 한국어/English, 알림, 글자 배율, 예약 검토와 개인정보를 제외한 설정 내보내기를 관리합니다. 예약 검토는 자동 삭제·자동 격리를 하지 않습니다.

5. 실행 모드
- v3.7.2부터 별도의 관리자 모드와 관리자 모드 전환 버튼을 사용하지 않습니다.
- 모든 검사·정리 후보는 일반 실행 화면에서 선택·검토할 수 있습니다.
- 실제 실행 직전 안전정책과 현재 Windows 권한을 다시 확인하며, 시스템 보호 또는 서비스 제어 권한 때문에 수행할 수 없는 항목은 건너뛰고 결과에 사유를 표시합니다.
- 휴지통은 드라이브별 실제 항목·용량을 먼저 조회하고, 사용자가 선택한 드라이브만 비웁니다. DNS 캐시와 사용자 LOCALAPPDATA 폰트 캐시는 일반 권한에서 사용할 수 있습니다.

6. 주의사항
- Prefetch, WinSxS, SoftwareDistribution 전체, Windows.old, ProgramData 광역 삭제는 직접 삭제 대상이 아닙니다.
- 인쇄 대기열 정리는 현재 인쇄 작업이 없을 때만 실행하세요.
- Windows 업데이트 잔여 정리는 업데이트 직후가 아니라, 일정 시간이 지난 오래된 다운로드 캐시만 대상으로 합니다.
- 실행 중인 프로그램과 관련된 캐시/로그는 자동으로 제외될 수 있습니다.
- 저장장치 건강 진단은 장애를 확정하거나 자동 수리하는 기능이 아닙니다. 주의·즉시 백업 권고가 표시되면 먼저 중요 자료를 백업한 뒤 제조사 진단도구 또는 전문 점검을 사용하세요.
- 보안 노출 결과는 사용자가 출처·서명·필요성을 검토할 후보입니다. 결과만으로 파일을 삭제하거나 악성코드로 단정하지 않습니다.
- 성능 결과는 파일시스템·백그라운드 작업·암호화·인터페이스 영향을 받는 참고값이며, 반복 측정 추세와 저장장치 건강 진단을 함께 확인하세요.
- 검사 이력에는 저장장치 일련번호 원문을 저장하지 않고 비식별 해시와 핵심 변화 지표만 저장합니다.
"""

COLORS = {
    "bg": "#F5F7FA",
    "surface": "#FFFFFF",
    "panel": "#ECF2F8",
    "border": "#D4DEE9",
    "text": "#17324D",
    "muted": "#61768C",
    "primary": "#2B84E0",
    "primary_dark": "#165EA8",
    "accent": "#F3A533",
    "accent_dark": "#D97706",
    "success": "#1E915E",
    "warning": "#D95D0F",
    "idle": "#9CA9B8",
    "header": "#145DA8",
    "subheader": "#6E88A2",
}

SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "$windows.~bt",
    "config.msi",
    "recovery",
    "windowsapps",
}

SKIP_PROGRAM_KEYWORDS = [
    "redistributable",
    "runtime",
    "driver",
    "update",
    "security",
    "defender",
    "antivirus",
    ".net",
    "visual c++",
    "microsoft edge webview",
    "windows sdk",
]

CACHE_DIR_NAMES = {
    "cache",
    "code cache",
    "gpucache",
    "logs",
    "log",
    "crashdumps",
    "temp",
    "tmp",
    "shadercache",
    "d3dscache",
}

EXT_GROUPS = {
    ".iso": "디스크 이미지",
    ".zip": "압축 파일",
    ".7z": "압축 파일",
    ".rar": "압축 파일",
    ".mp4": "동영상",
    ".mkv": "동영상",
    ".avi": "동영상",
    ".mp3": "오디오",
    ".wav": "오디오",
    ".flac": "오디오",
    ".jpg": "이미지",
    ".jpeg": "이미지",
    ".png": "이미지",
    ".pdf": "문서",
    ".docx": "문서",
    ".xlsx": "문서",
    ".pptx": "문서",
    ".exe": "실행 파일",
    ".msi": "설치 파일",
}

SAFE_SYSTEM_SUBDIRS = [
    ("WINDIR", "Temp"),
    ("WINDIR", "Minidump"),
    ("WINDIR", os.path.join("Logs", "CBS")),
    ("WINDIR", os.path.join("ServiceProfiles", "NetworkService", "AppData", "Local", "Microsoft", "Windows", "DeliveryOptimization", "Cache")),
]
SAFE_PROGRAMDATA_SUBDIRS = [
    ("PROGRAMDATA", os.path.join("Microsoft", "Windows", "WER")),
    ("PROGRAMDATA", os.path.join("Microsoft", "Windows", "DeliveryOptimization", "Cache")),
]
SAFE_LOCALAPPDATA_SUBDIRS = [
    ("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "Explorer")),
    ("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "WER")),
    ("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "INetCache")),
    ("LOCALAPPDATA", "IconCache.db"),
    ("LOCALAPPDATA", "D3DSCache"),
    ("LOCALAPPDATA", "CrashDumps"),
    ("LOCALAPPDATA", "NVIDIA"),
    ("LOCALAPPDATA", "AMD"),
    ("LOCALAPPDATA", os.path.join("Mozilla", "Firefox", "Profiles")),
]

SELECTABLE_ALLOWED_ROOT_ENV_KEYS = ["LOCALAPPDATA"]
SELECTABLE_BLOCKED_FRAGMENTS = [
    os.path.normpath(os.path.join("Microsoft", "Windows")).lower(),
    os.path.normpath("Packages").lower(),
    os.path.normpath("Programs").lower(),
    os.path.normpath("WindowsApps").lower(),
    os.path.normpath("Installer").lower(),
    os.path.normpath("Package Cache").lower(),
]

AUTO_DELETE_MIN_AGE_SECONDS = {
    "temp": 6 * 60 * 60,
    "cache": 24 * 60 * 60,
    "dump": 7 * 24 * 60 * 60,
}

ORPHAN_ALLOWED_ROOT_ENV_KEYS = ["LOCALAPPDATA"]
ORPHAN_MIN_AGE_DAYS = 45
ORPHAN_MAX_SIZE_BYTES = 512 * 1024 * 1024
ORPHAN_MAX_ITEMS = 400
ORPHAN_RISKY_EXTENSIONS = {
    ".db", ".sqlite", ".sqlite3", ".json", ".ini", ".dat", ".config", ".xml", ".bak"
}

SELECTABLE_SCAN_MAX_DIRS = 2500
SELECTABLE_SCAN_MAX_SECONDS = 45.0
MAX_DIRECTORY_ITEMS_FOR_SIZE = 40_000

# v2.8.1 candidate grouping and bounded-size scan controls.
# Candidate sizing is an I/O-bound workload. Excessive parallelism can make a
# single physical disk slower and can starve the Windows desktop/antivirus I/O
# path, so the final size pass deliberately uses only a small worker pool.
SIZE_SCAN_MAX_WORKERS = 2
SIZE_SCAN_PER_CANDIDATE_MAX_SECONDS = 8.0
SIZE_SCAN_GLOBAL_MAX_SECONDS = 30.0
SIZE_SCAN_HEARTBEAT_SECONDS = 0.55
SIZE_SCAN_PROGRESS_EVERY_ITEMS = 64
SIZE_SCAN_SKIP_SCOPES = {"dns_cache_flush", "recycle_bin_safe", "print_job_user"}

# v2.8.1 UI responsiveness controls. Equivalent leaf candidates are grouped
# before sizing and the selection dialog renders rows in short Tk after() batches.
CANDIDATE_GROUP_MIN_ITEMS = 12
CANDIDATE_GROUP_MAX_MEMBERS = 20_000
CANDIDATE_DIALOG_BATCH_SIZE = 120
CANDIDATE_DIALOG_BATCH_BUDGET_SECONDS = 0.012
CANDIDATE_DIALOG_CHECKBOX_BATCH_SIZE = 180
SELECTABLE_CACHE_QUICK_SCAN_MAX_ITEMS = 5_000
SELECTABLE_CACHE_QUICK_SCAN_MAX_SECONDS = 0.75
SELECTABLE_CACHE_MIN_BYTES = 2 * 1024 * 1024

# v2.8.1 retains targeted user-owned package temp cleanup.
# Only children below well-known transient app-container folders are collected;
# the package root and application data roots are never deleted.
PACKAGE_TEMP_MIN_AGE_SECONDS = 7 * 24 * 60 * 60
PACKAGE_TEMP_MAX_PACKAGES = 400
PACKAGE_TEMP_RELATIVE_DIRS = (
    "TempState",
    os.path.join("LocalCache", "Temp"),
    os.path.join("AC", "Temp"),
)

# v3.0.0 ActiveX and disk-health controls.
ACTIVEX_LAST_USED_OLD_DAYS = 180
ACTIVEX_INSTALL_OLD_DAYS = 365
DISK_HEALTH_CHECK_TIMEOUT_SECONDS = 15 * 60
STORAGE_EVENT_LOOKBACK_DAYS = 30
STORAGE_EVENT_MAX_COUNT = 300
STORAGE_HISTORY_MAX_SNAPSHOTS = 36
CLEANUP_HISTORY_MAX_RUNS = 36
WORK_ACTIVITY_HISTORY_MAX_RUNS = 36
STORAGE_SPACE_OBSERVE_PERCENT = 15.0
STORAGE_SPACE_WARNING_PERCENT = 10.0
STORAGE_SPACE_CRITICAL_PERCENT = 5.0
STORAGE_SYSTEM_FREE_OBSERVE_GB = 30.0
STORAGE_SYSTEM_FREE_WARNING_GB = 20.0
STORAGE_SYSTEM_FREE_CRITICAL_GB = 10.0
STORAGE_TEMPERATURE_OBSERVE_C = 60
STORAGE_TEMPERATURE_WARNING_C = 70
STORAGE_TEMPERATURE_CRITICAL_C = 80
STORAGE_WEAR_OBSERVE_PERCENT = 80
STORAGE_WEAR_WARNING_PERCENT = 95

# v2.9.1 timed/non-blocking deletion controls.
# Large or failure-prone trees use a cooperative DirEntry walker so the worker
# can emit heartbeat progress and stop at a bounded candidate deadline. Small
# folders still use the OS fast path for throughput.
DELETE_CANDIDATE_MAX_SECONDS = 75.0
DELETE_HEARTBEAT_SECONDS = 1.0
DELETE_INTERNAL_PROGRESS_EVERY_ITEMS = 128
DELETE_PROGRESS_MIN_INTERVAL_SECONDS = 0.25
DELETE_FAST_PATH_ENABLED = True
DELETE_FAST_PATH_FALLBACK_ENABLED = True
DELETE_COOPERATIVE_THRESHOLD_BYTES = 8 * 1024 * 1024
DELETE_COOPERATIVE_ALWAYS_FOR_CONTENTS = True
# Directory trees are processed cooperatively by default. The previous small-tree
# shutil.rmtree fast path could still block the worker for several seconds when a
# nominally small folder contained thousands of zero-byte files or locked children.
# The cooperative DirEntry walker is single-pass, cancellation-aware and emits
# heartbeat progress, so it is the safer v2.9.1 default.
DELETE_COOPERATIVE_ALL_DIRECTORIES = True
SPECIAL_OPERATION_HEARTBEAT_SECONDS = 1.0
DELETE_TIMING_REPORT_ENABLED = True
DELETE_TIMING_TOP_N = 20
DELETE_TIMING_SLOW_STAGE_SECONDS = 1.0
PROCESS_SNAPSHOT_TIMEOUT_SECONDS = 4.0
PROCESS_SNAPSHOT_CACHE_SECONDS = 2.0
SERVICE_CONTROL_TIMEOUT_SECONDS = 8.0
SERVICE_WAIT_SECONDS = 8.0
SERVICE_POLL_SECONDS = 0.35

# v2.7.4 deletion log/UI stability controls.
# Keep the detailed delete result records, but avoid flooding the live Tk log with
# one line for every successfully deleted cache item.
DELETE_LOG_COMPACT_MODE = True
DELETE_LOG_PROGRESS_EVERY_ITEMS = 10
DELETE_LOG_PROGRESS_INTERVAL_SECONDS = 8.0
DELETE_LOG_PATH_MAX_CHARS = 96
UI_LOG_MAX_LINES = 1200
UI_LOG_TRIM_TO_LINES = 900
DELIVERY_OPTIMIZATION_SERVICES = ("DoSvc", "BITS")

# Manual service-backed maintenance features.
# These are never executed during scan. They are only presented as user-selectable
# candidates and run after final confirmation.
SAFE_SERVICE_CLEANUP_SUBDIRS = [
    ("WINDIR", os.path.join("System32", "spool", "PRINTERS")),
    ("WINDIR", os.path.join("SoftwareDistribution", "Download")),
    ("PROGRAMDATA", os.path.join("Microsoft", "Windows", "DeliveryOptimization", "Cache")),
    ("WINDIR", os.path.join("ServiceProfiles", "NetworkService", "AppData", "Local", "Microsoft", "Windows", "DeliveryOptimization", "Cache")),
]
PRINT_SPOOL_ROOT_REL = os.path.join("System32", "spool", "PRINTERS")
PRINT_SPOOL_ALLOWED_EXTENSIONS = {".spl", ".shd", ".tmp"}
PRINT_SPOOL_SERVICES = ("Spooler",)

WINDOWS_UPDATE_DOWNLOAD_CACHE_REL = os.path.join("SoftwareDistribution", "Download")
WINDOWS_UPDATE_CACHE_MIN_AGE_SECONDS = 7 * 24 * 60 * 60
WINDOWS_UPDATE_SERVICES = ("wuauserv", "BITS")

BROWSER_CACHE_RELATIVE_ROOTS = (
    os.path.join("Google", "Chrome", "User Data"),
    os.path.join("Microsoft", "Edge", "User Data"),
)
BROWSER_CACHE_PROFILE_DIR_NAMES = ("Default", "Guest Profile", "System Profile")
BROWSER_CACHE_PROFILE_PREFIXES = ("Profile ",)
BROWSER_CACHE_SUBDIRS = (
    "Cache",
    "Code Cache",
    "GPUCache",
    os.path.join("Service Worker", "CacheStorage"),
)
BROWSER_CACHE_MIN_AGE_SECONDS = 24 * 60 * 60

FONT_CACHE_SERVICES = ("FontCache",)
FONT_CACHE_LOCAL_SERVICE_REL = os.path.join("ServiceProfiles", "LocalService", "AppData", "Local", "FontCache")
FONT_CACHE_MIN_AGE_SECONDS = 24 * 60 * 60

# v3.4.0 commercial storage/security/performance controls. All limits are
# deliberately bounded so a background scan cannot become an unbounded stress
# test or a broad system-wide delete operation.
SPACE_RECOVERY_MAX_SECONDS = 18.0
SPACE_RECOVERY_MAX_CANDIDATE_ESTIMATES = 48
SPACE_RECOVERY_CANDIDATE_ESTIMATE_SECONDS = 0.35
SPACE_RECOVERY_TOP_CONSUMERS = 12
SPACE_RECOVERY_TOP_CONSUMER_DEPTH = 1
SPACE_RECOVERY_TOP_CONSUMER_MAX_ITEMS = 4_000
SECURITY_SCAN_MAX_SECONDS = 20.0
SECURITY_SCAN_MAX_FILES = 4_000
SECURITY_SCAN_MAX_FINDINGS = 80
SECURITY_SCAN_HASH_MAX_BYTES = 4 * 1024 * 1024
SECURITY_SCAN_ROOT_NAMES = ("Downloads", "Desktop")
SECURITY_SCAN_SUSPICIOUS_EXTENSIONS = {
    ".bat", ".cmd", ".com", ".dll", ".exe", ".hta", ".js", ".jse",
    ".lnk", ".msi", ".ps1", ".scr", ".sys", ".vbe", ".vbs", ".wsf",
}
SECURITY_SCAN_DEFENDER_TIMEOUT_SECONDS = 60 * 60
PERFORMANCE_SAMPLE_BYTES = 64 * 1024 * 1024
PERFORMANCE_MIN_FREE_BYTES = 256 * 1024 * 1024
PERFORMANCE_MAX_SAMPLE_BYTES = 128 * 1024 * 1024
PERFORMANCE_CHUNK_BYTES = 1024 * 1024
PERFORMANCE_TEST_TIMEOUT_SECONDS = 5 * 60
PERFORMANCE_HISTORY_MAX_SNAPSHOTS = 24

# v3.5.1 recovery and operations limits. Quarantine is explicit and separate
# from permanent deletion; scheduled runs always open a review-only session.
QUARANTINE_DEFAULT_RETENTION_DAYS = 30
QUARANTINE_MAX_RETENTION_DAYS = 3650
QUARANTINE_MAX_FILE_BYTES = 256 * 1024 * 1024
SCHEDULE_TASK_NAME = "Sunrise Cleaner - Scheduled Review"

# v3.6.0 per-drive cleanup contract. The drive-result panel may offer only
# bounded media optimization and explicit temporary/cache cleanup. It must not
# expose CHKDSK repair, SFC, recycle-bin emptying, or broad user-file deletion.
DRIVE_TEMP_CACHE_DIR_NAMES = (
    "cache", "caches", "code cache", "gpucache", "shadercache", "d3dscache",
    "temp", "tmp", ".cache",
)
DRIVE_TEMP_CACHE_BLOCKED_SEGMENTS = (
    "\\windows\\", "\\program files\\", "\\program files (x86)\\",
    "\\programdata\\", "\\users\\", "\\system volume information\\",
    "\\recovery\\", "\\windowsapps\\", "\\$recycle.bin\\",
)
DRIVE_TEMP_CACHE_MAX_DEPTH = 3
DRIVE_TEMP_CACHE_MAX_DIRS = 1800
DRIVE_TEMP_CACHE_MAX_CANDIDATES = 5000
DRIVE_TEMP_CACHE_MAX_SECONDS = 4.0
