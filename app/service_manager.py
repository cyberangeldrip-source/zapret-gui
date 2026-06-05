"""Install / remove zapret as a Windows service.

We reuse Flowseal's own ``service.bat`` when present (it knows how to register
winws with the right WinDivert filters); otherwise we fall back to a direct
``sc create`` that launches a chosen strategy's .bat on boot.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Optional

IS_WINDOWS = sys.platform.startswith("win")
SERVICE_NAME = "zapret"
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


class ServiceManager:
    def __init__(self, zapret_dir: Path):
        self.zapret_dir = Path(zapret_dir)

    # --- helpers -----------------------------------------------------------
    def _service_bat(self) -> Optional[Path]:
        p = self.zapret_dir / "service.bat"
        return p if p.exists() else None

    def _run(self, args, **kw) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=_NO_WINDOW,
            **kw,
        )

    # --- status ------------------------------------------------------------
    def is_installed(self) -> bool:
        if not IS_WINDOWS:
            return False
        res = self._run(["sc", "query", SERVICE_NAME])
        return "SERVICE_NAME" in (res.stdout or "") or res.returncode == 0

    def is_running(self) -> bool:
        if not IS_WINDOWS:
            return False
        res = self._run(["sc", "query", SERVICE_NAME])
        return "RUNNING" in (res.stdout or "")

    def status_text(self) -> str:
        if not IS_WINDOWS:
            return "\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u043e \u0442\u043e\u043b\u044c\u043a\u043e \u0432 Windows"
        if not self.is_installed():
            return "\u043d\u0435 \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430"
        return "\u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442" if self.is_running() else "\u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430"

    # --- install / remove --------------------------------------------------
    def install(self, strategy=None) -> str:
        """Install zapret as an autostart Windows service running winws.exe.

        We no longer ship Flowseal's service.bat (all .bat are deleted after
        conversion), so we register winws.exe with the selected strategy's
        arguments directly via ``sc create``.
        """
        if not IS_WINDOWS:
            return "\u0421\u043b\u0443\u0436\u0431\u0430 \u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0430 \u0442\u043e\u043b\u044c\u043a\u043e \u0432 Windows."
        sbat = self._service_bat()
        if sbat is not None:
            res = self._run(["cmd", "/c", str(sbat), "install"], cwd=str(self.zapret_dir))
            return (res.stdout or "") + (res.stderr or "") or "\u0421\u043b\u0443\u0436\u0431\u0430 \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430."
        # Normal case: no service.bat. Register winws.exe + the strategy args.
        winws = self.zapret_dir / "bin" / "winws.exe"
        if not winws.exists():
            return "\u041d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d winws.exe \u0434\u043b\u044f \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043a\u0438 \u0441\u043b\u0443\u0436\u0431\u044b."
        args = list(getattr(strategy, "args", None) or [])
        if not args:
            return "\u041d\u0435 \u0432\u044b\u0431\u0440\u0430\u043d\u0430 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u0434\u043b\u044f \u0441\u043b\u0443\u0436\u0431\u044b."
        bin_path = '"' + str(winws) + '" ' + " ".join(args)
        # Replace any previous registration so a new strategy takes effect.
        self._run(["sc", "stop", SERVICE_NAME])
        self._run(["sc", "delete", SERVICE_NAME])
        res = self._run([
            "sc", "create", SERVICE_NAME,
            "binPath=", bin_path,
            "start=", "auto",
            "DisplayName=", "Zapret DPI bypass",
        ])
        out = (res.stdout or "") + (res.stderr or "")
        start = self._run(["sc", "start", SERVICE_NAME])
        out += (start.stdout or "") + (start.stderr or "")
        return out or "\u0421\u043b\u0443\u0436\u0431\u0430 \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430."

    def stop(self) -> str:
        """Stop the running service (without removing it)."""
        if not IS_WINDOWS:
            return "\u0421\u043b\u0443\u0436\u0431\u0430 \u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0430 \u0442\u043e\u043b\u044c\u043a\u043e \u0432 Windows."
        sbat = self._service_bat()
        if sbat is not None:
            res = self._run(["cmd", "/c", str(sbat), "stop"], cwd=str(self.zapret_dir))
            out = (res.stdout or "") + (res.stderr or "")
            if out.strip():
                return out
        res = self._run(["sc", "stop", SERVICE_NAME])
        return (res.stdout or "") + (res.stderr or "") or "\u0421\u043b\u0443\u0436\u0431\u0430 \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430."

    def remove(self) -> str:
        if not IS_WINDOWS:
            return "\u0421\u043b\u0443\u0436\u0431\u0430 \u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0430 \u0442\u043e\u043b\u044c\u043a\u043e \u0432 Windows."
        sbat = self._service_bat()
        if sbat is not None:
            res = self._run(["cmd", "/c", str(sbat), "remove"], cwd=str(self.zapret_dir))
            return (res.stdout or "") + (res.stderr or "") or "\u0421\u043b\u0443\u0436\u0431\u0430 \u0443\u0434\u0430\u043b\u0435\u043d\u0430."
        self._run(["sc", "stop", SERVICE_NAME])
        res = self._run(["sc", "delete", SERVICE_NAME])
        return (res.stdout or "") + (res.stderr or "")
