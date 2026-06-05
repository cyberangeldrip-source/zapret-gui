"""Main application window: Home / Settings / Strategy (list + editor + logs)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import (
    Qt, QThread, QTimer, QPropertyAnimation, QEasingCurve, pyqtSignal,
)
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
    QGraphicsDropShadowEffect, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app import autostart, bootstrap, editor as editor_mod
from app.auto_selector import AutoSelectResult, AutoSelector
from app.config import AppConfig
from app.process_runner import ProcessRunner
from app.service_manager import ServiceManager
from app.strategy_manager import Strategy, StrategyManager
from .theme import DARK_QSS, GradientBackground
from .tray import Tray
from .workers import AutoSelectWorker, BootstrapWorker, CheckWorker, UpdateCheckWorker


def app_icon_path() -> str:
    """Locate the bundled application icon (.ico preferred, .png fallback).

    Works both from source (ui/assets) and when frozen by PyInstaller
    (sys._MEIPASS/ui/assets).
    """
    names = ("app.ico", "app_icon.png")
    roots = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass) / "ui" / "assets")
        roots.append(Path(meipass) / "assets")
    here = Path(__file__).resolve().parent
    roots.append(here / "assets")
    for root in roots:
        for name in names:
            cand = root / name
            try:
                if cand.is_file():
                    return str(cand)
            except OSError:
                pass
    return ""


def app_icon() -> QIcon:
    path = app_icon_path()
    return QIcon(path) if path else QIcon()


class MainWindow(QMainWindow):
    # Signals let worker threads update the GUI safely (Qt requires widget
    # access from the GUI thread only).
    engine_log = pyqtSignal(str)
    engine_exited = pyqtSignal(int, str)

    def __init__(self, config: AppConfig, start_minimized: bool = False):
        super().__init__()
        self.config = config
        self.zapret_dir = config.managed_zapret_dir()
        self.manager = StrategyManager(self.zapret_dir)
        self.service = ServiceManager(self.zapret_dir)
        self.runner = self._make_runner()
        self._auto_thread: Optional[QThread] = None
        self._auto_worker: Optional[AutoSelectWorker] = None
        self._update_thread: Optional[QThread] = None
        self._check_thread: Optional[QThread] = None
        self._bootstrap_thread: Optional[QThread] = None
        self._force_quit = False
        self._user_stop = False

        self.setWindowTitle("Zapret GUI")
        _icon = app_icon()
        if not _icon.isNull():
            self.setWindowIcon(_icon)
            QApplication.setWindowIcon(_icon)
        self.resize(900, 680)
        self.setMinimumSize(760, 600)
        self.setStyleSheet(DARK_QSS)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setDrawBase(False)
        self._bg = GradientBackground()
        _bg_layout = QVBoxLayout(self._bg)
        _bg_layout.setContentsMargins(0, 0, 0, 0)
        _bg_layout.addWidget(self.tabs)
        self.setCentralWidget(self._bg)
        self.tabs.addTab(self._build_home_tab(), "\u0413\u043b\u0430\u0432\u043d\u0430\u044f")
        self.tabs.addTab(self._build_settings_tab(), "\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438")
        self.tabs.addTab(self._build_strategy_tab(), "\u0421\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f")
        self.tabs.addTab(self._build_games_tab(), "\u0418\u0433\u0440\u044b \u0438 \u0441\u0435\u0440\u0432\u0438\u0441\u044b")

        # Wire thread-safe signals now that the widgets exist.
        self.engine_log.connect(self._append_log)
        self.engine_exited.connect(self._on_engine_exited)

        self.tray = Tray(self)
        self.tray.show()

        self.reload_strategies()
        self._refresh_status()
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._refresh_status)
        self._status_timer.start(2000)

        # Extract bundled zapret files on first run, then refresh the list.
        QTimer.singleShot(0, self._ensure_ready)

        if config.check_updates_on_launch:
            QTimer.singleShot(3000, self.check_updates_async)
        if start_minimized or config.start_minimized:
            QTimer.singleShot(0, self.hide)

    # ------------------------------------------------------------- runner
    def _make_runner(self) -> ProcessRunner:
        """Build a ProcessRunner whose callbacks marshal back to the GUI thread."""
        return ProcessRunner(
            self.manager.winws_path(),
            log_cb=lambda m: self.engine_log.emit(m),
            on_exit=lambda code, tail: self.engine_exited.emit(code, tail),
        )

    def _apply_user_lists(self) -> None:
        """Write include/exclude user lists from the saved selections."""
        try:
            from app import exclusions

            exclusions.apply_lists(
                self.zapret_dir,
                include_presets=self.config.include_presets or [],
                include_custom=self.config.include_custom or [],
                exclude_presets=self.config.exclude_presets or [],
                exclude_custom=self.config.exclude_custom or [],
            )
        except Exception:
            pass

    def _restart_engine_if_running(self) -> None:
        """Reload winws so changed user lists take effect immediately."""
        try:
            if self.runner.is_running():
                strat = self.runner.current_strategy or self._current_strategy()
                if strat is not None:
                    self._user_stop = False
                    self.runner.start(strat)
                    self._refresh_status()
        except Exception:
            pass

    def _toggle_service(self, kind: str, sid: str, enabled: bool) -> None:
        field_name = "include_presets" if kind == "include" else "exclude_presets"
        cur = list(getattr(self.config, field_name) or [])
        if enabled and sid not in cur:
            cur.append(sid)
        elif not enabled and sid in cur:
            cur.remove(sid)
        setattr(self.config, field_name, cur)
        self.config.save()
        self._apply_user_lists()
        self._restart_engine_if_running()

    def _set_custom_domains(self, kind: str, text: str) -> None:
        field_name = "include_custom" if kind == "include" else "exclude_custom"
        domains = [p for p in text.replace(",", " ").replace(";", " ").split() if p]
        setattr(self.config, field_name, domains)
        self.config.save()
        self._apply_user_lists()
        self._restart_engine_if_running()

    def _build_list_group(self, kind: str, title_text: str):
        from app import exclusions

        box = QGroupBox(title_text)
        gl = QVBoxLayout(box)
        sel = set(
            (
                self.config.include_presets
                if kind == "include"
                else self.config.exclude_presets
            )
            or []
        )
        for svc in exclusions.SERVICES:
            cb = QCheckBox(svc.name)
            cb.setChecked(svc.id in sel)
            cb.setToolTip(svc.description)
            cb.toggled.connect(
                lambda checked, k=kind, sid=svc.id: self._toggle_service(k, sid, checked)
            )
            gl.addWidget(cb)
        lbl = QLabel("\u0421\u0432\u043e\u0438 \u0434\u043e\u043c\u0435\u043d\u044b (\u0447\u0435\u0440\u0435\u0437 \u0437\u0430\u043f\u044f\u0442\u0443\u044e):")
        lbl.setObjectName("muted")
        gl.addWidget(lbl)
        edit = QLineEdit()
        custom = (
            self.config.include_custom
            if kind == "include"
            else self.config.exclude_custom
        ) or []
        edit.setText(", ".join(custom))
        edit.setPlaceholderText("example.com, site.org")
        edit.editingFinished.connect(
            lambda e=edit, k=kind: self._set_custom_domains(k, e.text())
        )
        gl.addWidget(edit)
        return box

    def _build_games_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(12)

        title = QLabel("\u0418\u0433\u0440\u044b \u0438 \u0441\u0435\u0440\u0432\u0438\u0441\u044b")
        title.setObjectName("h1")
        lay.addWidget(title)

        sub = QLabel(
            "\u041e\u0442\u043c\u0435\u0442\u044c \u0441\u0435\u0440\u0432\u0438\u0441, \u0447\u0442\u043e\u0431\u044b \u043e\u0431\u0445\u043e\u0434 \u0435\u0433\u043e \u041d\u0415 \u0442\u0440\u043e\u0433\u0430\u043b "
            "(\u0435\u0441\u043b\u0438 \u0438\u0433\u0440\u0430/\u043a\u043b\u0438\u0435\u043d\u0442 \u043b\u043e\u043c\u0430\u0435\u0442\u0441\u044f) \u0438\u043b\u0438, \u043d\u0430\u043e\u0431\u043e\u0440\u043e\u0442, "
            "\u043f\u0440\u0438\u043c\u0435\u043d\u044f\u043b\u0441\u044f \u043a \u043d\u0435\u043c\u0443. \u041c\u043e\u0436\u043d\u043e \u0434\u043e\u0431\u0430\u0432\u0438\u0442\u044c \u0441\u0432\u043e\u0438 \u0434\u043e\u043c\u0435\u043d\u044b."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        lay.addWidget(
            self._build_list_group(
                "exclude",
                "\u041d\u0435 \u0442\u0440\u043e\u0433\u0430\u0442\u044c \u043e\u0431\u0445\u043e\u0434\u043e\u043c (\u0438\u0441\u043a\u043b\u044e\u0447\u0435\u043d\u0438\u044f)",
            )
        )
        lay.addWidget(
            self._build_list_group(
                "include",
                "\u041f\u0440\u0438\u043c\u0435\u043d\u044f\u0442\u044c \u043e\u0431\u0445\u043e\u0434",
            )
        )

        note = QLabel(
            "\u0418\u0437\u043c\u0435\u043d\u0435\u043d\u0438\u044f \u0441\u043e\u0445\u0440\u0430\u043d\u044f\u044e\u0442\u0441\u044f \u0441\u0440\u0430\u0437\u0443. \u0415\u0441\u043b\u0438 zapret \u0432\u043a\u043b\u044e\u0447\u0451\u043d \u2014 "
            "\u043e\u043d \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u0441\u044f \u0430\u0432\u0442\u043e\u043c\u0430\u0442\u0438\u0447\u0435\u0441\u043a\u0438."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        lay.addStretch(1)
        return w

    # --------------------------------------------------------- bootstrap
    def _ensure_ready(self) -> None:
        """Make sure zapret files exist; extract the bundled copy on first run."""
        try:
            if bootstrap.is_installed(self.zapret_dir):
                bootstrap.ensure_user_lists(self.zapret_dir)
                self._apply_user_lists()
                self.reload_strategies()
                self._refresh_status()
                return
        except Exception:
            pass
        self._start_bootstrap()

    def _start_bootstrap(self) -> None:
        if self._bootstrap_thread is not None:
            return
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)  # indeterminate
        self.progress_label.setText("\u041f\u043e\u0434\u0433\u043e\u0442\u043e\u0432\u043a\u0430 \u0444\u0430\u0439\u043b\u043e\u0432 zapret...")
        self._set_busy(True)
        worker = BootstrapWorker(self.zapret_dir)
        thread = QThread(self)
        self._bootstrap_worker = worker
        self._bootstrap_thread = thread
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self.progress_label.setText)
        worker.progress.connect(self._append_log)
        worker.finished.connect(self._on_bootstrap_finished)
        thread.start()

    def _on_bootstrap_finished(self, result: str) -> None:
        if self._bootstrap_thread is not None:
            self._bootstrap_thread.quit()
            self._bootstrap_thread.wait()
            self._bootstrap_thread = None
            self._bootstrap_worker = None
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        self._set_busy(False)
        # Re-point managers at the now-populated zapret dir.
        self.manager = StrategyManager(self.zapret_dir)
        self.service = ServiceManager(self.zapret_dir)
        self.runner = self._make_runner()
        if result == "ok":
            try:
                bootstrap.ensure_user_lists(self.zapret_dir)
                self._apply_user_lists()
            except Exception:
                pass
            self.progress_label.setText("\u0424\u0430\u0439\u043b\u044b zapret \u0433\u043e\u0442\u043e\u0432\u044b.")
            self.reload_strategies()
        else:
            self.progress_label.setText("\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u043e\u0434\u0433\u043e\u0442\u043e\u0432\u0438\u0442\u044c zapret: " + result)
            QMessageBox.warning(
                self, "Zapret",
                "\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u043e\u0434\u0433\u043e\u0442\u043e\u0432\u0438\u0442\u044c \u0444\u0430\u0439\u043b\u044b zapret: " + result + ". \u041f\u0430\u043f\u043a\u0443 \u043c\u043e\u0436\u043d\u043e \u0443\u043a\u0430\u0437\u0430\u0442\u044c \u0432\u0440\u0443\u0447\u043d\u0443\u044e \u0432\u043e \u0432\u043a\u043b\u0430\u0434\u043a\u0435 \u00ab\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438\u00bb.",
            )
        # Reflect the resolved dir in the settings field.
        try:
            self.dir_edit.setText(str(self.zapret_dir))
        except Exception:
            pass
        self._refresh_status()

    def _require_installed(self) -> bool:
        """Block engine start until zapret files are present; seed user lists."""
        try:
            if not bootstrap.is_installed(self.zapret_dir):
                QMessageBox.information(
                    self, "Zapret",
                    "\u0424\u0430\u0439\u043b\u044b zapret \u0435\u0449\u0451 \u043d\u0435 \u0433\u043e\u0442\u043e\u0432\u044b. \u0418\u0434\u0451\u0442 \u043f\u043e\u0434\u0433\u043e\u0442\u043e\u0432\u043a\u0430, \u043f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u0447\u0435\u0440\u0435\u0437 \u043d\u0435\u0441\u043a\u043e\u043b\u044c\u043a\u043e \u0441\u0435\u043a\u0443\u043d\u0434.",
                )
                self._ensure_ready()
                return False
            bootstrap.ensure_user_lists(self.zapret_dir)
        except Exception:
            pass
        return True

    # ------------------------------------------------------------------ tabs
    def _build_home_tab(self) -> QWidget:
        w = QWidget()
        w.setObjectName("homeRoot")
        root = QVBoxLayout(w)
        root.setContentsMargins(28, 22, 28, 30)
        root.setSpacing(14)

        root.addStretch(2)

        # --- central ON/OFF power button ---
        power_row = QHBoxLayout()
        power_row.addStretch(1)
        self.btn_toggle = QPushButton("\u23fb")
        self.btn_toggle.setObjectName("powerBtn")
        self.btn_toggle.setProperty("running", "false")
        self.btn_toggle.setToolTip(
            "\u0412\u043a\u043b/\u0432\u044b\u043a\u043b \u2014 \u0430\u0432\u0442\u043e\u043c\u0430\u0442\u0438\u0447\u0435\u0441\u043a\u0438 \u043f\u043e\u0434\u0431\u0438\u0440\u0430\u0435\u0442 \u0440\u0430\u0431\u043e\u0447\u0443\u044e \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044e"
        )
        self.btn_toggle.clicked.connect(self.power_toggle)
        power_row.addWidget(self.btn_toggle)
        power_row.addStretch(1)
        root.addLayout(power_row)

        # Glow effect around the power button (animated when running).
        self._glow = QGraphicsDropShadowEffect(self)
        self._glow.setOffset(0, 0)
        self._glow.setColor(QColor(150, 90, 240))
        self._glow.setBlurRadius(26)
        self.btn_toggle.setGraphicsEffect(self._glow)
        self._glow_anim = QPropertyAnimation(self._glow, b"blurRadius", self)
        self._glow_anim.setDuration(1200)
        self._glow_anim.setStartValue(20)
        self._glow_anim.setKeyValueAt(0.5, 52)
        self._glow_anim.setEndValue(20)
        self._glow_anim.setLoopCount(-1)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.InOutSine)

        # --- status pill ---
        pill_row = QHBoxLayout()
        pill_row.addStretch(1)
        self.status_pill = QFrame()
        self.status_pill.setObjectName("statusPill")
        pill = QHBoxLayout(self.status_pill)
        pill.setContentsMargins(16, 6, 18, 6)
        pill.setSpacing(8)
        self.status_dot = QLabel("\u25cf")
        self.status_dot.setObjectName("statusDot")
        self.status_dot.setStyleSheet("color: #ff5c6c;")
        self.status_label = QLabel("\u043e\u0442\u043a\u043b\u044e\u0447\u0435\u043d\u043e")
        self.status_label.setObjectName("statusText")
        pill.addWidget(self.status_dot)
        pill.addWidget(self.status_label)
        pill_row.addWidget(self.status_pill)
        pill_row.addStretch(1)
        root.addLayout(pill_row)

        root.addStretch(2)

        # --- bottom: action buttons + running strategy / log ---
        bottom = QHBoxLayout()
        bottom.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(12)
        self.btn_auto = QPushButton("\u0410\u0432\u0442\u043e\u043f\u043e\u0434\u0431\u043e\u0440")
        self.btn_auto.setObjectName("gradBtn")
        self.btn_auto.setToolTip("\u041f\u043e\u0434\u043e\u0431\u0440\u0430\u0442\u044c \u043b\u0443\u0447\u0448\u0443\u044e \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044e \u0438\u0437 \u0440\u0430\u0431\u043e\u0447\u0438\u0445")
        self.btn_auto.clicked.connect(lambda: self.start_auto_select("best"))
        self.btn_check = QPushButton("\u0422\u0435\u0441\u0442 \u043e\u0431\u0445\u043e\u0434\u0430")
        self.btn_check.setObjectName("gradBtn")
        self.btn_check.setToolTip("\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0434\u043e\u0441\u0442\u0443\u043f \u043a YouTube \u0438 Discord")
        self.btn_check.clicked.connect(self.manual_check)
        self.btn_auto_cancel = QPushButton("\u041e\u0442\u043c\u0435\u043d\u0438\u0442\u044c \u043f\u043e\u0434\u0431\u043e\u0440")
        self.btn_auto_cancel.setObjectName("ghostBtn")
        self.btn_auto_cancel.clicked.connect(self._cancel_auto_select)
        self.btn_auto_cancel.setVisible(False)
        left.addWidget(self.btn_auto)
        left.addWidget(self.btn_check)
        left.addWidget(self.btn_auto_cancel)
        left.addStretch(1)
        bottom.addLayout(left, 0)

        # Hidden mode buttons kept so the auto-select logic stays intact.
        self.btn_auto_best = QPushButton("best", w)
        self.btn_auto_best.setVisible(False)
        self.btn_auto_best.clicked.connect(lambda: self.start_auto_select("best"))
        self.btn_auto_work = QPushButton("working", w)
        self.btn_auto_work.setVisible(False)
        self.btn_auto_work.clicked.connect(lambda: self.start_auto_select("working"))

        # Running strategy + log box.
        self.run_box = QFrame()
        self.run_box.setObjectName("runBox")
        rb = QVBoxLayout(self.run_box)
        rb.setContentsMargins(16, 14, 16, 16)
        rb.setSpacing(10)
        run_title = QLabel("\u0417\u0430\u043f\u0443\u0449\u0435\u043d\u043d\u0430\u044f \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f:")
        run_title.setObjectName("runTitle")
        run_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        rb.addWidget(run_title)
        self.run_field = QLineEdit("\u2014")
        self.run_field.setObjectName("runField")
        self.run_field.setReadOnly(True)
        rb.addWidget(self.run_field)
        self.home_log = QTextEdit()
        self.home_log.setObjectName("homeLog")
        self.home_log.setReadOnly(True)
        # Allow the log (and therefore the whole bottom block) to shrink on a
        # small window so the cards never spill past the bottom edge.
        self.home_log.setMinimumHeight(48)
        rb.addWidget(self.home_log, 1)
        bottom.addWidget(self.run_box, 1)

        # Push the whole bottom row of cards down ~1 cm.
        root.addSpacing(38)
        root.addLayout(bottom, 2)

        # Progress + caption (auto-select / update feedback).
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        root.addWidget(self.progress)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("muted")
        self.progress_label.setWordWrap(True)
        root.addWidget(self.progress_label)

        # Keep clearance below the cards so they never reach the bottom frame.
        root.addStretch(1)

        # Hidden compatibility label for service status text.
        self.svc_inline = QLabel("", w)
        self.svc_inline.setObjectName("muted")
        self.svc_inline.setVisible(False)

        return w

    def _toggle_exclusion(self, preset_id: str, enabled: bool) -> None:
        current = list(self.config.excluded_presets or [])
        if enabled and preset_id not in current:
            current.append(preset_id)
        elif not enabled and preset_id in current:
            current.remove(preset_id)
        self.config.excluded_presets = current
        self.config.save()
        # If the engine is already running, restart it so the change applies now.
        try:
            if self.runner.is_running():
                strat = self.runner.current_strategy or self._current_strategy()
                if strat is not None:
                    self._user_stop = False
                    self.runner.start(strat)
                    self._refresh_status()
        except Exception:
            pass

    def _build_exclusions_tab(self) -> QWidget:
        from app import exclusions

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(12)

        title = QLabel("\u0418\u0441\u043a\u043b\u044e\u0447\u0435\u043d\u0438\u044f")
        title.setObjectName("h1")
        lay.addWidget(title)

        sub = QLabel(
            "\u0412\u044b\u0431\u0440\u0430\u043d\u043d\u044b\u0435 \u0441\u0435\u0440\u0432\u0438\u0441\u044b \u043d\u0435 \u0431\u0443\u0434\u0443\u0442 "
            "\u043e\u0431\u0440\u0430\u0431\u0430\u0442\u044b\u0432\u0430\u0442\u044c\u0441\u044f \u043e\u0431\u0445\u043e\u0434\u043e\u043c \u2014 zapret "
            "\u0438\u0445 \u043d\u0435 \u0442\u0440\u043e\u0433\u0430\u0435\u0442. \u0423\u0434\u043e\u0431\u043d\u043e, \u0435\u0441\u043b\u0438 \u0438\u0437-\u0437\u0430 "
            "\u043e\u0431\u0445\u043e\u0434\u0430 \u043b\u043e\u043c\u0430\u044e\u0442\u0441\u044f \u0438\u0433\u0440\u044b \u0438\u043b\u0438 \u043a\u043b\u0438\u0435\u043d\u0442\u044b."
        )
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        box = QGroupBox("\u041f\u0440\u0435\u0441\u0435\u0442\u044b")
        gl = QVBoxLayout(box)
        enabled = set(self.config.excluded_presets or [])
        self._excl_checks = {}
        for preset in exclusions.PRESETS:
            cb = QCheckBox(preset.name)
            cb.setChecked(preset.id in enabled)
            cb.toggled.connect(
                lambda checked, pid=preset.id: self._toggle_exclusion(pid, checked)
            )
            gl.addWidget(cb)
            if preset.description:
                d = QLabel(preset.description)
                d.setObjectName("muted")
                d.setWordWrap(True)
                d.setContentsMargins(26, 0, 0, 6)
                gl.addWidget(d)
            self._excl_checks[preset.id] = cb
        lay.addWidget(box)

        note = QLabel(
            "\u0418\u0437\u043c\u0435\u043d\u0435\u043d\u0438\u044f \u043f\u0440\u0438\u043c\u0435\u043d\u044f\u044e\u0442\u0441\u044f \u043f\u0440\u0438 "
            "\u0441\u043b\u0435\u0434\u0443\u044e\u0449\u0435\u043c \u0437\u0430\u043f\u0443\u0441\u043a\u0435. \u0415\u0441\u043b\u0438 zapret \u0443\u0436\u0435 "
            "\u0432\u043a\u043b\u044e\u0447\u0451\u043d \u2014 \u043e\u043d \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u0441\u044f \u0430\u0432\u0442\u043e\u043c\u0430\u0442\u0438\u0447\u0435\u0441\u043a\u0438."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        lay.addStretch(1)
        return w

    def _build_strategy_tab(self) -> QWidget:
        """Combined tab keeping the old Strategies / Editor / Logs together."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(10)
        inner = QTabWidget()
        inner.setObjectName("innerTabs")
        inner.addTab(self._build_strategies_tab(), "\u0421\u043f\u0438\u0441\u043e\u043a")
        inner.addTab(self._build_editor_tab(), "\u0420\u0435\u0434\u0430\u043a\u0442\u043e\u0440")
        inner.addTab(self._build_logs_tab(), "\u041b\u043e\u0433\u0438")
        lay.addWidget(inner, 1)
        return w

    def _build_strategies_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        sel_row = QHBoxLayout()
        sel_row.addWidget(QLabel("\u0421\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f:"))
        self.strategy_combo = QComboBox()
        self.strategy_combo.currentIndexChanged.connect(self._update_cmd_preview)
        sel_row.addWidget(self.strategy_combo, 1)
        lay.addLayout(sel_row)

        self.cmd_preview = QPlainTextEdit()
        self.cmd_preview.setObjectName("cmdPreview")
        self.cmd_preview.setReadOnly(True)
        self.cmd_preview.setFixedHeight(56)
        self.cmd_preview.setToolTip("\u041a\u043e\u043c\u0430\u043d\u0434\u0430, \u043a\u043e\u0442\u043e\u0440\u0430\u044f \u0431\u0443\u0434\u0435\u0442 \u0437\u0430\u043f\u0443\u0449\u0435\u043d\u0430")
        lay.addWidget(self.cmd_preview)

        lay.addWidget(QLabel("\u0414\u043e\u0441\u0442\u0443\u043f\u043d\u044b\u0435 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438:"))
        self.strategy_list = QListWidget()
        self.strategy_list.currentRowChanged.connect(self._on_strategy_selected)
        self.strategy_list.itemDoubleClicked.connect(lambda _i: self._run_selected_from_list())
        lay.addWidget(self.strategy_list, 1)
        self.strategy_detail = QPlainTextEdit()
        self.strategy_detail.setReadOnly(True)
        self.strategy_detail.setFixedHeight(130)
        lay.addWidget(self.strategy_detail)
        row = QHBoxLayout()
        self.btn_reload = QPushButton("\u041e\u0431\u043d\u043e\u0432\u0438\u0442\u044c \u0441\u043f\u0438\u0441\u043e\u043a")
        self.btn_reload.clicked.connect(lambda: self.reload_strategies(rebuild=True))
        self.btn_run_list = QPushButton("\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c \u0432\u044b\u0431\u0440\u0430\u043d\u043d\u0443\u044e")
        self.btn_run_list.setObjectName("primary")
        self.btn_run_list.clicked.connect(self._run_selected_from_list)
        row.addWidget(self.btn_reload)
        row.addStretch(1)
        row.addWidget(self.btn_run_list)
        lay.addLayout(row)
        return w

    def _build_editor_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        custom_box = QGroupBox("\u0421\u0432\u043e\u044f \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f (\u0430\u0440\u0433\u0443\u043c\u0435\u043d\u0442\u044b winws.exe)")
        cbx = QVBoxLayout(custom_box)
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText("\u041d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438")
        cbx.addWidget(self.edit_name)
        self.edit_args = QPlainTextEdit()
        self.edit_args.setPlaceholderText("--wf-tcp=80,443 --dpi-desync=fake,split2 ...")
        cbx.addWidget(self.edit_args, 1)
        row = QHBoxLayout()
        btn_validate = QPushButton("\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c")
        btn_validate.clicked.connect(self._validate_custom)
        btn_save = QPushButton("\u0421\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c")
        btn_save.setObjectName("primary")
        btn_save.clicked.connect(self._save_custom)
        btn_del = QPushButton("\u0423\u0434\u0430\u043b\u0438\u0442\u044c")
        btn_del.setObjectName("danger")
        btn_del.clicked.connect(self._delete_custom)
        row.addWidget(btn_validate)
        row.addStretch(1)
        row.addWidget(btn_del)
        row.addWidget(btn_save)
        cbx.addLayout(row)
        lay.addWidget(custom_box, 1)

        dom_box = QGroupBox("\u0421\u043f\u0438\u0441\u043a\u0438 \u0434\u043e\u043c\u0435\u043d\u043e\u0432 / ipset")
        dbx = QVBoxLayout(dom_box)
        self.domain_combo = QComboBox()
        self.domain_combo.currentIndexChanged.connect(self._load_domain_file)
        dbx.addWidget(self.domain_combo)
        self.domain_text = QPlainTextEdit()
        dbx.addWidget(self.domain_text, 1)
        save_dom = QPushButton("\u0421\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c \u0441\u043f\u0438\u0441\u043e\u043a")
        save_dom.clicked.connect(self._save_domain_file)
        dbx.addWidget(save_dom)
        lay.addWidget(dom_box, 1)
        return w

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(12)

        gen_box = QGroupBox("\u041e\u0431\u0449\u0438\u0435")
        gen = QVBoxLayout(gen_box)
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("\u041f\u0430\u043f\u043a\u0430 zapret:"))
        self.dir_edit = QLineEdit(str(self.zapret_dir))
        self.dir_edit.setReadOnly(True)
        dir_row.addWidget(self.dir_edit, 1)
        btn_browse = QPushButton("\u041e\u0431\u0437\u043e\u0440...")
        btn_browse.clicked.connect(self._browse_dir)
        dir_row.addWidget(btn_browse)
        gen.addLayout(dir_row)

        self.cb_autostart = QCheckBox("\u0417\u0430\u043f\u0443\u0441\u043a\u0430\u0442\u044c \u0432\u043c\u0435\u0441\u0442\u0435 \u0441 Windows")
        self.cb_autostart.setChecked(autostart.is_enabled())
        self.cb_autostart.toggled.connect(self._toggle_autostart)
        gen.addWidget(self.cb_autostart)

        self.cb_minimized = QCheckBox("\u0417\u0430\u043f\u0443\u0441\u043a\u0430\u0442\u044c \u0441\u0432\u0451\u0440\u043d\u0443\u0442\u044b\u043c \u0432 \u0442\u0440\u0435\u0439")
        self.cb_minimized.setChecked(self.config.start_minimized)
        self.cb_minimized.toggled.connect(self._toggle_minimized)
        gen.addWidget(self.cb_minimized)

        self.cb_tray = QCheckBox("\u0421\u0432\u043e\u0440\u0430\u0447\u0438\u0432\u0430\u0442\u044c \u0432 \u0442\u0440\u0435\u0439 \u043f\u0440\u0438 \u0437\u0430\u043a\u0440\u044b\u0442\u0438\u0438")
        self.cb_tray.setChecked(self.config.minimize_to_tray)
        self.cb_tray.toggled.connect(self._toggle_tray)
        gen.addWidget(self.cb_tray)

        self.cb_updates = QCheckBox("\u041f\u0440\u043e\u0432\u0435\u0440\u044f\u0442\u044c \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u044f \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0439 \u043f\u0440\u0438 \u0437\u0430\u043f\u0443\u0441\u043a\u0435")
        self.cb_updates.setChecked(self.config.check_updates_on_launch)
        self.cb_updates.toggled.connect(self._toggle_updates)
        gen.addWidget(self.cb_updates)

        lay.addWidget(gen_box)

        btn_update = QPushButton("\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u044f \u0441\u0435\u0439\u0447\u0430\u0441")
        btn_update.clicked.connect(self.check_updates_async)
        lay.addWidget(btn_update)
        btn_force_update = QPushButton("\u041e\u0431\u043d\u043e\u0432\u0438\u0442\u044c zapret")
        btn_force_update.setObjectName("primary")
        btn_force_update.setToolTip(
            "\u0421\u043a\u0430\u0447\u0430\u0442\u044c \u043f\u043e\u0441\u043b\u0435\u0434\u043d\u044e\u044e \u0432\u0435\u0440\u0441\u0438\u044e \u0441 GitHub, \u043f\u0435\u0440\u0435\u043f\u0438\u0441\u0430\u0442\u044c \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438 \u0438\u0437 \u043d\u043e\u0432\u044b\u0445 \u0431\u0430\u0442\u043d\u0438\u043a\u043e\u0432 \u0438 \u0443\u0434\u0430\u043b\u0438\u0442\u044c \u0438\u0445."
        )
        btn_force_update.clicked.connect(self.force_update_zapret)
        lay.addWidget(btn_force_update)

        lay.addStretch(1)
        return w

    def _build_logs_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        lay.addWidget(self.log_view, 1)
        row = QHBoxLayout()
        btn_copy = QPushButton("\u041a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c")
        btn_copy.clicked.connect(self._copy_logs)
        btn_clear = QPushButton("\u041e\u0447\u0438\u0441\u0442\u0438\u0442\u044c")
        btn_clear.clicked.connect(lambda: self.log_view.clear())
        row.addStretch(1)
        row.addWidget(btn_copy)
        row.addWidget(btn_clear)
        lay.addLayout(row)
        return w

    # --------------------------------------------------------------- helpers
    def _append_log(self, msg: str) -> None:
        self.log_view.append(msg)
        if hasattr(self, "home_log"):
            self.home_log.append(msg)

    def _log(self, msg: str) -> None:
        # Safe to call from any thread \u2014 routed through a queued signal.
        self.engine_log.emit(msg)

    def _copy_logs(self) -> None:
        QApplication.clipboard().setText(self.log_view.toPlainText())

    def _set_busy(self, busy: bool) -> None:
        for b in (self.btn_toggle, self.btn_check, self.btn_run_list, self.btn_reload):
            b.setEnabled(not busy)

    def reload_strategies(self, rebuild: bool = False) -> None:
        # The "Refresh list" button rebuilds our JSON catalog from the Flowseal
        # .bat files; normal reloads just read the existing catalog.
        self.manager.reload(force_rebuild=rebuild)
        self.strategy_combo.blockSignals(True)
        self.strategy_combo.clear()
        self.strategy_list.clear()
        for s in self.manager.strategies:
            label = ("\u2605 " if s.custom else "") + s.name
            self.strategy_combo.addItem(label, s.key)
            self.strategy_list.addItem(label)
        if self.config.last_working_strategy:
            idx = self.strategy_combo.findData(self.config.last_working_strategy)
            if idx >= 0:
                self.strategy_combo.setCurrentIndex(idx)
        self.strategy_combo.blockSignals(False)
        self._update_cmd_preview()
        self._reload_domain_files()

    def _current_strategy(self) -> Optional[Strategy]:
        key = self.strategy_combo.currentData()
        return self.manager.get(key) if key else None

    def _update_cmd_preview(self) -> None:
        s = self._current_strategy()
        if s is None:
            self.cmd_preview.setPlainText("")
        else:
            self.cmd_preview.setPlainText("winws.exe " + " ".join(s.args))

    def _on_strategy_selected(self, row: int) -> None:
        if 0 <= row < len(self.manager.strategies):
            s = self.manager.strategies[row]
            self.strategy_detail.setPlainText(
                f"{s.name}\n\n{s.description}\n\n" + " ".join(s.args)
            )

    def _run_selected_from_list(self) -> None:
        row = self.strategy_list.currentRow()
        if 0 <= row < len(self.manager.strategies):
            self.strategy_combo.setCurrentIndex(row)
            self.start_engine()
            self.tabs.setCurrentIndex(0)

    # ----------------------------------------------------------- engine ctrl
    def power_toggle(self) -> None:
        """Central power button.

        Stop if running. Otherwise, if a strategy has already been pinned (e.g.
        by a previous auto-select), launch it directly. Only fall back to a
        fresh auto-select when nothing is pinned yet.
        """
        if self.runner.is_running():
            self.stop_engine()
            return
        key = self.config.last_working_strategy
        strat = self.manager.get(key) if key else None
        if strat is not None:
            idx = self.strategy_combo.findData(key)
            if idx >= 0:
                self.strategy_combo.setCurrentIndex(idx)
            self.start_engine()
        else:
            self.start_auto_select("working")

    def toggle_engine(self) -> None:
        if self.runner.is_running():
            self.stop_engine()
        else:
            self.start_engine()

    def _warn_service_conflict(self) -> None:
        """If the zapret service is running it holds WinDivert and a manual
        winws.exe will instantly exit. Offer to stop the service first."""
        try:
            if not self.service.is_running():
                return
        except Exception:
            return
        ans = QMessageBox.question(
            self, "\u0421\u043b\u0443\u0436\u0431\u0430 zapret",
            "\u0421\u043b\u0443\u0436\u0431\u0430 zapret \u0437\u0430\u043f\u0443\u0449\u0435\u043d\u0430 \u0438 \u0443\u0436\u0435 \u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0435\u0442 WinDivert. "
            "\u0420\u0443\u0447\u043d\u043e\u0439 \u0437\u0430\u043f\u0443\u0441\u043a \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438 \u0431\u0443\u0434\u0435\u0442 \u043a\u043e\u043d\u0444\u043b\u0438\u043a\u0442\u043e\u0432\u0430\u0442\u044c, \u0438 winws.exe \u0441\u0440\u0430\u0437\u0443 \u0437\u0430\u0432\u0435\u0440\u0448\u0438\u0442\u0441\u044f.\n\n"
            "\u041e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c \u0441\u043b\u0443\u0436\u0431\u0443 \u0441\u0435\u0439\u0447\u0430\u0441?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            msg = self.service.stop()
            self._log("[\u0441\u043b\u0443\u0436\u0431\u0430] " + msg)

    def start_engine(self) -> None:
        strat = self._current_strategy()
        if strat is None:
            QMessageBox.warning(self, "Zapret", "\u041d\u0435\u0442 \u0432\u044b\u0431\u0440\u0430\u043d\u043d\u043e\u0439 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438.")
            return
        if not self._require_installed():
            return
        self._warn_service_conflict()
        self._user_stop = False
        try:
            self.runner.start(strat)
            self.config.last_working_strategy = strat.key
            self.config.save()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Zapret", f"\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0437\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c: {exc}")
        self._refresh_status()

    def stop_engine(self) -> None:
        self._user_stop = True
        self.runner.stop()
        self._refresh_status()

    def _on_engine_exited(self, code: int, tail: str) -> None:
        """winws.exe stopped on its own (crash / conflict / bad args)."""
        self._refresh_status()
        # During auto-select this is expected churn \u2014 the worker handles it.
        if self._auto_thread is not None or self._user_stop:
            return
        hints = (
            "\u0412\u043e\u0437\u043c\u043e\u0436\u043d\u044b\u0435 \u043f\u0440\u0438\u0447\u0438\u043d\u044b:\n"
            "\u2022 \u041f\u0440\u043e\u0433\u0440\u0430\u043c\u043c\u0430 \u0437\u0430\u043f\u0443\u0449\u0435\u043d\u0430 \u0431\u0435\u0437 \u043f\u0440\u0430\u0432 \u0430\u0434\u043c\u0438\u043d\u0438\u0441\u0442\u0440\u0430\u0442\u043e\u0440\u0430 (WinDivert \u0438\u0445 \u0442\u0440\u0435\u0431\u0443\u0435\u0442).\n"
            "\u2022 \u0423\u0436\u0435 \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442 \u0441\u043b\u0443\u0436\u0431\u0430 zapret \u0438\u043b\u0438 \u0434\u0440\u0443\u0433\u043e\u0439 winws.exe (\u043a\u043e\u043d\u0444\u043b\u0438\u043a\u0442 WinDivert).\n"
            "\u2022 \u0417\u0430\u043f\u0443\u0449\u0435\u043d \u0434\u0440\u0443\u0433\u043e\u0439 DPI-\u0438\u043d\u0441\u0442\u0440\u0443\u043c\u0435\u043d\u0442 (GoodbyeDPI, \u0434\u0440\u0443\u0433\u043e\u0439 zapret).\n"
            "\u2022 \u041d\u0435\u0432\u0435\u0440\u043d\u044b\u0435 \u0430\u0440\u0433\u0443\u043c\u0435\u043d\u0442\u044b \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438."
        )
        body = (
            f"\u0421\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u0437\u0430\u043f\u0443\u0441\u0442\u0438\u043b\u0430\u0441\u044c, \u043d\u043e winws.exe \u0437\u0430\u0432\u0435\u0440\u0448\u0438\u043b\u0441\u044f \u0441\u0430\u043c (\u043a\u043e\u0434 {code}).\n\n"
            + hints
        )
        if tail:
            body += "\n\n\u041f\u043e\u0441\u043b\u0435\u0434\u043d\u0438\u0439 \u0432\u044b\u0432\u043e\u0434 winws.exe:\n" + tail[-1200:]
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("winws.exe \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u043b\u0441\u044f")
        box.setText(body)
        box.exec()

    def manual_check(self) -> None:
        if self._check_thread is not None:
            return
        self.btn_check.setEnabled(False)
        self.btn_check.setText("\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430...")
        self._log("[\u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430] \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0434\u043e\u0441\u0442\u0443\u043f\u0430...")
        worker = CheckWorker(self.config.connectivity_timeout)
        thread = QThread(self)
        self._check_worker = worker
        self._check_thread = thread
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_check_finished)
        thread.start()

    def _on_check_finished(self, res) -> None:
        if self._check_thread is not None:
            self._check_thread.quit()
            self._check_thread.wait()
            self._check_thread = None
            self._check_worker = None
        self.btn_check.setEnabled(True)
        self.btn_check.setText("\u0422\u0435\u0441\u0442 \u043e\u0431\u0445\u043e\u0434\u0430")
        self._log("[\u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430] " + res.detail)
        QMessageBox.information(self, "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0434\u043e\u0441\u0442\u0443\u043f\u0430", res.detail)

    # --------------------------------------------------------- auto selection
    def _expand_auto_choices(self) -> None:
        """Kept for compatibility; show the two mode choices."""
        if self._auto_thread is not None:
            return
        self._set_auto_buttons("choices")

    def _set_auto_buttons(self, state: str) -> None:
        """state: 'idle' | 'choices' | 'running'."""
        self.btn_auto.setVisible(state != "running")
        self.btn_check.setVisible(state != "running")
        self.btn_auto_best.setVisible(state == "choices")
        self.btn_auto_work.setVisible(state == "choices")
        self.btn_auto_cancel.setVisible(state == "running")

    def start_auto_select(self, mode: str = "working") -> None:
        if self._auto_thread is not None:
            return
        if not self._require_installed():
            self._set_auto_buttons("idle")
            return
        strategies = self.manager.ordered_for_autoselect(self.config.preferred_order)
        if not strategies:
            QMessageBox.warning(self, "Zapret", "\u041d\u0435\u0442 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0439 \u0434\u043b\u044f \u043f\u043e\u0434\u0431\u043e\u0440\u0430.")
            self._set_auto_buttons("idle")
            return
        self._warn_service_conflict()
        self._user_stop = False
        selector = AutoSelector(
            self.runner,
            warmup_seconds=self.config.warmup_seconds,
            timeout=self.config.connectivity_timeout,
            freeze_seconds=self.config.deep_freeze_seconds,
            working_freeze_seconds=self.config.working_freeze_seconds,
            attempts=self.config.deep_attempts,
            enable_voice=self.config.enable_voice_check,
            stall_timeout=self.config.stall_timeout,
        )
        self._auto_worker = AutoSelectWorker(selector, strategies, mode)
        self._auto_thread = QThread(self)
        self._auto_worker.moveToThread(self._auto_thread)
        self._auto_thread.started.connect(self._auto_worker.run)
        self._auto_worker.progress.connect(self._on_auto_progress)
        self._auto_worker.log.connect(self._append_log)
        self._auto_worker.finished.connect(self._on_auto_finished)
        self.progress.setVisible(True)
        self.progress.setRange(0, len(strategies))
        self.progress.setValue(0)
        self._set_busy(True)
        self._set_auto_buttons("running")
        title = "\u043b\u0443\u0447\u0448\u0435\u0439" if mode == "best" else "\u0440\u0430\u0431\u043e\u0447\u0435\u0439"
        self.progress_label.setText(f"\u041f\u043e\u0434\u0431\u043e\u0440 {title} \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438...")
        self._auto_thread.start()

    def _cancel_auto_select(self) -> None:
        if self._auto_worker is not None:
            self._auto_worker.cancel()
            self.progress_label.setText("\u041e\u0442\u043c\u0435\u043d\u0430...")

    def _on_auto_progress(self, idx: int, total: int, name: str, phase: str) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(idx)
        self.progress_label.setText(f"[{idx}/{total}] {name} \u2014 {phase}")
        self.tray.set_state("working", "\u043f\u043e\u0434\u0431\u043e\u0440...")

    def _on_auto_finished(self, result: AutoSelectResult) -> None:
        self._auto_thread.quit()
        self._auto_thread.wait()
        self._auto_thread = None
        self._auto_worker = None
        self._set_busy(False)
        self._set_auto_buttons("idle")
        self.progress.setVisible(False)
        if result.cancelled:
            self.progress_label.setText("\u041f\u043e\u0434\u0431\u043e\u0440 \u043e\u0442\u043c\u0435\u043d\u0451\u043d.")
            self._refresh_status()
            return
        if result.strategy is not None:
            self.config.last_working_strategy = result.strategy.key
            self.config.save()
            idx = self.strategy_combo.findData(result.strategy.key)
            if idx >= 0:
                self.strategy_combo.setCurrentIndex(idx)
            lat = ""
            if result.latency_ms is not None:
                lat = f", \u043e\u0442\u043a\u043b\u0438\u043a ~{result.latency_ms:.0f} \u043c\u0441"
            if result.partial:
                self.progress_label.setText(
                    f"\u0427\u0430\u0441\u0442\u0438\u0447\u043d\u043e \u0440\u0430\u0431\u043e\u0447\u0430\u044f: {result.strategy.name} ({result.detail})"
                )
                QMessageBox.warning(
                    self, "Zapret",
                    f"\u041f\u043e\u043b\u043d\u043e\u0441\u0442\u044c\u044e \u0440\u0430\u0431\u043e\u0447\u0430\u044f \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u0430.\n\u0412\u043a\u043b\u044e\u0447\u0435\u043d\u0430 \u043d\u0430\u0438\u0431\u043e\u043b\u0435\u0435 \u043f\u043e\u0434\u0445\u043e\u0434\u044f\u0449\u0430\u044f: {result.strategy.name}\n({result.detail}){lat}",
                )
            else:
                kind = "\u041b\u0443\u0447\u0448\u0430\u044f" if result.mode == "best" else "\u0420\u0430\u0431\u043e\u0447\u0430\u044f"
                self.progress_label.setText(
                    f"{kind} \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f: {result.strategy.name} ({result.detail}){lat}"
                )
                QMessageBox.information(
                    self, "Zapret",
                    f"{kind} \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u0432\u043a\u043b\u044e\u0447\u0435\u043d\u0430: {result.strategy.name}\n({result.detail}){lat}",
                )
        else:
            self.progress_label.setText("\u0420\u0430\u0431\u043e\u0447\u0430\u044f \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u0430.")
            QMessageBox.warning(
                self, "Zapret",
                "\u041d\u0438 \u043e\u0434\u043d\u0430 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u043d\u0435 \u0440\u0430\u0437\u0431\u043b\u043e\u043a\u0438\u0440\u043e\u0432\u0430\u043b\u0430 \u0434\u043e\u0441\u0442\u0443\u043f.\n\u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439\u0442\u0435 \u043e\u0431\u043d\u043e\u0432\u0438\u0442\u044c \u0441\u043f\u0438\u0441\u043a\u0438 \u0434\u043e\u043c\u0435\u043d\u043e\u0432 \u0438 \u0443\u0431\u0435\u0434\u0438\u0442\u0435\u0441\u044c, \u0447\u0442\u043e \u043f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u0435 \u0437\u0430\u043f\u0443\u0449\u0435\u043d\u043e \u043e\u0442 \u0438\u043c\u0435\u043d\u0438 \u0430\u0434\u043c\u0438\u043d\u0438\u0441\u0442\u0440\u0430\u0442\u043e\u0440\u0430.",
            )
        self._refresh_status()

    # ------------------------------------------------------------- updates
    def check_updates_async(self) -> None:
        if self._update_thread is not None:
            return
        worker = UpdateCheckWorker(self.zapret_dir)
        self._update_thread = QThread(self)
        self._update_worker = worker
        worker.moveToThread(self._update_thread)
        self._update_thread.started.connect(worker.run)
        worker.finished.connect(self._on_update_checked)
        self._update_thread.start()

    def _on_update_checked(self, rel) -> None:
        self._update_thread.quit()
        self._update_thread.wait()
        self._update_thread = None
        if rel is None:
            self._log("[\u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435] \u0443 \u0432\u0430\u0441 \u043f\u043e\u0441\u043b\u0435\u0434\u043d\u044f\u044f \u0432\u0435\u0440\u0441\u0438\u044f.")
            return
        ans = QMessageBox.question(
            self, "\u041e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435",
            f"\u0414\u043e\u0441\u0442\u0443\u043f\u043d\u0430 \u043d\u043e\u0432\u0430\u044f \u0432\u0435\u0440\u0441\u0438\u044f {rel.tag}. \u0421\u043a\u0430\u0447\u0430\u0442\u044c \u0438 \u043e\u0431\u043d\u043e\u0432\u0438\u0442\u044c \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            from app import updater
            msg = updater.download_and_apply(rel, self.zapret_dir)
            self._log("[\u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435] " + msg)
            self.reload_strategies()
            QMessageBox.information(self, "\u041e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435", msg)

    def force_update_zapret(self) -> None:
        """Download the latest zapret release and rebuild the catalog from it."""
        if self._update_thread is not None:
            return
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)  # indeterminate
        self.progress_label.setText("\u041e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435 zapret...")
        self._set_busy(True)
        from .workers import UpdateApplyWorker
        worker = UpdateApplyWorker(self.zapret_dir)
        self._update_thread = QThread(self)
        self._update_worker = worker
        worker.moveToThread(self._update_thread)
        self._update_thread.started.connect(worker.run)
        worker.progress.connect(self.progress_label.setText)
        worker.progress.connect(self._append_log)
        worker.finished.connect(self._on_force_update_finished)
        self._update_thread.start()

    def _on_force_update_finished(self, msg: str) -> None:
        if self._update_thread is not None:
            self._update_thread.quit()
            self._update_thread.wait()
            self._update_thread = None
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        self._set_busy(False)
        self._log("[\u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435] " + msg)
        self.reload_strategies()
        QMessageBox.information(self, "\u041e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435", msg)

    # ------------------------------------------------------------- editor
    def _validate_custom(self) -> None:
        res = editor_mod.validate_args(self.edit_args.toPlainText())
        QMessageBox.information(self, "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430", "\n".join(res.messages))

    def _save_custom(self) -> None:
        name = self.edit_name.text().strip()
        args = self.edit_args.toPlainText().strip()
        if not name or not args:
            QMessageBox.warning(self, "Zapret", "\u0423\u043a\u0430\u0436\u0438\u0442\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0438 \u0430\u0440\u0433\u0443\u043c\u0435\u043d\u0442\u044b.")
            return
        self.manager.save_custom(name, args)
        self.reload_strategies()
        QMessageBox.information(self, "Zapret", "\u0421\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u044f \u0441\u043e\u0445\u0440\u0430\u043d\u0435\u043d\u0430.")

    def _delete_custom(self) -> None:
        name = self.edit_name.text().strip()
        if name and self.manager.delete_custom(name):
            self.reload_strategies()
            QMessageBox.information(self, "Zapret", "\u0423\u0434\u0430\u043b\u0435\u043d\u043e.")
        else:
            QMessageBox.warning(self, "Zapret", "\u041d\u0435\u0442 \u0442\u0430\u043a\u043e\u0439 \u043f\u043e\u043b\u044c\u0437\u043e\u0432\u0430\u0442\u0435\u043b\u044c\u0441\u043a\u043e\u0439 \u0441\u0442\u0440\u0430\u0442\u0435\u0433\u0438\u0438.")

    def _reload_domain_files(self) -> None:
        self.domain_combo.blockSignals(True)
        self.domain_combo.clear()
        for p in editor_mod.list_domain_files(self.zapret_dir):
            self.domain_combo.addItem(p.name, str(p))
        self.domain_combo.blockSignals(False)
        self._load_domain_file()

    def _load_domain_file(self) -> None:
        path = self.domain_combo.currentData()
        if not path:
            self.domain_text.setPlainText("")
            return
        try:
            self.domain_text.setPlainText(Path(path).read_text(encoding="utf-8", errors="ignore"))
        except OSError as exc:
            self.domain_text.setPlainText(f"# \u043e\u0448\u0438\u0431\u043a\u0430: {exc}")

    def _save_domain_file(self) -> None:
        path = self.domain_combo.currentData()
        if not path:
            return
        try:
            Path(path).write_text(self.domain_text.toPlainText(), encoding="utf-8")
            QMessageBox.information(self, "Zapret", "\u0421\u043f\u0438\u0441\u043e\u043a \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d.")
        except OSError as exc:
            QMessageBox.critical(self, "Zapret", str(exc))

    # ------------------------------------------------------------- settings
    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "\u041f\u0430\u043f\u043a\u0430 zapret", str(self.zapret_dir))
        if d:
            self.dir_edit.setText(d)
            self.config.zapret_dir = d
            self.config.save()
            self.zapret_dir = Path(d)
            self.manager = StrategyManager(self.zapret_dir)
            self.service = ServiceManager(self.zapret_dir)
            self.runner = self._make_runner()
            self._ensure_ready()
            self.reload_strategies()
            self._refresh_status()

    def _toggle_autostart(self, on: bool) -> None:
        if on:
            autostart.enable(self.config.start_minimized)
        else:
            autostart.disable()

    def _toggle_minimized(self, on: bool) -> None:
        self.config.start_minimized = on
        self.config.save()
        if self.cb_autostart.isChecked():
            autostart.enable(on)

    def _toggle_tray(self, on: bool) -> None:
        self.config.minimize_to_tray = on
        self.config.save()

    def _toggle_updates(self, on: bool) -> None:
        self.config.check_updates_on_launch = on
        self.config.save()

    def _change_timeout(self, val: int) -> None:
        self.config.connectivity_timeout = float(val)
        self.config.save()

    def _install_service(self) -> None:
        strat = self._current_strategy()
        msg = self.service.install(strat)
        self._log("[\u0441\u043b\u0443\u0436\u0431\u0430] " + msg)
        QMessageBox.information(self, "\u0421\u043b\u0443\u0436\u0431\u0430", msg)
        self._refresh_status()

    def _stop_service(self) -> None:
        msg = self.service.stop()
        self._log("[\u0441\u043b\u0443\u0436\u0431\u0430] " + msg)
        QMessageBox.information(self, "\u0421\u043b\u0443\u0436\u0431\u0430", msg)
        self._refresh_status()

    def _remove_service(self) -> None:
        msg = self.service.remove()
        self._log("[\u0441\u043b\u0443\u0436\u0431\u0430] " + msg)
        QMessageBox.information(self, "\u0421\u043b\u0443\u0436\u0431\u0430", msg)
        self._refresh_status()

    # ------------------------------------------------------------- status
    def _set_power_state(self, on: bool) -> None:
        btn = self.btn_toggle
        btn.setProperty("running", "true" if on else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        if on:
            self._start_glow()
        else:
            self._stop_glow()

    def _start_glow(self) -> None:
        if hasattr(self, "_glow"):
            self._glow.setColor(QColor(70, 220, 130))
        if hasattr(self, "_glow_anim") and self._glow_anim.state() != QPropertyAnimation.State.Running:
            self._glow_anim.start()

    def _stop_glow(self) -> None:
        if hasattr(self, "_glow_anim"):
            self._glow_anim.stop()
        if hasattr(self, "_glow"):
            self._glow.setColor(QColor(150, 90, 240))
            self._glow.setBlurRadius(26)

    def _refresh_status(self) -> None:
        running = self.runner.is_running()
        if running:
            strat = self.runner.current_strategy
            name = strat.name if strat else ""
            self.status_dot.setStyleSheet("color: #37c871;")
            self.status_label.setText("\u043f\u043e\u0434\u043a\u043b\u044e\u0447\u0435\u043d\u043e")
            self.tray.set_state("running", name or "\u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442")
            if hasattr(self, "run_field"):
                self.run_field.setText(name or "\u2014")
            self._set_power_state(True)
        else:
            self.status_dot.setStyleSheet("color: #ff5c6c;")
            self.status_label.setText("\u043e\u0442\u043a\u043b\u044e\u0447\u0435\u043d\u043e")
            self.tray.set_state("stopped", "\u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d")
            if hasattr(self, "run_field"):
                self.run_field.setText("\u2014")
            self._set_power_state(False)
        svc_text = self.service.status_text()
        if hasattr(self, "svc_label"):
            self.svc_label.setText("\u0421\u043b\u0443\u0436\u0431\u0430 \u0430\u0432\u0442\u043e\u0437\u0430\u043f\u0443\u0441\u043a\u0430: " + svc_text)
        if hasattr(self, "svc_inline"):
            self.svc_inline.setText("\u0421\u043b\u0443\u0436\u0431\u0430: " + svc_text)

    # ------------------------------------------------------------- window
    def show_normal(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._force_quit = True
        self._user_stop = True
        self.runner.stop()
        self.tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._force_quit or not self.config.minimize_to_tray:
            self._user_stop = True
            self.runner.stop()
            event.accept()
        else:
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "Zapret GUI",
                "\u041f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u0435 \u0441\u0432\u0451\u0440\u043d\u0443\u0442\u043e \u0432 \u0442\u0440\u0435\u0439.",
            )
