"""Chỉnh các ngưỡng, độ nhạy và cách lưu dữ liệu trong ứng dụng."""

from dataclasses import replace

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QPushButton, QSlider,
                             QSpinBox, QTabWidget, QWidget)

import config
from feedback import analyze
from feedback_dialog import FeedbackDialog
from settings import LIMITS, SENSORS, PROFILE_FIELDS, PROFILES, Settings
from ui_common import DevicePicker, MINT, label, layout, separator, symbol

FORM_STYLE = """
QTabWidget::pane {background:#191d23; border:1px solid #30363e; border-radius:12px}
QTabBar::tab {background:#1c2229; border-radius:8px; margin-right:5px; padding:10px 12px; color:#a1abb8; margin-bottom:6px}
QTabBar::tab:hover {background:#28303a; color:#eef2f6}
QTabBar::tab:selected {background:#1b3633; color:#65e5bf; border-radius:8px}
QSpinBox {background:#101419; border:1px solid #353d47; border-radius:7px;
    padding:5px; font-size:14px}
QSpinBox:focus {border-color:#65e5bf}
QSlider::groove:horizontal {background:#333b47; height:5px; border-radius:2px}
QSlider::sub-page:horizontal {background:#52cbaa; border-radius:2px}
QSlider::handle:horizontal {background:#a7ffe4; border-radius:7px; width:14px; margin:-5px 0}
QPushButton#preset {min-height:28px; font-size:13px}
"""


class SettingsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("root")
        self.setWindowTitle("Cài đặt · Tilt-O-Meter")
        self.setStyleSheet(FORM_STYLE)
        self.resize(620, 605)
        self.fields = {}
        self.initial = parent.prefs
        box = layout(self, True, 20, 14)
        title = layout()
        title.addWidget(symbol("settings", MINT, 24))
        title.addWidget(label("Cài đặt", "title"))
        title.addStretch()
        box.addLayout(title)
        self.tabs = QTabWidget()
        box.addWidget(self.tabs, 1)
        self.profiles_page()
        self.sensitivity()
        self.thresholds()
        self.enter_controls()
        self.general()
        self.notice = label("", "muted")
        self.notice.setWordWrap(True)
        box.addWidget(self.notice)
        buttons = layout()
        self.defaults = QPushButton("Khôi phục mặc định")
        self.defaults.clicked.connect(self.reset_defaults)
        buttons.addWidget(self.defaults)
        buttons.addStretch()
        cancel = QPushButton("Hủy")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save = QPushButton("Lưu cài đặt")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.submit)
        buttons.addWidget(self.save)
        box.addLayout(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fill(parent.prefs)

    def page(self, name):
        widget = QWidget()
        self.tabs.addTab(widget, name)
        return layout(widget, True, 16, 9)

    def number(self, key, suffix=""):
        field = QSpinBox()
        field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        field.setRange(*LIMITS[key])
        field.setSuffix(suffix)
        field.setFixedWidth(88)
        field.setAlignment(Qt.AlignmentFlag.AlignCenter)
        field.setKeyboardTracking(False)
        self.fields[key] = field
        return field

    def slider(self, key, suffix=""):
        row = layout(gap=14)
        field = self.number(key, suffix)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(*LIMITS[key])
        slider.valueChanged.connect(field.setValue)
        field.valueChanged.connect(slider.setValue)
        slider.setValue(field.value())
        row.addWidget(slider, 1)
        row.addWidget(field)
        return row

    def profiles_page(self):
        box = self.page("Hồ sơ")
        box.addWidget(label("Hồ sơ sử dụng", "heading"))
        self.profile = DevicePicker()
        self.profile.addItems(PROFILES)
        self.profile.currentTextChanged.connect(self.choose_profile)
        box.addWidget(self.profile)
        hint = label("Mỗi hồ sơ có độ nhạy, ngưỡng, thời gian và hai tùy chọn dưới đây riêng. "
                     "Các lựa chọn mic và Enter dùng chung.", "muted")
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addWidget(separator())
        for key, name, detail in (
            ("adaptive", "Hiệu chuẩn thích nghi",
             "Cập nhật chậm tư thế và nét mặt trung tính khi bạn ngồi ổn định. Giới hạn theo lần hiệu chuẩn đầu."),
            ("performance", "Tiết kiệm CPU",
             "Giới hạn 15 FPS, xử lý ảnh tối đa 480 × 360. Khi thu nhỏ, giảm cả dữ liệu ảnh chuyển giữa các tiến trình.")):
            self.fields[key] = QCheckBox(name)
            box.addWidget(self.fields[key])
            text = label(detail, "muted")
            text.setWordWrap(True)
            box.addWidget(text)
        box.addWidget(separator())
        self.report_dialog = None
        self.analysis = QPushButton("Phân tích phản hồi")
        self.analysis.clicked.connect(self.analyze_feedback)
        box.addWidget(self.analysis)
        tip = label("So sánh nhãn Bình thường và Đang cay để xem gợi ý chỉnh độ nhạy.", "muted")
        tip.setWordWrap(True)
        box.addWidget(tip)
        box.addStretch()

    def draft_profile(self):
        return replace(self.draft, **{key: self.value(key) for key in PROFILE_FIELDS})

    def choose_profile(self, name):
        try:
            self.draft = self.draft_profile().switch(name)
        except ValueError as exc:
            with QSignalBlocker(self.profile):
                self.profile.setCurrentText(self.draft.profile)
            self.error(exc)
            return
        self.fill_profile()

    def fill_profile(self):
        with QSignalBlocker(self.profile):
            self.profile.setCurrentText(self.draft.profile)
        for key in PROFILE_FIELDS:
            self.set_value(key, getattr(self.draft, key))
        self.notice.setStyleSheet("")
        self.notice.setText("Đổi hồ sơ hoặc thông số nhận diện sẽ đặt lại điểm và hiệu chuẩn lại.")

    def reset_defaults(self):
        # Chỉ đặt lại hồ sơ hiện tại và tùy chọn chung. Giữ các hồ sơ khác.
        name = self.draft.profile
        self.fill(Settings(profile=name, profiles=self.draft.profiles, **PROFILES[name]), restoring=True)

    def analyze_feedback(self):
        try:
            prefs = self.draft_profile()
            report = analyze(prefs)
        except (OSError, ValueError) as exc:
            self.error(exc)
            return
        if self.report_dialog:
            self.report_dialog.close()
        dialog = self.report_dialog = FeedbackDialog(self, prefs, report)

        def apply_selected():
            try:
                if self.draft_profile() != prefs:
                    raise ValueError("Hồ sơ đã thay đổi. Hãy phân tích lại trước khi áp dụng.")
            except ValueError as exc:
                self.error(exc)
                return
            for key, checkbox in dialog.choices.items():
                if checkbox.isChecked():
                    self.set_value(key, report.changes[key])
            self.tabs.setCurrentIndex(1)

        dialog.accepted.connect(apply_selected)
        dialog.finished.connect(self.close_report)
        dialog.show()

    def close_report(self):
        dialog, self.report_dialog = self.report_dialog, None
        dialog.deleteLater()

    def done(self, result):
        if self.report_dialog:
            self.report_dialog.close()
        super().done(result)

    def sensitivity(self):
        box = self.page("Độ nhạy")
        row = layout()
        row.addWidget(label("Áp dụng cho tất cả", "muted"))
        row.addStretch()
        for name, value in (("Thấp", 75), ("Chuẩn", 100), ("Cao", 125)):
            button = QPushButton(name)
            button.setObjectName("preset")
            button.clicked.connect(lambda _, v=value: self.preset(v))
            row.addWidget(button)
        box.addLayout(row)
        box.addWidget(separator())
        for key, name in SENSORS.items():
            row = layout()
            text = label(name)
            text.setFixedWidth(112)
            row.addWidget(text)
            row.addLayout(self.slider(key, " %"), 1)
            box.addLayout(row)
        box.addStretch()
        box.addWidget(label("100% là mức gốc. Giảm độ nhạy nếu một hành vi thường bị nhận nhầm.", "muted"))

    def preset(self, value):
        for key in SENSORS:
            self.fields[key].setValue(value)

    def stepper(self, key, suffix=""):
        row = layout(gap=4)
        field = self.number(key, suffix)
        field.setFixedWidth(60)
        for text, action in (("−", field.stepDown), ("+", field.stepUp)):
            button = QPushButton(text)
            button.setStyleSheet("min-height:30px; padding:0")
            button.setFixedWidth(28)
            button.setAutoRepeat(True)
            button.clicked.connect(action)
            row.addWidget(button)
        row.insertWidget(1, field)
        row.addStretch()
        return row

    def thresholds(self):
        box = self.page("Điểm và thời gian")
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(13)
        for col, text in enumerate(("Mức Tilt", "Từ điểm", "Thời gian")):
            grid.addWidget(label(text, "muted"), 0, col)
        rows = (("Cảnh báo nghỉ", "alert", None), ("Tắt mic", "mic_at", "mic_seconds"),
                ("Tắt mic và chặn Enter", "enter_at", "both_seconds"),
                ("Tilt rất cao", "high_at", "high_seconds"))
        for i, (name, key, duration) in enumerate(rows, 1):
            grid.addWidget(label(name), i, 0)
            grid.addLayout(self.stepper(key), i, 1)
            if duration:
                grid.addLayout(self.stepper(duration, " s"), i, 2)
            else:
                grid.addWidget(label("              —", "muted"), i, 2)
        grid.setColumnStretch(0, 1)
        box.addLayout(grid)
        hint = label("Chỉ thực hiện các hành động đã bật. Ở mức rất cao, thời gian được tính lại.", "muted")
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addWidget(separator())
        box.addWidget(label("Thời gian suy giảm điểm"))
        box.addLayout(self.slider("decay", " s"))
        box.addWidget(label("Giá trị càng nhỏ, điểm Tilt càng giảm nhanh.", "muted"))
        box.addWidget(label("Khoảng nghỉ giữa hai cảnh báo"))
        box.addLayout(self.slider("cooldown", " s"))
        box.addStretch()

    def enter_controls(self):
        box = self.page("Chặn Enter")
        box.addWidget(label("Chế độ chặn", "heading"))
        self.enter_mode = DevicePicker()
        self.enter_mode.addItem("Standard  ·  Chỉ Enter", "standard")
        self.enter_mode.addItem("Strict  ·  Cả tổ hợp phím", "strict")
        box.addWidget(self.enter_mode)
        for title, detail in (
            ("Standard", "Chặn Enter thường và Enter trên bàn phím số khi nhấn riêng. "
                         "Giữ nguyên các tổ hợp như Shift + Enter và Super + Enter."),
            ("Strict", "Chặn cả Enter khi giữ Super, Ctrl, Alt hoặc Shift. Một số phím tắt "
                       "dành riêng cho hệ điều hành hoặc game có thể vẫn hoạt động.")):
            box.addSpacing(4)
            box.addWidget(label(title))
            text = label(detail, "muted")
            text.setWordWrap(True)
            box.addWidget(text)
        box.addWidget(separator())
        self.mode_info = label()
        self.mode_info.setWordWrap(True)
        box.addWidget(self.mode_info)
        self.enter_mode.currentIndexChanged.connect(self.update_mode_info)
        tip = label("Lưu cài đặt rồi bấm Thử chặn Enter ở cửa sổ chính. Thả hết phím trước khi thử. "
                    "Sau 3 giây, thử lại để kiểm tra phím tắt đã hoạt động trở lại.", "muted")
        tip.setWordWrap(True)
        box.addWidget(tip)
        box.addStretch()

    def update_mode_info(self):
        parent = self.parent()
        option = parent.methods[parent.tilt.enter_picker.currentIndex()]
        mode = self.enter_mode.currentData()
        issue = option.for_mode(mode).issue
        self.mode_info.setStyleSheet("color:#ffac82" if issue else f"color:{MINT}")
        self.mode_info.setText(f"{option.name} · {issue or mode.title()}")

    def general(self):
        box = self.page("Ứng dụng")
        box.addWidget(label("Camera và âm thanh", "heading"))
        self.resolution = DevicePicker()
        for name, (width, height) in config.RGB_SIZES.items():
            self.resolution.addItem(f"{name}  ·  {width} × {height}", name)
        box.addWidget(self.resolution)
        for key, text in (("mirror", "Lật ngang hình xem trước"), ("sound", "Phát âm cảnh báo")):
            self.fields[key] = QCheckBox(text)
            box.addWidget(self.fields[key])
        box.addWidget(separator())
        self.fields["tray"] = QCheckBox("Ẩn vào khay hệ thống khi thu nhỏ")
        box.addWidget(self.fields["tray"])
        box.addWidget(label("Nếu máy không có khay hệ thống, cửa sổ vẫn ở thanh tác vụ.", "muted"))
        box.addWidget(separator())
        box.addWidget(label("Lưu trên máy này", "heading"))
        for key, name, detail in (
            ("remember_actions", "Nhớ lựa chọn mic và Enter khi mở lại GUI",
             "Lưu các ô đã chọn và bộ chặn Enter ở cửa sổ chính. Bấm Mở khóa ngay sẽ bỏ cả hai lựa chọn."),
            ("save_history", "Lưu thống kê 20 phiên gần nhất",
             "Khi đóng ứng dụng, lưu số liệu tổng hợp và biểu đồ 15 phút cuối. Không lưu ảnh hoặc âm thanh.")):
            self.fields[key] = QCheckBox(name)
            box.addWidget(self.fields[key])
            text = label(detail, "muted")
            text.setWordWrap(True)
            box.addWidget(text)
            box.addSpacing(6)
        box.addStretch()

    def set_value(self, key, value):
        field = self.fields[key]
        if isinstance(field, QCheckBox):
            field.setChecked(value)
        else:
            field.setValue(value)

    def value(self, key):
        field = self.fields[key]
        return field.isChecked() if isinstance(field, QCheckBox) else field.value()

    def fill(self, prefs, restoring=False):
        self.restoring = restoring
        self.draft = prefs
        self.fill_profile()
        for key in self.fields.keys() - set(PROFILE_FIELDS):
            self.set_value(key, getattr(prefs, key))
        self.resolution.setCurrentIndex(self.resolution.findData(prefs.resolution))
        self.enter_mode.setCurrentIndex(self.enter_mode.findData(prefs.enter_mode))
        self.update_mode_info()

    def error(self, exc):
        self.notice.setStyleSheet("color:#ffac82")
        self.notice.setText(str(exc))

    def submit(self):
        data = {k: self.value(k) for k in self.fields}
        data.update(profile=self.draft.profile, profiles=self.draft.profiles,
                    resolution=self.resolution.currentData(), enter_mode=self.enter_mode.currentData())
        # Giữ các thay đổi bên cửa sổ chính khi hộp thoại đang mở.
        if not self.restoring:
            data = {k: v for k, v in data.items() if v != getattr(self.initial, k)}
        try:
            prefs = replace(self.parent().prefs, **data)
            self.parent().apply_settings(prefs)
        except (ValueError, OSError) as exc:
            self.error(exc)
            return
        self.accept()
