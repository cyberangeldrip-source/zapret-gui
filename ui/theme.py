"""Glassmorphism dark theme (purple/blue) for the app."""

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QRadialGradient
from PyQt6.QtWidgets import QWidget

DARK_QSS = """
* { font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 14px; }

QMainWindow, QWidget { color: #ece8ff; }
QMainWindow { background: #0c0a24; }

/* Main surface: diagonal purple/blue gradient like the mockup. */
QTabWidget::pane {
    border: none;
    background: transparent;
    border-radius: 16px;
}
QWidget#homeRoot { background: transparent; }
QTabWidget { background: transparent; }

/* Top bar styled as a glass capsule with 3 segments. */
QTabBar { background: transparent; }
QTabBar::tab {
    background: rgba(255,255,255,0.05);
    color: #cfc7ee;
    padding: 11px 26px;
    margin: 8px 3px;
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 14px;
    font-size: 15px; font-weight: 700;
}
QTabBar::tab:hover { background: rgba(255,255,255,0.10); color: #ffffff; }
QTabBar::tab:selected {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #b14bf0, stop:1 #7d52ff);
    color: #ffffff;
    border: 1px solid rgba(255,255,255,0.22);
}

/* Inner tabs (List / Editor / Logs) inside the Strategy tab. */
QTabWidget#innerTabs::pane {
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 12px;
}

/* Central power button. */
QPushButton#powerBtn {
    background: rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.18);
    border-radius: 32px;
    min-width: 160px; max-width: 160px;
    min-height: 160px; max-height: 160px;
    font-size: 70px;
    color: #d9ccff;
}
QPushButton#powerBtn:hover { background: rgba(255,255,255,0.10); }
QPushButton#powerBtn:pressed { background: rgba(255,255,255,0.14); }
QPushButton#powerBtn[running="true"] {
    color: #8af0b0;
    border: 1px solid rgba(120,240,170,0.55);
    background: rgba(80,220,140,0.10);
}

/* Status pill. */
QFrame#statusPill { background: rgba(245,245,255,0.92); border-radius: 16px; }
QFrame#statusPill QLabel#statusText { color: #2b2b3a; font-size: 15px; font-weight: 700; }
QLabel#statusDot { font-size: 16px; }

/* Glass action buttons (transparent, matching the rest of the UI). */
QPushButton#gradBtn {
    background: rgba(255,255,255,0.06);
    border: 1px solid rgba(255,255,255,0.16); border-radius: 18px;
    padding: 20px 22px; text-align: center;
    color: #f2eeff; font-size: 18px; font-weight: 800;
    min-width: 230px;
}
QPushButton#gradBtn:hover {
    background: rgba(255,255,255,0.12);
    border-color: rgba(255,255,255,0.30);
}
QPushButton#gradBtn:pressed {
    background: rgba(255,255,255,0.16);
}
QPushButton#gradBtn:disabled { background: rgba(255,255,255,0.04); color: #9b93c0; }

QPushButton#ghostBtn {
    background: rgba(255,90,108,0.16); color: #ffb3bc;
    border: 1px solid rgba(255,90,108,0.45); border-radius: 14px; padding: 12px 18px;
}
QPushButton#ghostBtn:hover { background: rgba(255,90,108,0.26); }

/* Running-strategy block + log. */
QFrame#runBox {
    background: rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 18px;
}
QLabel#runTitle { color: #d7cffb; font-weight: 700; }
QLineEdit#runField {
    background: rgba(255,255,255,0.10); border: none; border-radius: 12px;
    padding: 9px 12px; color: #f2eeff; font-weight: 600;
}
QTextEdit#homeLog {
    background: rgba(12,10,36,0.55); border: 1px solid rgba(255,255,255,0.10);
    border-radius: 14px; color: #c7bfe6;
    font-family: 'Consolas','Cascadia Mono',monospace; font-size: 12px;
}

/* Group boxes and generic controls. */
QGroupBox {
    border: 1px solid rgba(255,255,255,0.10); border-radius: 14px;
    margin-top: 14px; padding: 12px; background: rgba(255,255,255,0.04);
}
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; color: #b9b0e0; font-weight: 700; }

QPushButton {
    background: rgba(255,255,255,0.07); color: #ece8ff; border: 1px solid rgba(255,255,255,0.14);
    border-radius: 12px; padding: 9px 16px;
}
QPushButton:hover { background: rgba(255,255,255,0.12); }
QPushButton:pressed { background: rgba(255,255,255,0.16); }
QPushButton:disabled { color: #8a82ad; background: rgba(255,255,255,0.04); border-color: rgba(255,255,255,0.06); }
QPushButton#primary {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #b14bf0, stop:1 #7d52ff);
    border: none; color: white; font-weight: 700;
}
QPushButton#primary:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #be63f5, stop:1 #8d66ff); }
QPushButton#primary:disabled { background: rgba(255,255,255,0.08); color: #9b93c0; }
QPushButton#danger { background: #e0455a; border: none; color: white; font-weight: 600; }
QPushButton#danger:hover { background: #ee5568; }

QComboBox, QLineEdit, QPlainTextEdit, QTextEdit, QListWidget, QSpinBox {
    background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14);
    border-radius: 10px; padding: 7px; color: #ece8ff;
    selection-background-color: #7d52ff;
}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus {
    border: 1px solid #9d6bff;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #1c1640; color: #ece8ff; border: 1px solid rgba(255,255,255,0.14);
    selection-background-color: #7d52ff; border-radius: 8px;
}
QListWidget::item { padding: 7px 5px; border-radius: 8px; }
QListWidget::item:selected { background: #7d52ff; color: white; }
QListWidget::item:hover { background: rgba(255,255,255,0.10); }

QPlainTextEdit#cmdPreview { font-family: 'Consolas','Cascadia Mono',monospace; font-size: 12px; color: #cfc7ee; }

QProgressBar {
    background: rgba(255,255,255,0.08); border: none; border-radius: 7px;
    height: 12px; text-align: center; color: transparent;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #b14bf0, stop:1 #7d52ff);
    border-radius: 7px;
}

QCheckBox { spacing: 8px; padding: 3px 0; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid rgba(255,255,255,0.40); background: rgba(255,255,255,0.06); }
QCheckBox::indicator:hover { border-color: rgba(255,255,255,0.70); }
QCheckBox::indicator:checked { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #c44bff, stop:1 #7d52ff); border: 2px solid #ffffff; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.18); border-radius: 6px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.30); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(255,255,255,0.18); border-radius: 6px; min-width: 28px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QLabel#h1 { font-size: 22px; font-weight: 800; }
QLabel#subtitle { color: #b9b0e0; font-size: 13px; }
QLabel#muted { color: #9b93c0; }
QToolTip { background: #211a44; color: #ece8ff; border: 1px solid rgba(255,255,255,0.18); padding: 6px; border-radius: 6px; }
"""


class GradientBackground(QWidget):
    """Procedural adaptive neon gradient background (TEST build).

    Reproduces the layered spec: a base diagonal gradient plus several soft
    radial "blobs" and dark overlays. All coordinates are percentages of the
    widget size, so it rescales with the window. No image asset is used here.
    """

    def paintEvent(self, event):  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        w = rect.width()
        h = rect.height()
        if w <= 0 or h <= 0:
            painter.end()
            return

        def col(hex_or_rgb, alpha=255):
            if isinstance(hex_or_rgb, tuple):
                r, g, b = hex_or_rgb
                c = QColor(r, g, b)
            else:
                c = QColor(hex_or_rgb)
            c.setAlpha(alpha)
            return c

        def radial(cx, cy, radius, stops):
            grad = QRadialGradient(cx, cy, radius)
            for pos, color in stops:
                grad.setColorAt(pos, color)
            painter.fillRect(rect, QBrush(grad))

        # 1) Base diagonal gradient (top-left -> bottom-right).
        base = QLinearGradient(0.0, 0.0, float(w), float(h))
        base.setColorAt(0.0, QColor("#7A1DCC"))
        base.setColorAt(0.20, QColor("#2A1556"))
        base.setColorAt(0.55, QColor("#050022"))
        base.setColorAt(1.0, QColor("#030017"))
        painter.fillRect(rect, base)

        # 1b) Right-side cool tint (#2F247E) fading in towards the right edge.
        right = QLinearGradient(0.0, 0.0, float(w), 0.0)
        right.setColorAt(0.0, col("#2F247E", 0))
        right.setColorAt(1.0, col("#2F247E", 130))
        painter.fillRect(rect, right)

        # 2) Top-left magenta glow.
        radial(-0.05 * w, 0.02 * h, 0.65 * w, [
            (0.0, col("#E24CFF", 235)),
            (0.5, col("#9B2CFF", 150)),
            (1.0, col("#9B2CFF", 0)),
        ])

        # 3) Left blue-purple blob.
        radial(0.15 * w, 0.40 * h, 0.38 * w, [
            (0.0, col("#6E2CFF", 220)),
            (0.45, col("#842BFF", 170)),
            (0.8, col("#2410B8", 110)),
            (1.0, col("#2410B8", 0)),
        ])

        # 4) Right pink-purple blob.
        radial(0.86 * w, 0.50 * h, 0.52 * w, [
            (0.0, col("#E377FF", 225)),
            (0.4, col("#C96CFF", 175)),
            (0.8, col("#9B1DFF", 110)),
            (1.0, col("#9B1DFF", 0)),
        ])

        # 5) Top-right white/lavender highlight.
        radial(1.05 * w, -0.05 * h, 0.34 * w, [
            (0.0, col("#FFFFFF", 240)),
            (0.4, col("#E8E2FF", 180)),
            (0.8, col("#7664D8", 90)),
            (1.0, col("#7664D8", 0)),
        ])

        # 6) Dark center overlay (creates the dark vertical area upper-center).
        radial(0.50 * w, 0.25 * h, 0.48 * w, [
            (0.0, col("#030017", 175)),
            (0.55, col("#030017", 95)),
            (1.0, col("#030017", 0)),
        ])

        # 7) Bottom dark overlay (from 60% height down to the bottom).
        top_y = int(0.60 * h)
        bottom = QLinearGradient(0.0, float(top_y), 0.0, float(h))
        bottom.setColorAt(0.0, col((10, 0, 45), int(0.70 * 255)))
        bottom.setColorAt(1.0, col((3, 0, 23), int(0.95 * 255)))
        painter.fillRect(QRect(0, top_y, w, h - top_y), bottom)

        # 8) Bottom subtle violet glow.
        radial(0.53 * w, 0.74 * h, 0.40 * w, [
            (0.0, col("#5C18E8", 55)),
            (1.0, col("#5C18E8", 0)),
        ])

        painter.end()
