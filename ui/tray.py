"""System tray icon with status colour and quick actions."""
from __future__ import annotations

from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon


def _dot_icon(color: str) -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(QColor(0, 0, 0, 0))
    p.drawEllipse(4, 4, 24, 24)
    p.end()
    return QIcon(pix)


COLORS = {
    "running": "#37c871",   # green
    "stopped": "#d9434e",   # red
    "working": "#f2b134",   # amber
}


class Tray(QSystemTrayIcon):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self.setIcon(_dot_icon(COLORS["stopped"]))
        self.setToolTip("Zapret GUI")

        menu = QMenu()
        self.act_status = QAction("\u0421\u0442\u0430\u0442\u0443\u0441: \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d", menu)
        self.act_status.setEnabled(False)
        self.act_toggle = QAction("\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c", menu)
        self.act_auto = QAction("\u0410\u0432\u0442\u043e\u043f\u043e\u0434\u0431\u043e\u0440", menu)
        self.act_show = QAction("\u041e\u0442\u043a\u0440\u044b\u0442\u044c \u043e\u043a\u043d\u043e", menu)
        self.act_exit = QAction("\u0412\u044b\u0445\u043e\u0434", menu)

        menu.addAction(self.act_status)
        menu.addSeparator()
        menu.addAction(self.act_toggle)
        menu.addAction(self.act_auto)
        menu.addSeparator()
        menu.addAction(self.act_show)
        menu.addAction(self.act_exit)
        self.setContextMenu(menu)

        self.act_toggle.triggered.connect(window.toggle_engine)
        self.act_auto.triggered.connect(window.start_auto_select)
        self.act_show.triggered.connect(window.show_normal)
        self.act_exit.triggered.connect(window.quit_app)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._window.show_normal()

    def set_state(self, state: str, label: str) -> None:
        self.setIcon(_dot_icon(COLORS.get(state, COLORS["stopped"])))
        self.act_status.setText(f"\u0421\u0442\u0430\u0442\u0443\u0441: {label}")
        self.act_toggle.setText(
            "\u041e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c" if state == "running" else "\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c"
        )
        self.setToolTip(f"Zapret GUI \u2014 {label}")
