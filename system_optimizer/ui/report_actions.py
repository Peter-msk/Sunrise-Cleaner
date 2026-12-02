from __future__ import annotations

import os
from datetime import datetime
import tkinter.messagebox as mb

from system_optimizer.core.cleanup_report import build_deleted_records_text
from system_optimizer.core.report_export import export_report_bundle
from system_optimizer.ui.dialogs import show_text_window
from system_optimizer.utils.paths import get_desktop_path
from system_optimizer.ui.state import ensure_operation_idle


def show_deleted_records(app) -> None:
    show_text_window(app, "삭제/제외 결과 목록", build_deleted_records_text(app.last_records))


def save_report(app) -> None:
    if not ensure_operation_idle(app):
        return
    text = app.summary_text_cache.strip()
    if not text or "작업을 시작하려면" in text:
        mb.showwarning("경고", "저장할 리포트 내용이 없습니다.")
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(get_desktop_path(), f"Sunrise_Cleaner_Report_{stamp}.zip")
    try:
        created = export_report_bundle(
            path,
            summary_text=text + "\n\n" + build_deleted_records_text(app.last_records),
            log_text=app.logger.snapshot(),
            records=list(app.last_records),
            feature_results={
                "space_recovery": getattr(app, "last_space_recovery", None),
                "security_scan": getattr(app, "last_security_scan", None),
                "performance_test": getattr(app, "last_performance_result", None),
                "system_diagnostics": getattr(app, "last_system_diagnostics", None),
                "file_analysis": getattr(app, "last_file_analysis", None),
                "space_delta": getattr(app, "last_space_delta", None),
                "storage_diagnostics": getattr(app, "last_storage_diagnostics", None),
            },
        )
        mb.showinfo("내보내기 완료", f"TXT·JSON·CSV·로그 보고서 묶음을 저장했습니다.\n{created}")
    except Exception as exc:
        mb.showerror("내보내기 실패", str(exc))
