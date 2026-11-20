import re
import threading
from datetime import datetime
from typing import Dict, List, Optional

from system_optimizer.config import SKIP_PROGRAM_KEYWORDS
from system_optimizer.models import ProgramInfo

try:
    import winreg  # type: ignore
except ImportError:
    winreg = None

def parse_install_date(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        digits = re.sub(r"\D", "", str(value))
        if len(digits) >= 8:
            return datetime.strptime(digits[:8], "%Y%m%d")
    except Exception:
        pass
    return None

def analyze_programs(cancel_token: threading.Event) -> List[ProgramInfo]:
    if not winreg:
        return []
    registry_targets = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    programs: Dict[str, ProgramInfo] = {}
    for hkey, path in registry_targets:
        if cancel_token.is_set():
            break
        try:
            with winreg.OpenKey(hkey, path) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    if cancel_token.is_set():
                        break
                    try:
                        sub_name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, sub_name) as subkey:
                            try:
                                display_name = str(winreg.QueryValueEx(subkey, "DisplayName")[0]).strip()
                            except Exception:
                                continue
                            if not display_name or any(kw in display_name.lower() for kw in SKIP_PROGRAM_KEYWORDS):
                                continue
                            info = ProgramInfo(name=display_name, install_date=None)
                            try:
                                info.install_date = parse_install_date(str(winreg.QueryValueEx(subkey, "InstallDate")[0]))
                            except Exception:
                                pass
                            try:
                                info.version = str(winreg.QueryValueEx(subkey, "DisplayVersion")[0])
                            except Exception:
                                pass
                            try:
                                info.publisher = str(winreg.QueryValueEx(subkey, "Publisher")[0])
                            except Exception:
                                pass
                            try:
                                info.install_location = str(winreg.QueryValueEx(subkey, "InstallLocation")[0])
                            except Exception:
                                pass
                            key_name = display_name.lower()
                            current = programs.get(key_name)
                            if current is None or (current.install_date is None and info.install_date is not None) or len(info.install_location) > len(current.install_location):
                                programs[key_name] = info
                    except Exception:
                        pass
        except Exception:
            pass
    result = list(programs.values())
    result.sort(key=lambda x: x.install_date or datetime.max)
    return result
