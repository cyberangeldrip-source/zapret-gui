"""Entry point for Zapret GUI.

Ensures the process runs with administrator rights (WinDivert needs them),
then launches the PyQt6 application.
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

# Make sure ``app`` and ``ui`` packages are importable when frozen or run as a
# script from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _is_admin() -> bool:
    if not sys.platform.startswith("win"):
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_as_admin() -> bool:
    """Try to relaunch the current program elevated. Returns True if launched."""
    if not sys.platform.startswith("win"):
        return False
    try:
        if getattr(sys, "frozen", False):
            program = sys.executable
            params = " ".join(sys.argv[1:])
        else:
            program = sys.executable
            params = " ".join([f'"{a}"' for a in sys.argv])
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", program, params, None, 1
        )
        return rc > 32
    except Exception:
        return False


def main() -> int:
    if not _is_admin():
        # Relaunch elevated; if the user accepts UAC, this instance exits.
        if _relaunch_as_admin():
            return 0
        # Otherwise continue without admin \u2014 the engine will warn on start.

    from PyQt6.QtWidgets import QApplication, QMessageBox

    from app.config import AppConfig
    from ui.main_window import MainWindow

    # Safety net: in PyQt6 an unhandled exception in any slot/worker aborts the
    # whole process (the app "just closes"). Route exceptions to a log + dialog
    # instead so the window stays open.
    import traceback

    def _excepthook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            from app.config import default_data_dir
            log_path = default_data_dir() / "crash.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except Exception:
            pass
        try:
            QMessageBox.critical(None, "Zapret GUI", "\u041f\u0440\u043e\u0438\u0437\u043e\u0448\u043b\u0430 \u043e\u0448\u0438\u0431\u043a\u0430:\n\n" + str(exc_value))
        except Exception:
            pass

    sys.excepthook = _excepthook

    app = QApplication(sys.argv)
    app.setApplicationName("Zapret GUI")
    app.setQuitOnLastWindowClosed(False)
    try:
        from ui.main_window import app_icon
        _ic = app_icon()
        if not _ic.isNull():
            app.setWindowIcon(_ic)
    except Exception:
        pass

    config = AppConfig.load()
    # zapret is downloaded automatically on first run (MainWindow handles it).
    if False:
        QMessageBox.warning(
            None,
            "Zapret GUI",
            "\u041f\u0430\u043f\u043a\u0430 zapret \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u0430 \u0430\u0432\u0442\u043e\u043c\u0430\u0442\u0438\u0447\u0435\u0441\u043a\u0438. "
            "\u0423\u043a\u0430\u0436\u0438\u0442\u0435 \u0435\u0451 \u0432\u043e \u0432\u043a\u043b\u0430\u0434\u043a\u0435 \u00ab\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438\u00bb.",
        )

    minimized = "--minimized" in sys.argv
    win = MainWindow(config, start_minimized=minimized)
    if not minimized and not config.start_minimized:
        win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
