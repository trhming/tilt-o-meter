"""Bảng điều khiển camera. Chỉ luồng Qt chính được cập nhật giao diện."""

import logging
import signal
import time
from collections import deque
from concurrent.futures import CancelledError
from dataclasses import replace
from functools import partial
from threading import Event

import cv2
from PyQt6.QtCore import QEvent, QRect, QRectF, QSignalBlocker, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFrame,
    QMenu, QPushButton, QSizePolicy, QSystemTrayIcon, QWidget,
)

import config
from actions import Interventions
from backends.enter import options
from behavior import Monitor
from dashboard import SessionStats, save_session
from dashboard_dialog import DashboardDialog
from feedback import Feedback
from settings import PROFILE_FIELDS, Settings
from settings_dialog import SettingsDialog
from tilt_engine import LABELS
from backends.stream import Stream
from camera import CameraManager

from ui_common import (MINT, MUTED, CENTER, STYLE, DevicePicker, Meter, icon, label,
                       symbol, layout, separator)


class Session(QThread):
    status = pyqtSignal(str, object, object)

    def __init__(self, backend, index, rescan, limit, check, rgb_size, settings, stats):
        super().__init__()
        self.settings, self.stats = settings, stats
        self.background = Event()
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
                monitor = Monitor(manager.face_check, self.sound, self.settings)
                self.frames.clear()
                economy = None
                self.status.emit("live", manager.devices, manager.choice)
                start, count, fps = time.monotonic(), 0, manager.choice.fps
                try:
                    while not self.cancel.is_set():
                        mode = (self.background.is_set(), self.settings.performance)
                        if mode != economy:
                            economy = mode
                            if hasattr(manager.stream, "set_economy"):
                                manager.stream.set_economy(*mode)
                        image = manager.read()
                        if self.recalibrate.is_set() or monitor.settings is not self.settings:
                            self.recalibrate.clear()
                            monitor = Monitor(manager.face_check, self.sound, self.settings)
                        monitor.sound = self.sound
                        reading = monitor.process(image)
                        if self.recalibrate.is_set() or self.cancel.is_set():
                            continue
                        self.stats.record(reading, time.monotonic())
                        count += 1
                        elapsed = time.monotonic() - start
                        if elapsed >= 1:
                            fps = count / elapsed
                            start, count = time.monotonic(), 0
                        self.frames.append((image, fps, reading, monitor.settings))
                except (OSError, ValueError, cv2.error) as exc:
                    self.stats.pause()
                    failed = manager.choice.device
                    logging.warning("Mất camera %s: %s", failed, exc)
                    self.status.emit("scan", manager.devices, None)
        except CancelledError:
            pass
        except Exception as exc:
            logging.exception("Lỗi luồng camera")
            self.status.emit("error", manager.devices, str(exc))
        finally:
            self.stats.pause()
            manager.close()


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


class TiltPanel(QFrame):
    def __init__(self, sound, prefs):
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
        self.mic = QCheckBox()
        self.enter = QCheckBox()
        self.set_thresholds(prefs)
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

    def set_thresholds(self, prefs):
        self.prefs = prefs
        self.mic.setText(f"Tắt mic ≥ {prefs.mic_at}")
        self.enter.setText(f"Chặn Enter ≥ {prefs.enter_at}")
        self.durations = (f"{prefs.both_seconds} giây ở {prefs.enter_at}, "
                          f"{prefs.high_seconds} giây ở {prefs.high_at}.")
        self.mic.setToolTip(f"Mic toàn hệ thống · {prefs.mic_seconds} giây ở {prefs.mic_at}, "
                            + self.durations)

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
            color = "#ff7676" if score >= self.prefs.alert else "#f1bc79" if score >= 30 else MINT
            self.meter.set(score / 100, color)
            text = " · ".join(LABELS[k] for k in result.recent) or "Đang theo dõi hành vi"
            if score >= self.prefs.high_at:
                text = "Tilt rất cao · Hãy nghỉ một phút"
            elif result.alert or score >= self.prefs.alert:
                text = "Tilt cao · Hãy nghỉ một chút"
            elif score >= self.prefs.reset:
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
        self.prefs = getattr(args, "settings", Settings())
        self.stats = SessionStats()
        self.history_saved = False
        self.settings_dialog = self.dashboard_dialog = None
        self.initializing = True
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
        self.profile_name = label("", "muted")
        header.addWidget(self.profile_name)
        self.show_profile()
        header.addStretch()
        self.dashboard_button = QPushButton("  Thống kê")
        self.settings_button = QPushButton("  Cài đặt")
        for button, glyph, slot in ((self.dashboard_button, "chart", self.open_dashboard),
                                    (self.settings_button, "settings", self.open_settings)):
            button.setIcon(QIcon(icon(glyph, MINT)))
            button.setStyleSheet("min-height:32px")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            header.addWidget(button)
        self.badge = label()
        header.addWidget(self.badge)
        root.addLayout(header)

        content = layout(gap=18)
        viewer = layout(vertical=True, gap=14)
        self.preview = Preview()
        viewer.addWidget(self.preview, 1)
        viewer.addWidget(self.metrics())
        self.tilt = TiltPanel(getattr(args, "sound", self.prefs.sound), self.prefs)
        method = getattr(args, "enter_method", "auto")
        self.controls_os = Interventions(getattr(args, "mute_mic", False),
                                         getattr(args, "block_enter", False), enter_method=method,
                                         settings=self.prefs, stats=self.stats)
        self.methods = options(self.controls_os.backend, method, mode=None)
        self.populate_enter(method)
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
        self.save_error = label()
        self.save_error.setStyleSheet("color:#ffac82")
        footer.addWidget(self.save_error)
        footer.addStretch()
        footer.addWidget(label(backend.INFO, "muted"))
        root.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.render_frame)
        self.timer.start(33)
        self.tray_icon = QSystemTrayIcon(self.windowIcon(), self)
        self.tray_menu = QMenu(self)
        self.tray_menu.addAction("Mở Tilt-O-Meter", self.restore_window)
        self.tray_camera = self.tray_menu.addAction("Dừng camera", self.toggle_camera)
        self.tray_menu.addAction("Mở khóa ngay", self.unlock)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Thoát", self.close)
        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.setToolTip("Tilt-O-Meter")
        self.tray_icon.activated.connect(self.tray_activated)
        self.configure_tray()
        self.initializing = False
        self.restart(args.rescan)

    def show_profile(self):
        tags = [self.prefs.profile]
        if self.prefs.adaptive:
            tags.append("Thích nghi")
        if self.prefs.performance:
            tags.append("15 FPS")
        self.profile_name.setText(" · ".join(tags))

    def configure_tray(self):
        was_visible = self.tray_icon.isVisible()
        self.tray_icon.setVisible(self.prefs.tray and QSystemTrayIcon.isSystemTrayAvailable())
        if was_visible and not self.tray_icon.isVisible() and self.isHidden():
            self.restore_window()

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_window()

    def restore_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self.minimize_to_tray)

    def minimize_to_tray(self):
        if self.isMinimized() and self.prefs.tray:
            self.configure_tray()
            if self.tray_icon.isVisible():
                self.hide()

    def open_settings(self):
        self.settings_dialog = self.open_dialog(self.settings_dialog, SettingsDialog)

    def open_dashboard(self):
        self.dashboard_dialog = self.open_dialog(self.dashboard_dialog, DashboardDialog)

    def open_dialog(self, dialog, factory):
        if dialog is None or not dialog.isVisible():
            if dialog is not None:
                dialog.deleteLater()
            dialog = factory(self)
            dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def action_choices(self, remember):
        if not remember:
            return dict(mute_mic=False, block_enter=False, enter_method="auto")
        if getattr(self.args, "camera_only", False):
            return {}
        return dict(mute_mic=self.tilt.mic.isChecked(), block_enter=self.tilt.enter.isChecked(),
                    enter_method=self.controls_os.enter_method)

    def remember(self, **changes):
        prefs = replace(self.prefs, **changes)
        if prefs == self.prefs:
            return
        self.prefs = prefs
        try:
            prefs.save()
            self.save_error.clear()
        except OSError as exc:
            self.save_error.setText("Không lưu được cài đặt")
            logging.warning("Không lưu được cài đặt: %s", exc)

    def apply_settings(self, prefs):
        mode_changed = prefs.enter_mode != self.prefs.enter_mode
        controls = self.controls_os
        if mode_changed and ("enter" in controls.active or controls.targets.get("enter", 0) > time.monotonic()
                             or (controls.trial and controls.trial.key == "enter")):
            raise ValueError("Hãy đợi chặn Enter kết thúc hoặc bấm Mở khóa ngay trước khi đổi chế độ.")
        if not prefs.remember_actions or not self.prefs.remember_actions:
            prefs = replace(prefs, **self.action_choices(prefs.remember_actions))
        prefs.save()
        self.save_error.clear()
        old, self.prefs = self.prefs, prefs
        self.show_profile()
        self.configure_tray()
        self.controls_os.settings = prefs
        self.tilt.set_thresholds(prefs)
        if mode_changed:
            self.enter_received = False
            controls.trial_result = ""
            controls.errors.pop("enter", None)
            self.populate_enter(controls.enter_method)
            self.choose_enter(self.tilt.enter_picker.currentIndex())
        else:
            self.enter_tooltip(self.enter_options[self.tilt.enter_picker.currentIndex()])
        if old.sound != prefs.sound:
            self.tilt.sound.setChecked(prefs.sound)
        self.flip.setChecked(prefs.mirror)
        if old.resolution != prefs.resolution:
            self.resolution.setCurrentIndex(self.resolution.findData(prefs.resolution))
            if self.running:
                self.restart(True)
        elif old.profile != prefs.profile or any(getattr(old, k) != getattr(prefs, k) for k in PROFILE_FIELDS):
            if self.session:
                self.session.settings = prefs
            self.recalibrate()

    def populate_enter(self, method):
        mode = self.prefs.enter_mode
        self.enter_options = [opt.for_mode(mode) for opt in self.methods]
        picker = self.tilt.enter_picker
        with QSignalBlocker(picker):
            picker.clear()
            for i, opt in enumerate(self.enter_options):
                picker.addItem(opt.description)
                picker.setItemData(i, opt.issue or opt.note or opt.key, Qt.ItemDataRole.ToolTipRole)
                if opt.key == method:
                    picker.setCurrentIndex(i)
        picker.setVisible(len(self.enter_options) > 1)
        self.tilt.enter_info.setVisible(len(self.enter_options) == 1)
        self.tilt.test_enter.setText(f" Thử chặn Enter · {mode.title()} · {config.TRIAL_SECONDS}s")

    def enter_tooltip(self, method):
        self.tilt.enter.setToolTip(method.issue or (
            self.tilt.durations + " Lưu ý anti-cheat. " + method.note))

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
        self.enter_tooltip(method)
        available = not method.issue and not getattr(self.args, "camera_only", False)
        if not available:
            self.tilt.enter.setChecked(False)
        self.tilt.enter.setEnabled(available)
        self.tilt.test_enter.setToolTip(method.issue or (
            "Thử chặn Enter toàn hệ thống. Thả các phím trước khi thử. " + method.note))
        self.set_actions()
        if self.settings_dialog and self.settings_dialog.isVisible():
            self.settings_dialog.update_mode_info()

    def method_description(self, method):
        if (method.key, self.prefs.enter_mode) in self.tested_methods:
            return f"{method.name} · Đã thử"
        return method.description

    def start_trial(self, key):
        if self.controls_os.start_trial(key):
            self.enter_received = False
            self.setFocus()
            self.refresh_actions()

    def set_actions(self):
        self.controls_os.enable(self.tilt.mic.isChecked(), self.tilt.enter.isChecked())
        if not self.initializing and self.prefs.remember_actions:
            self.remember(**self.action_choices(True))
        self.refresh_actions()

    def unlock(self):
        self.controls_os.cancel_trial()
        with QSignalBlocker(self.tilt.mic), QSignalBlocker(self.tilt.enter):
            self.tilt.mic.setChecked(False)
            self.tilt.enter.setChecked(False)
        self.set_actions()

    def recalibrate(self):
        self.reading = None
        self.refresh_feedback()
        self.controls_os.cancel_trial()
        self.controls_os.reset()
        if self.session:
            self.session.recalibrate.set()
            self.session.frames.clear()
            self.tilt.display(None)

    def set_sound(self, enabled):
        self.remember(sound=enabled)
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
        preset = getattr(self.args, "rgb_resolution", self.prefs.resolution)
        self.resolution.setCurrentIndex(self.resolution.findData(preset))
        self.resolution.setToolTip("Chỉ áp dụng cho webcam RGB. Tự giảm nếu tốc độ quá thấp.")
        self.resolution.activated.connect(self.change_resolution)
        box.addWidget(self.resolution)
        self.flip = QPushButton("  Lật ngang")
        self.flip.setIcon(QIcon(icon("mirror")))
        self.flip.setCheckable(True)
        self.flip.setStyleSheet("QPushButton:checked {color:#65e5bf; background:#214039}")
        self.flip.setChecked(self.prefs.mirror)
        self.preview.mirror = self.prefs.mirror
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
            if not self.feedback.save(self.reading, key, now, self.prefs):
                return
            if self.dashboard_dialog and self.dashboard_dialog.isVisible():
                self.dashboard_dialog.feedback[key] += 1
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
        self.remember(mirror=checked)
        self.preview.mirror = checked
        self.preview.update()

    def change_resolution(self):
        self.remember(resolution=self.resolution.currentData())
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
        self.tray_camera.setText("Dừng camera" if self.running else "Bật camera")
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
                               self.args.limit, self.check, config.RGB_SIZES[self.resolution.currentData()],
                               self.prefs, self.stats)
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
            self.tray_camera.setText("Bật camera")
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
                self.tested_methods.add((selection.key, self.prefs.enter_mode))
                if self.prefs.enter_mode == "strict":
                    message = f"Thử {selection.strict_shortcut}"
                else:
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
        background = not self.isVisible() or self.isMinimized()
        if self.session:
            if background:
                self.session.background.set()
            else:
                self.session.background.clear()
        if not background:
            self.refresh_actions()
        if self.state == "live" and self.session and self.session.frames:
            image, fps, reading, settings = self.session.frames.pop()
            if settings is not self.session.settings:
                return
            self.reading = reading
            self.controls_os.update(reading)
            if background:
                return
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
                and (self.prefs.enter_mode == "strict" or event.modifiers() in
                     (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier))):
            self.enter_received = True
            return
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Q):
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.tray_icon.hide()
        self.running = False
        self.timer.stop()
        self.controls_os.close()
        if self.session:
            self.session.cancel.set()
            self.session.wait()
        for dialog in (self.settings_dialog, self.dashboard_dialog):
            if dialog:
                dialog.close()
        if self.prefs.save_history and not self.history_saved:
            try:
                save_session(self.stats)
                self.history_saved = True
            except OSError as exc:
                logging.warning("Không lưu được thống kê: %s", exc)
        event.accept()
        if self.property("quitOnClose"):
            QApplication.quit()


def create_app():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Inter", "Segoe UI", "Helvetica Neue", "Noto Sans", "Arial"])
    app.setFont(font)
    return app


def run_gui(app, backend, args, check):
    window = Window(backend, args, check)
    window.setProperty("quitOnClose", True)
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: window.close())
    window.show()
    return app.exec()
