"""Bảng điều khiển camera. Chỉ luồng Qt chính được cập nhật giao diện."""

import logging
import signal
import time
from collections import deque
from concurrent.futures import CancelledError
from functools import partial
from threading import Event

import cv2
from PyQt6.QtCore import QRect, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

import config
from actions import Interventions
from backends.enter import options
from behavior import Monitor
from feedback import Feedback
from tilt_engine import LABELS
from backends.stream import Stream
from camera import CameraManager

MINT = "#65e5bf"
MUTED = "#a1abb8"
CENTER = Qt.AlignmentFlag.AlignCenter
ICONS = {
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


class Session(QThread):
    status = pyqtSignal(str, object, object)

    def __init__(self, backend, index, rescan, limit, check, rgb_size):
        super().__init__()
        self.cancel = Event()
        self.recalibrate = Event()
        self.sound = config.ALERT_SOUND
        self.frames = deque(maxlen=1)
        self.manager = CameraManager(backend, index, rescan, limit, check,
                                     stream_factory=partial(Stream, cancel=self.cancel), rgb_size=rgb_size)

    def run(self):
        manager = self.manager
        failed = None
        try:
            while not self.cancel.is_set():
                if not manager.connect(failed):
                    self.status.emit("waiting", manager.devices, None)
                    failed = None
                    self.cancel.wait(config.RETRY_SECONDS)
                    continue
                monitor = Monitor(manager.face_check, self.sound)
                self.frames.clear()
                self.status.emit("live", manager.devices, manager.choice)
                start, count, fps = time.monotonic(), 0, manager.choice.fps
                try:
                    while not self.cancel.is_set():
                        image = manager.read()
                        if self.recalibrate.is_set():
                            self.recalibrate.clear()
                            monitor.reset()
                        monitor.sound = self.sound
                        reading = monitor.process(image)
                        count += 1
                        elapsed = time.monotonic() - start
                        if elapsed >= 1:
                            fps = count / elapsed
                            start, count = time.monotonic(), 0
                        self.frames.append((image, fps, reading))
                except (OSError, ValueError, cv2.error) as exc:
                    failed = manager.choice.device
                    logging.warning("Mất camera %s: %s", failed, exc)
                    self.status.emit("scan", manager.devices, None)
        except CancelledError:
            pass
        except Exception as exc:
            logging.exception("Lỗi luồng camera")
            self.status.emit("error", manager.devices, str(exc))
        finally:
            manager.close()


class DevicePicker(QComboBox):
    def __init__(self):
        super().__init__()
        self.chevron = icon("down", MUTED, 18)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.drawPixmap(self.width() - 28, self.height() // 2 - 9, self.chevron)
        painter.end()


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(390, 275)
        self.image = QImage()
        self.mirror = False
        self.title = self.hint = ""
        self.logo = icon("camera", MINT, 36)

    def message(self, title, hint):
        self.image = QImage()
        self.title, self.hint = title, hint
        self.update()

    def show_frame(self, rgb):
        h, w = rgb.shape[:2]
        self.image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)
        p.setClipPath(path)
        p.fillRect(rect, QColor("#0a0e12"))
        w, h = self.width(), self.height()
        if not self.image.isNull():
            size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0, 0, size.width(), size.height())
            target.moveCenter(self.rect().center())
            p.save()
            if self.mirror:
                p.translate(w, 0)
                p.scale(-1, 1)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(target, self.image)
            p.restore()
        else:
            p.setPen(QColor("#222c32"))
            for y in range(15, h, 21):
                for x in range(15, w, 21):
                    p.drawPoint(x, y)
            p.setPen(QPen(QColor("#43595b"), 2))
            for x, dx in ((24, 18), (w - 24, -18)):
                for y, dy in ((24, 18), (h - 24, -18)):
                    p.drawLine(x, y, x + dx, y)
                    p.drawLine(x, y, x, y + dy)
            cx, cy = w // 2, h // 2
            p.setBrush(QColor("#132824"))
            p.setPen(QColor("#23483f"))
            p.drawEllipse(cx - 36, cy - 74, 72, 72)
            p.drawPixmap(cx - 18, cy - 56, self.logo)
            font = p.font()
            font.setPixelSize(20)
            font.setWeight(QFont.Weight.DemiBold)
            p.setFont(font)
            p.setPen(QColor("#edf3f7"))
            p.drawText(QRect(10, cy + 10, w - 20, 34), CENTER, self.title)
            font.setPixelSize(14)
            font.setWeight(QFont.Weight.Normal)
            p.setFont(font)
            p.setPen(QColor(MUTED))
            p.drawText(QRect(30, cy + 47, w - 60, 66),
                       Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, self.hint)
        p.setPen(QColor("#2b343d"))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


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


class TiltPanel(QFrame):
    def __init__(self, sound):
        super().__init__()
        self.setObjectName("panel")
        box = layout(self, True, 16, 10)
        top = layout()
        top.addWidget(symbol("pulse", MINT, 20))
        self.score = label("Tilt  — / 100", "heading")
        top.addWidget(self.score)
        top.addStretch()
        self.sound = QCheckBox("Âm báo")
        self.sound.setChecked(sound)
        top.addWidget(self.sound)
        self.reset = QPushButton("Hiệu chuẩn lại")
        self.reset.setStyleSheet("min-height:28px; font-size:13px")
        self.reset.setCursor(Qt.CursorShape.PointingHandCursor)
        top.addWidget(self.reset)
        box.addLayout(top)
        self.meter = Meter(9)
        box.addWidget(self.meter)
        self.message = label("", "muted")
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        row = layout(gap=10)
        self.bars = {}
        for key, name in (("lean", "Nhoài"), ("brow", "Nhíu mày"), ("squint", "Nheo mắt"),
                          ("press", "Mím môi"), ("open", "Há miệng"), ("shake", "Lắc đầu"),
                          ("slam", "Rung bàn"), ("jerk", "Giật đầu")):
            column = layout(vertical=True, gap=6)
            column.addWidget(label(name, "muted"))
            self.bars[key] = Meter()
            self.bars[key].setToolTip("Thanh đầy khi tín hiệu đạt ngưỡng hành vi.")
            column.addWidget(self.bars[key])
            row.addLayout(column, 1)
        box.addLayout(row)
        box.addWidget(separator())
        options = layout(gap=14)
        self.mic = QCheckBox("Tắt mic ≥ 70")
        self.enter = QCheckBox("Chặn Enter ≥ 80")
        self.mic.setToolTip("Mic mặc định toàn hệ thống · 15 giây ở 70, 30 giây ở 80, 60 giây ở 90.")
        self.enter.setToolTip("Enter toàn hệ thống · 30 giây ở 80, 60 giây ở 90. Lưu ý anti-cheat của game.")
        self.countdown = label("", "muted")
        self.unlock = QPushButton("Mở khóa ngay")
        self.unlock.setStyleSheet("min-height:28px; font-size:13px")
        self.unlock.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unlock.setToolTip("Khôi phục ngay và tắt cả hai tùy chọn.")
        options.addWidget(self.mic)
        options.addWidget(self.enter)
        options.addStretch()
        options.addWidget(self.countdown)
        options.addWidget(self.unlock)
        box.addLayout(options)
        method = layout()
        method.addWidget(label("Bộ chặn Enter", "muted"))
        self.enter_picker = DevicePicker()
        self.enter_picker.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.enter_picker.setStyleSheet("min-height:28px; font-size:13px")
        self.enter_picker.setCursor(Qt.CursorShape.PointingHandCursor)
        method.addWidget(self.enter_picker, 1)
        self.enter_info = label("", "muted")
        self.enter_info.setWordWrap(True)
        method.addWidget(self.enter_info, 1)
        box.addLayout(method)
        trials = layout()
        self.test_mic = QPushButton(f" Thử tắt mic · {config.TRIAL_SECONDS}s")
        self.test_enter = QPushButton(f" Thử chặn Enter · {config.TRIAL_SECONDS}s")
        self.test_mic.setToolTip("Tạm tắt mic mặc định toàn hệ thống. Mic đã tắt sẵn sẽ giữ nguyên.")
        for button, glyph in ((self.test_mic, "mic_off"), (self.test_enter, "enter")):
            button.setIcon(QIcon(icon(glyph, MINT, 16)))
            button.setStyleSheet("min-height:30px; font-size:13px")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            trials.addWidget(button)
        self.test_info = label("", "muted")
        self.test_info.setWordWrap(True)
        trials.addWidget(self.test_info, 1)
        box.addLayout(trials)
        self.problem = label()
        self.problem.setStyleSheet("color:#ffbf89; font-size:12px")
        self.problem.setWordWrap(True)
        self.problem.hide()
        box.addWidget(self.problem)

    def display(self, result):
        phase = result.phase if result else "idle"
        self.reset.setEnabled(phase not in ("idle", "off"))
        self.sound.setEnabled(phase != "off")
        for key, bar in self.bars.items():
            level = result.levels.get(key, 0) if result else 0
            bar.set(level, "#ffb861" if level >= 1 else MINT)
        if phase == "ready":
            score = result.score
            self.score.setText(f"Tilt  {int(score)} / 100")
            color = "#ff7676" if score >= config.ALERT_THRESHOLD else "#f1bc79" if score >= 30 else MINT
            self.meter.set(score / 100, color)
            text = " · ".join(LABELS[k] for k in result.recent) or "Đang theo dõi hành vi"
            if score >= 90:
                text = "Tilt rất cao · Hãy nghỉ một phút"
            elif result.alert or score >= config.ALERT_THRESHOLD:
                text = "Tilt cao · Hãy nghỉ một chút"
            elif score >= 45:
                text = "Thả lỏng một chút nhé"
            self.message.setText(text)
        else:
            progress = result.progress if result else 0
            calibrating = phase in ("calibrating", "eyes")
            self.score.setText(f"Hiệu chuẩn  {int(progress * 100)}%" if calibrating else "Tilt  — / 100")
            self.meter.set(progress if calibrating else 0, "#7cb8f8")
            self.message.setText({
                "idle": "Chờ kết nối camera để bắt đầu hiệu chuẩn.",
                "off": "Chỉ xem camera · Đã tắt đo Tilt.",
                "missing": "Chưa thấy mặt · Hãy nhìn thẳng vào camera.",
                "eyes": "Chưa thấy rõ hai mắt · Hãy chỉnh góc nhìn hoặc ánh sáng.",
                "calibrating": f"Ngồi như bình thường trong {config.CALIBRATION_SECONDS:.0f} giây.",
            }[phase])


class Window(QWidget):
    def __init__(self, backend, args, check=None):
        super().__init__()
        self.backend, self.args, self.check = backend, args, check
        self.index = args.camera_index
        self.session = None
        self.feedback = Feedback()
        self.reading = None
        self.feedback_until = 0
        self.running = True
        self.devices = []
        self.setObjectName("root")
        self.setWindowTitle("Tilt-O-Meter")
        self.setWindowIcon(QIcon(icon("pulse", MINT, 32)))
        self.setStyleSheet(STYLE)
        self.resize(1070, 720)
        root = layout(self, True, 20, 14)
        header = layout()
        header.addWidget(symbol("pulse", MINT, 34))
        header.addWidget(label("Tilt-O-Meter", "title"))
        header.addStretch()
        self.badge = label()
        header.addWidget(self.badge)
        root.addLayout(header)

        content = layout(gap=18)
        viewer = layout(vertical=True, gap=14)
        self.preview = Preview()
        viewer.addWidget(self.preview, 1)
        viewer.addWidget(self.metrics())
        self.tilt = TiltPanel(getattr(args, "sound", config.ALERT_SOUND))
        method = getattr(args, "enter_method", "auto")
        self.controls_os = Interventions(getattr(args, "mute_mic", False),
                                         getattr(args, "block_enter", False), enter_method=method)
        self.enter_options = options(self.controls_os.backend, method)
        for i, opt in enumerate(self.enter_options):
            self.tilt.enter_picker.addItem(opt.description)
            self.tilt.enter_picker.setItemData(i, opt.issue or opt.note or opt.key, Qt.ItemDataRole.ToolTipRole)
            if opt.key == method:
                self.tilt.enter_picker.setCurrentIndex(i)
        self.tilt.enter_picker.setVisible(len(self.enter_options) > 1)
        self.tilt.enter_info.setVisible(len(self.enter_options) == 1)
        self.tilt.mic.setChecked(self.controls_os.mic)
        self.tilt.enter.setChecked(self.controls_os.enter)
        self.tilt.mic.toggled.connect(self.set_actions)
        self.tilt.enter.toggled.connect(self.set_actions)
        self.tilt.unlock.clicked.connect(self.unlock)
        self.tilt.test_mic.clicked.connect(partial(self.start_trial, "mic"))
        self.tilt.test_enter.clicked.connect(partial(self.start_trial, "enter"))
        self.tested_methods = set()
        self.enter_received = False
        self.tilt.mic.setEnabled(not getattr(args, "camera_only", False))
        self.tilt.enter_picker.currentIndexChanged.connect(self.choose_enter)
        self.choose_enter(self.tilt.enter_picker.currentIndex())
        self.tilt.reset.clicked.connect(self.recalibrate)
        self.tilt.sound.toggled.connect(self.set_sound)
        viewer.addWidget(self.tilt)
        content.addLayout(viewer, 1)
        content.addWidget(self.controls())
        root.addLayout(content, 1)

        footer = layout(gap=7)
        footer.addWidget(symbol("lock", size=15))
        footer.addWidget(label("Xử lý trên máy · Không lưu hình ảnh", "muted"))
        footer.addStretch()
        footer.addWidget(label(backend.INFO, "muted"))
        root.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.render_frame)
        self.timer.start(33)
        self.restart(args.rescan)

    def choose_enter(self, index):
        method = self.enter_options[index]
        previous = self.controls_os.enter_method
        if previous != method.key:
            self.enter_received = False
            self.controls_os.trial_result = ""
            for i, opt in enumerate(self.enter_options):
                if opt.key == previous:
                    self.tilt.enter_picker.setItemText(i, self.method_description(opt))
        self.controls_os.enter_method = method.key
        self.tilt.enter_info.setText(self.method_description(method))
        self.tilt.enter_info.setToolTip(method.note or method.issue)
        self.tilt.enter_picker.setToolTip(method.issue or method.note)
        self.tilt.enter.setToolTip(method.issue or (
            "30 giây ở 80, 60 giây ở 90. Lưu ý anti-cheat. " + method.note))
        available = not method.issue and not getattr(self.args, "camera_only", False)
        if not available:
            self.tilt.enter.setChecked(False)
        self.tilt.enter.setEnabled(available)
        self.tilt.test_enter.setToolTip(method.issue or (
            "Thử chặn Enter toàn hệ thống. Thả các phím trước khi thử. " + method.note))
        self.set_actions()

    def method_description(self, method):
        if method.key in self.tested_methods:
            return f"{method.name} · Đã thử"
        return method.description

    def start_trial(self, key):
        if self.controls_os.start_trial(key):
            self.enter_received = False
            self.setFocus()
            self.refresh_actions()

    def set_actions(self):
        self.controls_os.enable(self.tilt.mic.isChecked(), self.tilt.enter.isChecked())
        self.refresh_actions()

    def unlock(self):
        self.controls_os.cancel_trial()
        self.controls_os.enable(False, False)
        self.tilt.mic.setChecked(False)
        self.tilt.enter.setChecked(False)

    def recalibrate(self):
        self.reading = None
        self.refresh_feedback()
        self.controls_os.cancel_trial()
        self.controls_os.reset()
        if self.session:
            self.session.recalibrate.set()

    def set_sound(self, enabled):
        if self.session:
            self.session.sound = enabled

    def metrics(self):
        panel = QWidget()
        row = layout(panel, gap=8)
        self.values = []
        for key, text in (("pulse", "Tốc độ"), ("sun", "Độ sáng"), ("size", "Độ phân giải")):
            if self.values:
                row.addStretch()
            row.addWidget(symbol(key, MINT, 16))
            row.addWidget(label(text, "muted"))
            value = label("—")
            self.values.append(value)
            row.addWidget(value)
        return panel

    def controls(self):
        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(304)
        box = layout(panel, True, 18, 9)
        heading = layout()
        heading.addWidget(symbol("settings", MINT, 20))
        heading.addWidget(label("Điều khiển camera", "heading"))
        heading.addStretch()
        box.addLayout(heading)
        box.addSpacing(4)
        box.addWidget(label("Webcam RGB", "muted"))
        self.combo = DevicePicker()
        self.combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.combo.activated.connect(self.select_device)
        self.update_devices([])
        box.addWidget(self.combo)
        box.addWidget(label("Độ phân giải", "muted"))
        self.resolution = DevicePicker()
        self.resolution.setCursor(Qt.CursorShape.PointingHandCursor)
        for name, (width, height) in config.RGB_SIZES.items():
            self.resolution.addItem(f"{name}  ·  {width} × {height}", name)
        preset = getattr(self.args, "rgb_resolution", config.RGB_DEFAULT)
        self.resolution.setCurrentIndex(self.resolution.findData(preset))
        self.resolution.setToolTip("Chỉ áp dụng cho webcam RGB. Tự giảm nếu tốc độ quá thấp.")
        self.resolution.activated.connect(self.change_resolution)
        box.addWidget(self.resolution)
        self.flip = QPushButton("  Lật ngang")
        self.flip.setIcon(QIcon(icon("mirror")))
        self.flip.setCheckable(True)
        self.flip.setStyleSheet("QPushButton:checked {color:#65e5bf; background:#214039}")
        self.flip.toggled.connect(self.mirror)
        box.addWidget(self.flip)
        box.addWidget(separator())
        self.details = []
        for title in ("Nguồn đang dùng", "Backend", "Định dạng"):
            row = layout()
            row.addWidget(label(title, "muted"))
            row.addStretch()
            value = label("—")
            self.details.append(value)
            row.addWidget(value)
            box.addLayout(row)
        box.addWidget(separator())
        box.addWidget(label(f"Phản hồi · {config.WINDOW_SECONDS:g} giây vừa qua", "muted"))
        buttons = layout(gap=8)
        self.label_tilt = QPushButton("Tôi đang cay")
        self.label_normal = QPushButton("Tôi bình thường")
        for button, key, color in ((self.label_tilt, "tilt", "#ffad91"),
                                   (self.label_normal, "normal", MINT)):
            button.setStyleSheet(f"QPushButton {{min-height:32px; font-size:13px; padding:0 4px}}"
                                 f"QPushButton:enabled {{color:{color}}}")
            button.setToolTip("Lưu mức tín hiệu trên máy, không lưu ảnh hay âm thanh. Không đổi điểm Tilt.")
            button.clicked.connect(partial(self.save_feedback, key))
            buttons.addWidget(button, 1)
        box.addLayout(buttons)
        self.feedback_info = label("", "muted")
        self.feedback_info.setWordWrap(True)
        box.addWidget(self.feedback_info)
        box.addStretch()
        self.scan = QPushButton("  Quét lại")
        self.scan.setObjectName("primary")
        self.scan.setIcon(QIcon(icon("refresh", "#10241f")))
        self.scan.clicked.connect(self.rescan)
        box.addWidget(self.scan)
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self.toggle_camera)
        box.addWidget(self.toggle)
        for button in panel.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        return panel

    def refresh_feedback(self):
        now = time.monotonic()
        ready = self.feedback.ready(self.reading, now)
        self.label_tilt.setEnabled(ready)
        self.label_normal.setEnabled(ready)
        if now < self.feedback_until:
            return
        if ready:
            mode = "Blendshapes" if self.reading.details else "Landmark"
            message = f"{mode} · Chỉ lưu khi bạn bấm"
        elif self.reading is not None and self.reading.phase == "ready":
            message = "Đang thu thập tín hiệu…"
        elif self.reading is not None and self.reading.phase == "off":
            message = "Đã tắt đo Tilt"
        else:
            message = "Cần thấy rõ mặt và hiệu chuẩn xong"
        self.feedback_info.setText(message)

    def save_feedback(self, key):
        now = time.monotonic()
        try:
            if not self.feedback.save(self.reading, key, now):
                return
            text = "Đã lưu · Đang cay" if key == "tilt" else "Đã lưu · Bình thường"
        except (ValueError, OSError) as exc:
            logging.warning("Không lưu được phản hồi: %s", exc)
            text = "Lưu thất bại · Kiểm tra thư mục samples"
        self.feedback_until = now + 3
        self.feedback_info.setText(text)
        self.refresh_feedback()

    def update_devices(self, devices):
        self.devices = devices
        self.combo.clear()
        self.combo.addItem("Tự chọn webcam RGB", None)
        for device in devices:
            name = device.name or f"Camera {device.index}"
            self.combo.addItem(f"#{device.index} · {name} ({device.backend})", device)
        if self.index is not None:
            if self.index in devices:
                self.combo.setCurrentIndex(devices.index(self.index) + 1)
            else:
                self.combo.addItem(f"Camera {self.index}", self.index)
                self.combo.setCurrentIndex(self.combo.count() - 1)

    def mirror(self, checked):
        self.preview.mirror = checked
        self.preview.update()

    def change_resolution(self):
        if self.running:
            self.restart(True)

    def select_device(self, index):
        self.index = self.combo.itemData(index)
        self.restart()

    def rescan(self):
        self.running = True
        self.restart(True)

    def toggle_camera(self):
        self.running = not self.running
        self.restart()

    def restart(self, rescan=False):
        self.controls_os.cancel_trial()
        self.rescanning = rescan
        self.toggle.setText("  Dừng camera" if self.running else "  Bật camera")
        self.toggle.setIcon(QIcon(icon("stop" if self.running else "play")))
        self.show_status("scan" if self.running else "paused", self.devices, None)
        if self.session:
            self.session.cancel.set()
        else:
            self.start_session()

    def start_session(self):
        if not self.running:
            return
        self.session = Session(self.backend, self.index, self.rescanning,
                               self.args.limit, self.check, config.RGB_SIZES[self.resolution.currentData()])
        self.session.sound = self.tilt.sound.isChecked()
        self.session.status.connect(self.on_status)
        self.session.finished.connect(self.finished)
        self.session.start()

    def finished(self):
        old, self.session = self.session, None
        old.deleteLater()
        if old.cancel.is_set():
            self.start_session()

    def on_status(self, state, devices, data):
        if self.sender() is self.session and not self.session.cancel.is_set():
            self.show_status(state, devices, data)

    def show_status(self, state, devices, data):
        self.state = state
        self.reading = None
        self.feedback_until = 0
        self.refresh_feedback()
        self.controls_os.reset()
        self.tilt.display(None)
        if self.devices != devices:
            self.update_devices(devices)
        active = state == "live"
        text = {"scan": "Đang quét", "waiting": "Chờ camera", "live": "Trực tiếp",
                "paused": "Đã dừng", "error": "Lỗi camera"}[state]
        color = MINT if active else "#f1bc79" if state in ("waiting", "error") else MUTED
        self.badge.setText(f"●   {text}")
        self.badge.setStyleSheet(f"background:#1d2329; color:{color}; padding:7px 14px; border-radius:15px")
        self.details[0].setToolTip("")
        for value in self.values + self.details:
            value.setText("—")
        if active:
            self.details[0].setText(f"RGB  ·  #{data.device.index}")
            self.details[0].setToolTip(str(data.device))
            self.details[1].setText(data.device.backend)
            self.details[2].setText(data.fmt)
            self.values[2].setText(f"{data.size[0]} × {data.size[1]}")
        elif state == "scan":
            self.preview.message("Đang tìm camera…", "Đang kiểm tra tín hiệu và tốc độ khung hình.")
        elif state == "paused":
            self.preview.message("Camera đã dừng", "Nhấn Bật camera để xem hình ảnh trực tiếp.")
        elif state == "waiting":
            title = "Chưa có nguồn phù hợp" if devices else "Chưa tìm thấy webcam RGB"
            hint = self.backend.HINT
            if self.index is not None:
                hint = "Chọn Tự chọn webcam RGB để thử thiết bị khác."
            self.preview.message(title, f"{hint}\nTự thử lại sau {config.RETRY_SECONDS} giây.")
        else:
            self.preview.message("Không mở được camera", str(data))
            self.running = False
            self.toggle.setText("  Bật camera")
            self.toggle.setIcon(QIcon(icon("play")))

    def refresh_actions(self):
        controls = self.controls_os
        self.tilt.countdown.setText(controls.status())
        picker = self.tilt.enter_picker
        selection = self.enter_options[picker.currentIndex()]
        trial = controls.trial
        available = controls.can_try()
        self.tilt.test_mic.setEnabled(available)
        self.tilt.test_enter.setEnabled(available and not selection.issue)
        message = controls.trial_result if available else ""
        if trial:
            if trial.cancelled:
                message = "Đang dừng thử…"
            elif trial.key not in controls.active:
                message = "Đang bắt đầu…"
            elif trial.key == "enter":
                self.tested_methods.add(selection.key)
                message = "Nhấn Enter trong cửa sổ này"
            else:
                message = "Đang thử tắt mic hệ thống"
        if self.enter_received and (trial or available):
            message = "Cửa sổ vẫn nhận được Enter"
        self.tilt.test_info.setText(message)
        description = self.method_description(selection)
        if "enter" in controls.errors:
            description = f"Lỗi · {selection.name}"
        elif "enter" in controls.active:
            description = f"Đang chặn · {selection.name}"
        if picker.count() == 1:
            self.tilt.enter_info.setText(description)
        elif picker.currentText() != description:
            picker.setItemText(picker.currentIndex(), description)
        picker.setEnabled(not (trial or controls.enter or "enter" in controls.active))
        self.tilt.unlock.setEnabled(bool(trial or controls.active or controls.mic or controls.enter))
        problem = " · ".join(controls.errors.copy().values())
        if not problem and picker.count() > 1:
            problem = selection.issue or (selection.note if selection.key != "auto" else "")
        self.tilt.problem.setText(problem)
        self.tilt.problem.setVisible(bool(problem))

    def render_frame(self):
        self.refresh_actions()
        if self.state == "live" and self.session and self.session.frames:
            image, fps, reading = self.session.frames.pop()
            self.reading = reading
            self.controls_os.update(reading)
            self.tilt.display(reading)
            self.preview.show_frame(image)
            self.values[0].setText(f"{fps:.1f} FPS")
            light = cv2.mean(cv2.cvtColor(image[::4, ::4], cv2.COLOR_RGB2GRAY))[0]
            self.values[1].setText(f"{light / 2.55:.0f}%")

        self.refresh_feedback()

    def keyPressEvent(self, event):
        trial = self.controls_os.trial
        if (trial and trial.key == "enter" and not trial.cancelled and time.monotonic() < trial.until
                and "enter" in self.controls_os.active
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)):
            self.enter_received = True
            return
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Q):
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.running = False
        self.timer.stop()
        self.controls_os.close()
        if self.session:
            self.session.cancel.set()
            self.session.wait()
        event.accept()


def create_app():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Inter", "Segoe UI", "Helvetica Neue", "Noto Sans", "Arial"])
    app.setFont(font)
    return app


def run_gui(app, backend, args, check):
    window = Window(backend, args, check)
    signal.signal(signal.SIGINT, lambda *_: window.close())
    window.show()
    return app.exec()
