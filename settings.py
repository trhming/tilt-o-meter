"""Tùy chọn cục bộ. Mỗi lần lưu tạo một bản cấu hình bất biến."""

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import config

SENSORS = {"lean": "Nhoài người", "brow": "Nhíu mày", "squint": "Nheo mắt",
           "slam": "Rung bàn", "jerk": "Giật đầu", "shake": "Lắc đầu",
           "press": "Mím môi", "open": "Há miệng"}
LIMITS = {key: (50, 150) for key in SENSORS}
LIMITS.update(alert=(10, 97), mic_at=(11, 98), enter_at=(12, 99), high_at=(13, 100),
              mic_seconds=(1, 60), both_seconds=(1, 60), high_seconds=(1, 60),
              decay=(2, 30), cooldown=(1, 180))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
        tmp.replace(path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Settings:
    lean: int = 100
    brow: int = 100
    squint: int = 100
    slam: int = 100
    jerk: int = 100
    shake: int = 100
    press: int = 100
    open: int = 100
    alert: int = config.ALERT_THRESHOLD
    mic_at: int = config.INTERVENTIONS[0][0]
    enter_at: int = config.INTERVENTIONS[1][0]
    high_at: int = config.INTERVENTIONS[2][0]
    mic_seconds: int = config.INTERVENTIONS[0][1]
    both_seconds: int = config.INTERVENTIONS[1][2]
    high_seconds: int = config.INTERVENTIONS[2][2]
    decay: int = int(config.DECAY_SECONDS)
    cooldown: int = config.ALERT_COOLDOWN
    sound: bool = config.ALERT_SOUND
    mirror: bool = False
    resolution: str = config.RGB_DEFAULT
    remember_actions: bool = False
    mute_mic: bool = False
    block_enter: bool = False
    enter_method: str = "auto"
    enter_mode: str = "standard"
    save_history: bool = False

    def __post_init__(self):
        for name, (lower, upper) in LIMITS.items():
            value = getattr(self, name)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"{name} cần nằm trong khoảng {lower}–{upper}.")
        if not self.alert < self.mic_at < self.enter_at < self.high_at:
            raise ValueError("Ngưỡng phải tăng dần từ cảnh báo đến mic, Enter và mức cao nhất.")
        if not self.mic_seconds <= self.both_seconds <= self.high_seconds:
            raise ValueError("Thời gian can thiệp không được giảm khi Tilt tăng.")
        # Bộ hẹn giờ dự phòng trên Wayland kết thúc sau 95 giây.
        if self.both_seconds + self.high_seconds > 90:
            raise ValueError("Tổng thời gian hai mức cuối phải từ 90 giây trở xuống.")
        if self.enter_mode not in ("standard", "strict"):
            raise ValueError("Chế độ chặn Enter không hợp lệ.")
        if self.resolution not in config.RGB_SIZES or not isinstance(self.enter_method, str):
            raise ValueError("Thiết bị không hợp lệ.")
        if any(type(v) is not bool for v in (self.sound, self.mirror, self.remember_actions,
                                             self.mute_mic, self.block_enter, self.save_history)):
            raise ValueError("Tùy chọn bật/tắt không hợp lệ.")

    @property
    def reset(self):
        return min(config.ALERT_RESET, self.alert - 5)

    @property
    def interventions(self):
        return ((self.mic_at, self.mic_seconds, 0),
                (self.enter_at, self.both_seconds, self.both_seconds),
                (self.high_at, self.high_seconds, self.high_seconds))

    def save(self):
        write_json(config.SETTINGS_FILE, asdict(self))

    @classmethod
    def load(cls):
        try:
            return cls(**json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8")))
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError) as exc:
            logging.warning("Không đọc được cài đặt, dùng mặc định. %s", exc)
        return cls()
