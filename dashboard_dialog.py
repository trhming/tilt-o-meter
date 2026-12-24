"""Thống kê của phiên GUI và các phiên đã lưu."""

from PyQt6.QtCore import QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QDialog, QWidget

from dashboard import feedback_counts, load_history
from tilt_engine import LABELS
from ui_common import CENTER, MINT, MUTED, DevicePicker, Meter, card, label, layout, separator, symbol


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


class Chart(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(160)
        self.series = []
        self.threshold = None
        self.span = 300
        self.setMouseTracking(True)
        self.cursor = None

    def mouseMoveEvent(self, event):
        self.cursor = event.position().x()
        self.update()

    def leaveEvent(self, event):
        self.cursor = None
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(MUTED))
        if not self.series:
            p.drawText(self.rect(), CENTER, "Biểu đồ sẽ hiện khi bắt đầu đo Tilt.")
            return
        left, right, top, bottom = 40, self.width() - 32, 12, self.height() - 30
        end = max(10, self.series[-1][0])
        start = max(0, end - self.span)

        def x(t):
            return left + (right - left) * (t - start) / (end - start)

        def y(score):
            return bottom - (bottom - top) * score / 100

        for level in (0, 25, 50, 75, 100):
            line = round(y(level))
            p.setPen(QColor("#333b46"))
            p.drawLine(left, line, right, line)
            p.setPen(QColor(MUTED))
            p.drawText(QRect(0, line - 10, 30, 20), CENTER, str(level))
        for i in range(6):
            t = round(start + i * (end - start) / 5)
            p.drawText(QRect(round(x(t)) - 36, bottom + 8, 72, 20), CENTER, clock(t))
        if self.threshold is not None:
            p.setPen(QPen(QColor("#e6aa68"), 1, Qt.PenStyle.DashLine))
            p.drawLine(left, round(y(self.threshold)), right, round(y(self.threshold)))

        fill = QLinearGradient(0, top, 0, bottom)
        fill.setColorAt(0, QColor(101, 229, 191, 100))
        fill.setColorAt(1, QColor(101, 229, 191, 5))
        p.setPen(QPen(QColor(MINT), 2))
        points = [(t, v) for t, v in self.series if t >= start]
        path = QPainterPath()
        for i, (t, score) in enumerate(points):
            pos = QPointF(x(t), y(score))
            if not i or t - points[i - 1][0] > 1:
                first = x(t)
                path = QPainterPath(pos)
            else:
                path.lineTo(pos)
            if i == len(points) - 1 or points[i + 1][0] - t > 1:
                p.drawPath(path)
                path.lineTo(x(t), bottom)
                path.lineTo(first, bottom)
                p.fillPath(path, fill)
                p.drawEllipse(pos, 2, 2)
        if self.cursor is not None and points:
            t, score = min(points, key=lambda point: abs(x(point[0]) - self.cursor))
            px = round(x(t))
            if abs(px - self.cursor) < 24:
                p.drawLine(px, top, px, bottom)
                rect = QRect(min(right - 138, max(left, px - 69)), top, 138, 26)
                p.fillRect(rect, QColor("#214039"))
                p.drawText(rect, CENTER, f"{clock(t)}  ·  {score:.1f}")


class DashboardDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("root")
        self.setWindowTitle("Thống kê · Tilt-O-Meter")
        self.resize(760, 630)
        self.history = load_history()
        self.feedback = feedback_counts()
        box = layout(self, True, 20, 12)
        header = layout()
        header.addWidget(symbol("chart", MINT, 24))
        header.addWidget(label("Thống kê", "title"))
        header.addStretch()
        self.session = DevicePicker()
        self.session.addItem("Phiên hiện tại")
        for row in self.history:
            self.session.addItem(row["started"])
        self.session.setMinimumWidth(238)
        header.addWidget(self.session)
        box.addLayout(header)

        panel, metrics = card()
        strip = layout()
        self.values = []
        for name in ("Theo dõi", "Trung bình", "Cao nhất", "Cảnh báo", "Tắt mic", "Chặn Enter"):
            if self.values:
                strip.addWidget(separator(True))
            column = layout(vertical=True, gap=5)
            column.addWidget(label(name, "muted"), alignment=CENTER)
            value = label("", "metric")
            column.addWidget(value, alignment=CENTER)
            self.values.append(value)
            strip.addLayout(column, 1)
        metrics.addLayout(strip)
        panel.setToolTip("Chỉ tính thời gian thấy mặt sau hiệu chuẩn và các can thiệp tự động thành công.")
        box.addWidget(panel)

        panel, graph = card()
        head = layout()
        head.addWidget(label("Điểm Tilt", "heading"))
        head.addWidget(label("Đỉnh mỗi giây", "muted"))
        head.addStretch()
        self.legend = label()
        self.legend.setStyleSheet("color:#e6aa68; font-size:13px")
        head.addWidget(self.legend)
        self.range = DevicePicker()
        self.range.setStyleSheet("min-height:30px")
        for minutes in (1, 5, 15):
            self.range.addItem(f"{minutes} phút", minutes * 60)
        self.range.setCurrentIndex(1)
        head.addWidget(self.range)
        graph.addLayout(head)
        self.chart = Chart()
        graph.addWidget(self.chart, 1)
        box.addWidget(panel, 1)

        panel, ranking = card()
        ranking.addWidget(label("Hành vi đóng góp nhiều điểm nhất", "heading"))
        panel.setToolTip("Tỷ lệ trên tổng điểm cộng trước khi suy giảm và giới hạn ở 100.")
        self.empty = label("Chưa có hành vi cộng điểm trong phiên này.", "muted")
        ranking.addWidget(self.empty)
        self.ranks = []
        for _ in range(3):
            row = layout()
            name, bar, percent = label(), Meter(8), label("", "muted")
            name.setMinimumWidth(182)
            percent.setMinimumWidth(45)
            row.addWidget(name)
            row.addWidget(bar, 1)
            row.addWidget(percent)
            ranking.addLayout(row)
            self.ranks.append((name, bar, percent))
        box.addWidget(panel)
        footer = layout()
        self.total = label("", "muted")
        self.storage = label("", "muted")
        footer.addWidget(self.total)
        footer.addStretch()
        footer.addWidget(self.storage)
        box.addLayout(footer)
        self.session.currentIndexChanged.connect(self.refresh)
        self.range.currentIndexChanged.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.refresh()

    def refresh(self):
        index = self.session.currentIndex()
        row = self.history[index - 1] if index else self.parent().stats.snapshot()
        values = [clock(row["seconds"]), f'{row["average"]:.1f}' if row["seconds"] else "—",
                  f'{row["peak"]:.1f}' if row["series"] else "—"]
        values.extend(str(row["counts"].get(k, 0)) for k in ("alerts", "mic", "enter"))
        for field, text in zip(self.values, values):
            field.setText(text)
        self.chart.series = row["series"]
        self.chart.span = self.range.currentData()
        self.chart.threshold = None if index else self.parent().prefs.alert
        self.legend.setText("" if index else f"┄  Ngưỡng hiện tại {self.chart.threshold}")
        self.chart.update()
        gains = row["gains"]
        total = sum(gains.values())
        keys = sorted(gains, key=gains.get, reverse=True) if total else []
        self.empty.setVisible(not keys)
        for i, (name, bar, percent) in enumerate(self.ranks):
            for widget in (name, bar, percent):
                widget.setVisible(i < len(keys))
            if i < len(keys):
                key = keys[i]
                share = gains[key] / total
                name.setText(LABELS[key])
                bar.set(share)
                percent.setText(f"{share:.1%}")
        mode = "Lưu phiên khi thoát" if self.parent().prefs.save_history else "Lưu lịch sử đang tắt"
        self.storage.setText("Phiên đã lưu" if index else mode)
        self.total.setText(f'Tất cả phản hồi đã lưu    ·    Bình thường  {self.feedback["normal"]}'
                           f'    ·    Đang cay  {self.feedback["tilt"]}')

    def done(self, result):
        self.timer.stop()
        super().done(result)
