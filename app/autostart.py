"""Launch the GUI together with Windows.

Uses the per-user Run registry key. Because the app needs admin rights, we also
expose a Task Scheduler variant that runs with highest privileges (no UAC
prompt at logon).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE = "ZapretGUI"
TASK_NAME = "ZapretGUI_Autostart"
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def _exe_command(minimized: bool) -> str:
    exe = sys.executable
    if getattr(sys, "frozen", False):
        cmd = f'"{exe}"'
    else:
        script = str(Path(__file__).resolve().parent.parent / "main.py")
        cmd = f'"{exe}" "{script}"'
    if minimized:
        cmd += " --minimized"
    return cmd


# --- registry Run key ------------------------------------------------------
def is_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import winreg  # type: ignore

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_VALUE)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def enable(minimized: bool = False) -> None:
    if not IS_WINDOWS:
        return
    import winreg  # type: ignore

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, APP_VALUE, 0, winreg.REG_SZ, _exe_command(minimized))


def disable() -> None:
    if not IS_WINDOWS:
        return
    import winreg  # type: ignore

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, APP_VALUE)
    except FileNotFoundError:
        pass
    except OSError:
        pass


# --- Task Scheduler (admin, no UAC prompt at logon) ------------------------
def enable_task(minimized: bool = False) -> str:
    """Create a logon task that runs the GUI with highest privileges."""
    if not IS_WINDOWS:
        return "\u0422\u043e\u043b\u044c\u043a\u043e \u0434\u043b\u044f Windows."
    res = subprocess.run(
        [
            "schtasks", "/Create", "/TN", TASK_NAME,
            "/TR", _exe_command(minimized),
            "/SC", "ONLOGON", "/RL", "HIGHEST", "/F",
        ],
        capture_output=True, text=True, encoding="utf-8", errors="ignore",
        creationflags=_NO_WINDOW,
    )
    return (res.stdout or "") + (res.stderr or "")


def disable_task() -> str:
    if not IS_WINDOWS:
        return "\u0422\u043e\u043b\u044c\u043a\u043e \u0434\u043b\u044f Windows."
    res = subprocess.run(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        capture_output=True, text=True, encoding="utf-8", errors="ignore",
        creationflags=_NO_WINDOW,
    )
    return (res.stdout or "") + (res.stderr or "")
