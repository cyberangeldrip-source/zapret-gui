"""Qt worker objects that run blocking tasks off the UI thread."""
from __future__ import annotations

from typing import List

from PyQt6.QtCore import QObject, pyqtSignal

from app.auto_selector import AutoSelectResult, AutoSelector
from app.strategy_manager import Strategy


class AutoSelectWorker(QObject):
    """Runs AutoSelector.run() in a QThread and emits progress/results."""

    progress = pyqtSignal(int, int, str, str)  # index, total, name, phase
    log = pyqtSignal(str)
    finished = pyqtSignal(object)  # AutoSelectResult

    def __init__(
        self, selector: AutoSelector, strategies: List[Strategy], mode: str = "working"
    ):
        super().__init__()
        self._selector = selector
        self._strategies = strategies
        self._mode = mode

    def run(self) -> None:
        def on_progress(idx: int, total: int, strat: Strategy, phase: str) -> None:
            self.progress.emit(idx, total, strat.name, phase)

        result: AutoSelectResult = self._selector.run(
            self._strategies, on_progress, self._mode
        )
        self.finished.emit(result)

    def cancel(self) -> None:
        self._selector.cancel()


class UpdateCheckWorker(QObject):
    """Checks GitHub for a newer strategy release."""

    finished = pyqtSignal(object)  # ReleaseInfo or None

    def __init__(self, zapret_dir):
        super().__init__()
        self._zapret_dir = zapret_dir

    def run(self) -> None:
        from app import updater

        rel = updater.update_available(self._zapret_dir)
        self.finished.emit(rel)


class CheckWorker(QObject):
    """Runs a one-off connectivity check off the UI thread."""

    finished = pyqtSignal(object)  # CheckResult

    def __init__(self, timeout: float):
        super().__init__()
        self._timeout = timeout

    def run(self) -> None:
        from app.connectivity import check

        self.finished.emit(check(self._timeout))


class BootstrapWorker(QObject):
    """Downloads the Flowseal zapret bundle on first run, off the UI thread."""

    progress = pyqtSignal(str)
    finished = pyqtSignal(str)  # "ok" or an error message

    def __init__(self, zapret_dir):
        super().__init__()
        self._zapret_dir = zapret_dir

    def run(self) -> None:
        from app import bootstrap

        msg = bootstrap.ensure_zapret(
            self._zapret_dir, progress_cb=lambda m: self.progress.emit(m)
        )
        self.finished.emit(msg)


class UpdateApplyWorker(QObject):
    """Downloads the latest Flowseal release and applies it off the UI thread.

    After extraction the updater converts the new .bat into our catalog and
    deletes the .bat, so the engine keeps running straight from the catalog.
    """

    progress = pyqtSignal(str)
    finished = pyqtSignal(str)

    def __init__(self, zapret_dir, release=None):
        super().__init__()
        self._zapret_dir = zapret_dir
        self._release = release

    def run(self) -> None:
        # Anything that escapes here would crash the whole PyQt6 app, so we
        # always turn failures into a finished() message instead.
        try:
            from app import updater

            rel = self._release or updater.latest_release()
            if rel is None:
                self.finished.emit(
                    "\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u043e\u043b\u0443\u0447\u0438\u0442\u044c \u0440\u0435\u043b\u0438\u0437 \u0441 GitHub. \u041f\u0440\u043e\u0432\u0435\u0440\u044c\u0442\u0435 \u0438\u043d\u0442\u0435\u0440\u043d\u0435\u0442."
                )
                return
            msg = updater.download_and_apply(
                rel, self._zapret_dir, on_status=lambda m: self.progress.emit(m)
            )
            self.finished.emit(msg)
        except Exception as exc:  # noqa: BLE001
            self.finished.emit("\u041e\u0448\u0438\u0431\u043a\u0430 \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u044f: " + str(exc))
