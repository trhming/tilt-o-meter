"""Giao diện dùng chung cho các cửa sổ Qt."""

from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QPainter, QPixmap, QColor
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

MINT = "#65e5bf"
MUTED = "#a1abb8"
CENTER = Qt.AlignmentFlag.AlignCenter
ICONS = {
    "chart": "M4 19V9m8 10V4m8 15v-7",
    "down": "M6 9l6 6 6-6",
    "pulse": "M2 12h5l3-8 4 16 3-8h5",
    "camera": "M3 6h4l2-3h6l2 3h4v14H3z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
    "settings": "M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zM13 15h4v4h-4z",
    "refresh": "M20 10a8 8 0 0 0-14-4L3 9m0-6v6h6m-5 5a8 8 0 0 0 14 4l3-3m0 6v-6h-6",
    "stop": "M5 5h14v14H5z",
    "play": "M6 4l13 8-13 8z",
    "lock": "M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3m-4 4v3",
    "mic_off": "M3 3l18 18M9 5a3 3 0 0 1 6 0v5M9 9v2a3 3 0 0 0 5 2M5 10v1a7 7 0 0 0 12 5M19 10v1l-.3 2M12 18v3M9 21h6",
    "enter": "M20 5v10H4m5-5-5 5 5 5",
    "sun": "M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
    "size": "M9 4H3v5m12-5h6v5M3 15v5h6m6 0h6v-5",
    "mirror": "M12 3v18M8 6l-6 12h6zM16 6l6 12h-6z",
}

STYLE = """
QWidget {color:#eef2f6; font-size:14px}
QWidget#root {background:#101317}
QFrame#panel {background:#191d23; border:1px solid #2b3139; border-radius:16px}
QFrame#line {background:#30363e}
QLabel#muted {color:#a1abb8; font-size:13px}
QLabel#title {font-size:22px; font-weight:700}
QLabel#heading {font-size:17px; font-weight:600}
QLabel#metric {font-size:21px; font-weight:600}
QPushButton, QComboBox {background:#232931; border:1px solid #353d47; border-radius:9px;
    padding:0 10px; min-height:40px; font-weight:500}
QPushButton:hover, QComboBox:hover {background:#2d353f; border-color:#586271}
QPushButton:focus, QComboBox:focus {border-color:#65e5bf}
QPushButton:pressed {background:#38404b}
QPushButton#primary {background:#65e5bf; color:#10241f; border:none; font-weight:650}
QPushButton#primary:hover {background:#88f5d5}
QPushButton#primary:pressed {background:#44c5a4}
QPushButton:disabled {background:#22262d; color:#858c98}
QCheckBox::indicator {width:13px; height:13px; border-radius:4px;
    background:#15191e; border:1px solid #788592}
QCheckBox::indicator:checked {background:#65e5bf; border:2px solid #396157; width:11px; height:11px}
QCheckBox::indicator:disabled {border-color:#424a55; background:#262d35}
QCheckBox::indicator:checked:disabled {background:#558f81}
QComboBox {background:#14181d; padding-right:24px}
QComboBox::drop-down {border:none; width:28px}
QComboBox::down-arrow {image:none}
QComboBox QAbstractItemView {background:#1c2229; color:white; padding:4px;
    selection-background-color:#245247; selection-color:white; outline:none}
QToolTip {color:white; background:#242a31; border:1px solid #3b424b; padding:5px}
"""


def icon(key, color=MUTED, size=18):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{ICONS[key]}" fill="none" stroke="{color}" stroke-width="1.8" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    image = QPixmap(size * 2, size * 2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    image.setDevicePixelRatio(2)
    return image


def label(text="", role=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    return widget


def symbol(name, color=MUTED, size=18):
    widget = label()
    widget.setPixmap(icon(name, color, size))
    return widget


def layout(parent=None, vertical=False, margin=0, gap=10):
    box = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    box.setContentsMargins(margin, margin, margin, margin)
    box.setSpacing(gap)
    return box


def separator(vertical=False):
    line = QFrame()
    line.setObjectName("line")
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


class DevicePicker(QComboBox):
    def __init__(self):
        super().__init__()
        self.chevron = icon("down", MUTED, 18)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.drawPixmap(self.width() - 28, self.height() // 2 - 9, self.chevron)
        painter.end()


class Meter(QWidget):
    """Vẽ thanh đo trực tiếp để tránh tạo lại stylesheet mỗi frame."""

    def __init__(self, height=6):
        super().__init__()
        self.setFixedHeight(height)
        self.value, self.color = 0, MINT

    def set(self, value, color=MINT):
        self.value, self.color = min(1, max(0, value)), color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for amount, color in ((1, "#303841"), (self.value, self.color)):
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(0, 0, self.width() * amount, self.height()), 3, 3)
        p.end()


def card(margin=16, gap=10):
    frame = QFrame()
    frame.setObjectName("panel")
    return frame, layout(frame, True, margin, gap)
