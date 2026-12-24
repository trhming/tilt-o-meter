"""Xem và chọn đề xuất, không tự ghi cài đặt hay kích hoạt can thiệp."""

from PyQt6.QtWidgets import QCheckBox, QDialog, QGridLayout, QPushButton

from settings import SENSORS
from ui_common import label, layout, card


class FeedbackDialog(QDialog):
    def __init__(self, parent, prefs, report):
        super().__init__(parent)
        self.setObjectName("root")
        self.setWindowTitle("Phân tích phản hồi · Tilt-O-Meter")
        self.resize(585, 500)
        box = layout(self, True, 20, 14)
        box.addWidget(label(f"Phản hồi · {prefs.profile}", "title"))
        normal, tilt = report.counts["normal"], report.counts["tilt"]
        box.addWidget(label(f"Bình thường  {normal}     ·     Đang cay  {tilt}     ·     Bỏ qua  {report.skipped}", "muted"))
        panel, body = card()
        body.addWidget(label("Số lần tín hiệu đạt ngưỡng trong các đoạn 4 giây", "heading"))
        grid = QGridLayout()
        grid.setVerticalSpacing(10)
        for c, text in enumerate(("Tín hiệu", "Bình thường", "Đang cay", "Độ nhạy")):
            grid.addWidget(label(text, "muted"), 0, c)
        self.choices = {}
        for i, (key, title) in enumerate(SENSORS.items(), 1):
            grid.addWidget(label(title), i, 0)
            for c, tag in enumerate(("normal", "tilt"), 1):
                grid.addWidget(label(str(report.hits[tag, key])), i, c)
            current = getattr(prefs, key)
            if key in report.changes:
                field = self.choices[key] = QCheckBox(f"{current} → {report.changes[key]}%")
            else:
                field = label(f"{current}%", "muted")
            grid.addWidget(field, i, 3)
        body.addLayout(grid)
        box.addWidget(panel)
        if min(normal, tilt) < 3:
            hint = "Cần ít nhất 3 đoạn mỗi nhãn với cùng hồ sơ, độ nhạy, hiệu chuẩn thích nghi và chế độ hiệu năng."
        elif not self.choices:
            hint = "Chưa có tín hiệu đủ bằng chứng để đề xuất thay đổi."
        else:
            hint = "Chọn các đề xuất muốn thử. Kiểm tra lại ở tab Độ nhạy trước khi lưu."
        message = label(hint + " Bỏ qua dữ liệu cũ, khác cấu hình hoặc thiếu mẫu.", "muted")
        message.setWordWrap(True)
        box.addWidget(message)
        buttons = layout()
        buttons.addStretch()
        close = QPushButton("Đóng")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        self.apply = QPushButton("Dùng mục đã chọn")
        self.apply.setObjectName("primary")
        self.apply.setEnabled(False)
        for option in self.choices.values():
            option.toggled.connect(self.selection_changed)
        self.apply.clicked.connect(self.accept)
        buttons.addWidget(self.apply)
        box.addLayout(buttons)

    def selection_changed(self):
        self.apply.setEnabled(any(field.isChecked() for field in self.choices.values()))
