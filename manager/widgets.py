"""Small accessible Qt controls and scalable drawings for the desktop installer."""
import re
from functools import lru_cache

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QSizePolicy, QStyle, QStyleOptionButton, QVBoxLayout, QWidget)

from tracks import registry
from tracks.outline import outline

MINT = "#69fabb"
TEXT = "#c4d2e0"
TONES = {"good": ("check", MINT), "info": ("info", "#b2cbeb"),
         "warn": ("alert", "#ffd18a"), "error": ("error", "#ffab9d")}
GLYPHS = {
    "overview": "M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H21V21H14Z",
    "tracks": "M9 3L15 6L21 3V18L15 21L9 18L3 21V6ZM9 3V18M15 6V21",
    "recordings": "M9 4H21V20H9ZM5 6V18M2 8V16M13 9L17 12L13 15Z",
    "uploads": "M12 16V3M7 8L12 3L17 8M4 13V20H20V13",
    "settings": "M3 7H8M14 7H21M3 17H12M18 17H21M8 7a3 3 0 1 0 6 0a3 3 0 1 0-6 0"
                "M12 17a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    "diagnostics": "M2 12H7L10 4L14 20L17 12H22",
    "guide": "M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20",
    "folder": "M3 5H10L12 8H21V19H3ZM3 10H21",
    "retry": "M20 10A8.3 8.3 0 1 0 20 15M20 4V10H14",
    "check": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0M7 12L10 15L17 8",
    "info": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0M12 11V16M12 7V7.5",
    "error": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0M9 9L15 15M9 15L15 9",
    "alert": "M12 3L22 20H2ZM12 9V13M12 16V16.5",
    "play": "M6 4L20 12L6 20Z",
    "close": "M5 5L19 19M19 5L5 19",
    "external": "M14 4H20V10M20 4L10 14M9 5H4V20H19V15",
    "download": "M12 3V15M7 10L12 15L17 10M4 16V20H20V16",
    "picture": "M3 4H21V20H3ZM3 17L9 11L13 15L17 11L21 15M14 8H15",
    "lock": "M5 10H19V21H5ZM8 10V7a4 4 0 1 1 8 0V10M12 14V17",
    "flag": "M5 22V3M5 4Q9 1 13 4Q17 7 21 4V14Q17 17 13 14Q9 11 5 14",
    "time": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0M12 6V12L16 14",
}


@lru_cache(maxsize=128)
def symbol(name, color=TEXT, size=20):
    if name == "brand":
        shape = f'<path fill="{MINT}" d="M11 1h10L10 23H0zm15 0h10L25 23H15z"/>'
    else:
        shape = (f'<path fill="none" stroke="{color}" stroke-width="1.85" stroke-linecap="round" '
                 f'stroke-linejoin="round" d="{GLYPHS[name]}"/>')
    width = size * 3 // 2 if name == "brand" else size
    view = 36 if name == "brand" else 24
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view} 24">{shape}</svg>'
    image = QPixmap(width * 2, size * 2)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    image.setDevicePixelRatio(2)
    return image


def break_long_words(text):
    """Offer wrap points in filenames and player names on compact displays."""
    return re.sub(r"\S{23}(?=\S)", lambda match: match.group() + "\u200b", text)


def label(text="", role="", *, wrap=True):
    item = QLabel()
    item.setTextFormat(Qt.PlainText)
    item.setObjectName(role)
    item.setText(text)
    if wrap:
        item.setWordWrap(True)
        item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    else:
        item.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
    return item


def mark(name, color=TEXT, size=20):
    item = label(wrap=False)
    item.setPixmap(symbol(name, color, size))
    return item


def button(text, action, glyph=None, role=""):
    item = QPushButton(text)
    item.setObjectName(role)
    if role != "nav":
        item.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    item.setCursor(Qt.PointingHandCursor)
    item.setIconSize(QSize(18, 18))
    if glyph:
        item.setIcon(QIcon(symbol(glyph, "#09241c" if role == "primary" else TEXT)))
    item.clicked.connect(lambda: action())
    return item


class Option(QCheckBox):
    """Keep the native checkbox semantics with a visible unchecked outline on dark surfaces."""
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, self).adjusted(1, 1, -1, -1)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor(MINT if self.isChecked() else "#9aafc5"), 1.5))
            painter.setBrush(QColor(MINT if self.isChecked() else "#101922"))
            painter.drawRoundedRect(rect, 4, 4)
            if self.isChecked():
                painter.translate(rect.topLeft())
                painter.setPen(QPen(QColor("#09241c"), 2.4, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(4, 10, 8, 14)
                painter.drawLine(8, 14, 15, 5)


def line():
    item = QFrame()
    item.setObjectName("line")
    return item


def stack(parent=None, gap=10, padding=0, horizontal=False):
    layout = QHBoxLayout(parent) if horizontal else QVBoxLayout(parent)
    layout.setSpacing(gap)
    layout.setContentsMargins(padding, padding, padding, padding)
    return layout


def row(*items, gap=10):
    layout = stack(gap=gap, horizontal=True)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def card(role="card", gap=9, padding=20):
    panel = QFrame()
    panel.setObjectName(role)
    stack(panel, gap=gap, padding=padding)
    return panel


class StatusLine(QWidget):
    def __init__(self):
        super().__init__()
        self.glyph = label(wrap=False)
        self.caption = label(role="status")
        layout = stack(self, gap=7, horizontal=True)
        layout.addWidget(self.glyph)
        layout.addWidget(self.caption, 1)
        self.current = None

    def show_text(self, text, tone="info"):
        if (tone, text) == self.current:
            return
        self.current = tone, text
        self.setVisible(bool(text))
        glyph, color = TONES[tone]
        self.glyph.setPixmap(symbol(glyph, color, 18))
        self.caption.setStyleSheet(f"color: {color}")
        self.caption.setText(break_long_words(text))
        self.setAccessibleName(text)


class Progress(QProgressBar):
    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setTextVisible(False)
        self.setFixedHeight(6)
        self.hide()

    def display(self, current):
        self.setVisible(bool(current))
        if current:
            self.setRange(0, current[1])
            self.setValue(current[0])


class Circuit(QWidget):
    """Draw the calibrated layout at its original aspect ratio."""
    def __init__(self):
        super().__init__()
        self.course = self.svg = None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(125, 95)

    def select(self, course):
        if self.course is course:
            return
        self.course = course
        try:
            self.svg = QSvgRenderer(outline(course))
        except (OSError, ValueError, KeyError, TypeError):
            self.svg = None
        self.setAccessibleName(f"{registry.title(course)} circuit")
        self.update()

    def paintEvent(self, event):
        if not self.svg:
            return
        with QPainter(self) as painter:
            w, h = self.width(), self.height()
            painter.setPen(QColor(160, 234, 215, 30))
            for x in range(8, w, 15):
                for y in range(8, h, 15):
                    painter.drawPoint(x, y)
            scale = min(w / 450, h / 295)
            self.svg.render(painter, QRectF((w - scale*450)/2, (h - scale*295)/2, scale*450, scale*295))
