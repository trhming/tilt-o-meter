"""Các giá trị khởi đầu cho bản thử camera, cần tinh chỉnh trên phần cứng thật."""

from pathlib import Path

# Cố định phiên bản và kiểm tra nội dung trước khi MediaPipe đọc tệp.
FACE_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/"
                  "face_landmarker/float16/1/face_landmarker.task")
FACE_MODEL_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
FACE_MODEL_BYTES = 3758596

CACHE = Path(__file__).with_name("camera_cache.json")
FACE_MODEL = Path(__file__).with_name("models") / "face_landmarker.task"
USE_BLENDSHAPES = True
FEEDBACK_FILE = Path(__file__).with_name("samples") / "tilt_feedback.jsonl"
WINDOW_SECONDS = 4.0
FPS = 20
MIN_FPS = 14.5  # Dung sai cho luồng 15 FPS.
MAX_SIZE = (640, 480)  # Kích thước tối đa khi xử lý hành vi
RGB_SIZES = {"720p": (1280, 720), "1080p": (1920, 1080)}
RGB_DEFAULT = "720p"
OPEN_TIMEOUT = 12
FRAME_TIMEOUT = 2.5
RETRY_SECONDS = 4
BAD_SECONDS = 2
WARMUP = 5
SAMPLES = 12
MIN_BRIGHTNESS = 16
MAX_BRIGHTNESS = 248
MIN_CONTRAST = 5
WEIGHTS = {"fps": 15, "light": 20, "face": 40}

# Mốc khởi đầu thực nghiệm. Kích thước mặt, EAR và khoảng mày là tỷ lệ.
CALIBRATION_SECONDS = 6.0
FACE_LOST_SECONDS = 3.0
MAX_FRAME_GAP = 0.30
LEAN_GAIN = 0.16
BROW_DROP = 0.10
EAR_DROP = 0.20
SQUINT_CONFIRM = 0.15     # giây cần giữ trước khi hiện tín hiệu nheo mắt
EYE_LOOK_DOWN = 0.55      # bỏ qua khi cả hai mắt nhìn xuống rõ
EYE_LOOK_DOWN_GAIN = 0.20 # độ tăng tối thiểu so với hướng nhìn khi hiệu chuẩn
EYE_BLINK = 0.65
TENSION_RELEASE = 0.75    # tỷ lệ so với ngưỡng kích hoạt
TENSION_RELAX_SECONDS = 0.70
HEAD_GAIN = 0.105         # phần chiều rộng mặt di chuyển theo trục dọc
SHAKE_GAIN = 0.009        # phần chiều rộng ảnh dịch chuyển trong một khung
FLASH_CHANGE = 28         # chênh lệch độ sáng trung bình trên thang 255
# Độ tăng so với mức trung tính, theo thứ tự mày, mắt, môi và hàm.
EXPRESSION_GAINS = (0.25, 0.23, 0.30, 0.32)
TURN_GAIN = 0.075         # độ lệch mũi so với bề ngang mặt
TURN_SECONDS = 2.2
RUSH_SECONDS = 0.55
JAW_SECONDS = 0.35
TENSION_MAX_GAIN = 1.25
DECAY_SECONDS = 9.0
# (điểm khi bắt đầu, điểm/giây khi duy trì, thời gian xác nhận, khoảng nghỉ)
SIGNALS = {
    "lean": (14, 4.5, 0.45, 2.0),
    "tension": (18, 6, 0.35, 1.5),
    "slam": (35, 0, 0, 1.2),
    "jerk": (18, 0, 0, 1.0),
    "shake": (14, 0, 0, 2.5),
    "press": (9, 2.5, 0.40, 2.5),
    "jaw": (10, 0, 0.08, 3.0),
}
ALERT_THRESHOLD = 60
ALERT_RESET = 45
ALERT_COOLDOWN = 30
ALERT_SOUND = True

# Mỗi dòng gồm ngưỡng Tilt, số giây tắt mic và số giây chặn Enter.
INTERVENTIONS = ((70, 15, 0), (80, 30, 30), (90, 60, 60))
MUTE_MIC = False
BLOCK_ENTER = False
TRIAL_SECONDS = 3

LOCAL_DIR = Path(__file__).with_name("tilt-local")
SETTINGS_FILE = LOCAL_DIR / "settings.json"
HISTORY_FILE = LOCAL_DIR / "sessions.json"
