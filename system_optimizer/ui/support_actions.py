from __future__ import annotations

import os
import tkinter.messagebox as mb
from datetime import datetime

from system_optimizer.core.support_bundle import create_support_bundle
from system_optimizer.core.quarantine import list_quarantine_items
from system_optimizer.core.schedule import schedule_summary
from system_optimizer.utils.paths import get_desktop_path
from system_optimizer.ui.state import ensure_operation_idle


def create_support_bundle_action(app) -> None:
    if not ensure_operation_idle(app):
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(get_desktop_path(), f"Sunrise_Cleaner_Support_{stamp}.zip")
    try:
        items = list_quarantine_items()
        created = create_support_bundle(
            path,
            extra_payload={
                "quarantine_count": len(items),
                "quarantine_bytes": sum(max(0, item.size_bytes) for item in items),
                "schedule": schedule_summary(),
                "language": str(getattr(app, "language_var", "ko").get()) if getattr(app, "language_var", None) is not None else "ko",
            },
        )
        app.logger.log(f"개인정보 제거형 지원 패키지 생성: {created}", "SUCCESS")
        mb.showinfo("지원 패키지 생성", f"개인정보를 제거한 지원 패키지를 만들었습니다.\n{created}")
    except Exception as exc:
        app.logger.log(f"지원 패키지 생성 실패: {exc}", "ERROR")
        mb.showerror("지원 패키지 생성 실패", str(exc))
