"""Hộp thoại tải model trước khi bật camera, chạy mạng trên luồng riêng."""

from concurrent.futures import CancelledError

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

import config
from model_manager import ModelError, ensure_model, model_ready


class Download(QThread):
    progress = pyqtSignal(int, int)

    def run(self):
        self.error = None
        try:
            ensure_model(self.progress.emit, self.isInterruptionRequested)
        except CancelledError:
            pass
        except (ModelError, OSError) as exc:
            self.error = str(exc)


class ModelDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Tilt-O-Meter")
        self.setObjectName("root")
        self.setFixedWidth(460)
        self.camera_only = False
        self.closing = False
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 22, 22, 22)
        box.setSpacing(14)
        title = QLabel("Chuẩn bị Face Landmarker")
        title.setObjectName("heading")
        box.addWidget(title)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.setRange(0, config.FACE_MODEL_BYTES)
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar.setStyleSheet("QProgressBar {background:#232931; border-radius:6px; height:20px}"
                               "QProgressBar::chunk {background:#237a65; border-radius:6px}")
        box.addWidget(self.bar)
        row = QHBoxLayout()
        self.retry = QPushButton("Thử lại")
        self.retry.setObjectName("primary")
        self.retry.clicked.connect(self.begin)
        self.camera = QPushButton("Chỉ xem camera")
        self.camera.clicked.connect(self.preview)
        self.cancel = QPushButton("Đóng")
        self.cancel.clicked.connect(self.reject)
        for button in (self.retry, self.camera, self.cancel):
            row.addWidget(button)
        box.addLayout(row)
        self.worker = Download(self)
        self.worker.progress.connect(self.progress)
        self.worker.finished.connect(self.complete)
        self.begin()

    def begin(self):
        self.retry.hide()
        self.camera.hide()
        self.bar.setValue(0)
        self.message.setText("Đang tải từ Google. Những lần sau có thể dùng model đã lưu trên máy.")
        self.worker.start()

    def progress(self, done, total):
        self.bar.setValue(done)
        if not self.closing:
            self.message.setText(f"Đã tải {done/1e6:.2f} / {total/1e6:.2f} MB từ Google")

    def complete(self):
        if self.closing:
            super().reject()
        elif self.worker.error:
            self.message.setText(self.worker.error)
            self.retry.show()
            self.camera.show()
        else:
            self.accept()

    def preview(self):
        self.camera_only = True
        self.accept()

    def reject(self):
        if self.worker.isRunning():
            self.closing = True
            self.worker.requestInterruption()
            self.message.setText("Đang hủy tải…")
            self.cancel.setEnabled(False)
        else:
            super().reject()


def prepare_model(style):
    try:
        if model_ready():
            return config.FACE_MODEL
    except ModelError:
        pass  # Luồng tải báo lỗi đọc tệp và cho phép chọn chế độ camera.
    dialog = ModelDialog()
    dialog.setStyleSheet(style)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        raise CancelledError
    return None if dialog.camera_only else config.FACE_MODEL
