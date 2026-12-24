"""Thống kê theo thời gian theo dõi thực, không lưu khung hình hoặc landmark."""

import json
import logging
import math
from collections import Counter, deque
from datetime import datetime
from threading import Lock

import config
from settings import write_json
from tilt_engine import LABELS

HISTORY_LIMIT = 20
GRAPH_SECONDS = 900


class SessionStats:
    def __init__(self):
        self.lock = Lock()
        self.started = datetime.now().strftime("%d/%m/%Y · %H:%M:%S")
        self.seconds = self.integral = self.peak = 0.0
        self.previous = None
        self.gains = Counter()
        self.counts = Counter()
        self.series = deque(maxlen=GRAPH_SECONDS)
        self.origin = None

    def intervention(self, key):
        with self.lock:
            self.counts[key] += 1

    def pause(self):
        with self.lock:
            self.previous = None

    def record(self, reading, now):
        if reading.phase != "ready":
            self.pause()
            return
        with self.lock:
            if self.origin is None:
                self.origin = now
            if self.previous is not None:
                last_time, last_score = self.previous
                dt = now - last_time
                if 0 < dt <= config.MAX_FRAME_GAP:
                    self.seconds += dt
                    self.integral += (last_score + reading.score) * 0.5 * dt
            self.previous = (now, reading.score)
            self.peak = max(self.peak, reading.score)
            if reading.new_alert:
                self.counts["alerts"] += 1
            self.gains.update(reading.gains)
            # Lấy đỉnh của mỗi giây, giữ tối đa 15 phút gần nhất.
            second = int(now - self.origin)
            if self.series and self.series[-1][0] == second:
                self.series[-1] = (second, max(self.series[-1][1], reading.score))
            else:
                self.series.append((second, reading.score))
                while self.series[0][0] <= second - GRAPH_SECONDS:
                    self.series.popleft()

    def snapshot(self):
        with self.lock:
            return dict(started=self.started, seconds=self.seconds, peak=self.peak,
                        average=self.integral / self.seconds if self.seconds else 0,
                        gains=dict(self.gains), counts=dict(self.counts), series=list(self.series))


def valid_record(row):
    def number(x, limit):
        return type(x) in (float, int) and 0 <= x <= limit and math.isfinite(x)

    return (isinstance(row, dict) and isinstance(row.get("started"), str)
            and number(row.get("seconds"), 1e10)
            and all(number(row.get(k), 100) for k in ("peak", "average"))
            and isinstance(row.get("counts"), dict) and isinstance(row.get("gains"), dict)
            and all(type(n) is int and n >= 0 for n in row["counts"].values())
            and all(k in LABELS and number(v, 1e12) for k, v in row["gains"].items())
            and isinstance(row.get("series"), list) and len(row["series"]) <= GRAPH_SECONDS
            and all(isinstance(p, (list, tuple)) and len(p) == 2 and number(p[0], 1e10)
                    and number(p[1], 100) for p in row["series"]))


def load_history():
    try:
        rows = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(rows, list):
            return [row for row in rows[:HISTORY_LIMIT] if valid_record(row)]
    except FileNotFoundError:
        pass
    except (ValueError, OSError) as exc:
        logging.warning("Không đọc được lịch sử: %s", exc)
    return []


def save_session(stats):
    row = stats.snapshot()
    if row["seconds"] > 0:
        row["series"] = [(t, round(v, 2)) for t, v in row["series"]]
        write_json(config.HISTORY_FILE, [row, *load_history()[:HISTORY_LIMIT - 1]])


def feedback_counts():
    counts = Counter()
    try:
        with config.FEEDBACK_FILE.open("rb") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("label") in ("tilt", "normal"):
                        counts[row["label"]] += 1
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    except OSError as exc:
        logging.warning("Không đọc được phản hồi: %s", exc)
    return counts
