"""Cảnh báo và can thiệp theo thời hạn, tách khỏi luồng camera."""

import logging
import math
import subprocess
import time
from dataclasses import dataclass
from threading import Event, Thread

import config
from backends import system_tools
from backends.enter import activate

NAMES = {"mic": "Mic", "enter": "Enter"}


def _play():
    try:
        system_tools().chime()
    except (OSError, subprocess.SubprocessError) as exc:
        logging.warning("Không phát được âm báo: %s", exc)


def warn(score, sound):
    logging.warning("Tilt %.0f/100 · Hãy nghỉ một chút.", score)
    if sound:
        Thread(target=_play, daemon=True).start()


class Schedule:
    """Mỗi mức chỉ kích hoạt một lần cho đến khi điểm hạ xuống ngưỡng đặt lại."""

    def __init__(self, settings=None):
        self.settings = settings
        self.peak = 0
        self.until = {}

    def update(self, score, now, mic, enter):
        enabled = {"mic": mic, "enter": enter}
        self.until = {k: t for k, t in self.until.items() if enabled[k] and t > now}
        reset = self.settings.reset if self.settings else config.ALERT_RESET
        levels = self.settings.interventions if self.settings else config.INTERVENTIONS
        if score <= reset and not self.until:
            self.peak = 0
        for threshold, mute, block in levels:
            if self.peak < threshold <= score:
                self.peak = threshold
                for key, duration in (("mic", mute), ("enter", block)):
                    if enabled[key] and duration:
                        self.until[key] = max(self.until.get(key, 0), now + duration)


@dataclass
class Trial:
    key: str
    until: float = math.inf  # Bắt đầu đếm sau khi hệ điều hành phản hồi.
    cancelled: bool = False


class Interventions:
    """Luồng OS sở hữu các hàm khôi phục. Hết giờ kể cả khi camera bị treo."""

    def __init__(self, mic=False, enter=False, backend=None, enter_method="auto", settings=None, stats=None):
        self.backend = backend or system_tools()
        self.settings, self.stats = settings, stats
        self.enter_method = enter_method
        self.mic, self.enter = mic, enter
        self.schedule = Schedule(self.settings)
        self.targets = {}
        self.processed = self.targets
        self.active = {}
        self.errors = {}
        self.trial = None
        self.trial_result = ""
        self.wake = Event()
        self.stopping = False
        self.thread = None

    def update(self, reading):
        if reading.phase in ("off", "calibrating", "eyes"):
            self.reset()
            return
        if reading.phase != "ready" or self.trial:
            return
        self.schedule.update(reading.score, time.monotonic(), self.mic, self.enter)
        self._send()

    def enable(self, mic, enter):
        self.mic, self.enter = mic, enter
        if not mic:
            self.schedule.until.pop("mic", None)
            if "mic" not in self.active:
                self.errors.pop("mic", None)
        if not enter:
            self.schedule.until.pop("enter", None)
            if "enter" not in self.active:
                self.errors.pop("enter", None)
        self._send()

    def reset(self):
        self.schedule = Schedule(self.settings)
        self._send()

    def can_try(self):
        # Đợi luồng OS xử lý xong cả lệnh hủy đang chờ trước khi thử.
        return not (self.stopping or self.trial or self.active or self.processed is not self.targets or
                    any(end > time.monotonic() for end in self.targets.values()))

    def start_trial(self, key):
        if key not in NAMES or not self.can_try():
            return False
        self.errors.pop(key, None)
        self.trial_result = ""
        self.trial = Trial(key)
        self._notify()
        return True

    def cancel_trial(self):
        trial = self.trial
        if trial:
            trial.cancelled = True
            self.wake.set()

    def _send(self):
        if self.targets == self.schedule.until:
            return
        self.targets = self.schedule.until.copy()
        self._notify()

    def _notify(self):
        self.wake.set()
        if self.thread is None and (self.targets or self.trial):
            self.thread = Thread(target=self._run, name="TiltActions", daemon=True)
            self.thread.start()

    def status(self):
        now = time.monotonic()
        return " · ".join(f"{NAMES[key]} {max(0, math.ceil(end-now))}s"
                          for key, end in self.active.items())

    def _run(self):
        restore, applied, failed, retry = {}, {}, {}, {}
        while True:
            self.wake.clear()
            now = time.monotonic()
            closing = self.stopping
            trial = self.trial
            requested = targets = self.targets
            if trial:
                targets = {} if trial.cancelled else {trial.key: trial.until}
            if closing:
                targets = {}
            for key in ("enter", "mic"):
                end = targets.get(key, 0)
                if key == "enter" and key in restore and end > now and failed.get(key) != end:
                    check = getattr(restore[key], "check", None)
                    if check:
                        try:
                            check()
                        except Exception as exc:
                            failed[key] = end
                            self._error(key, "Đã ngừng chặn", exc)
                if end <= now or failed.get(key) == end:
                    if end <= now:
                        failed.pop(key, None)
                    if key in restore and (closing or now >= retry.get(key, 0)):
                        try:
                            restore[key]()
                        except Exception as exc:
                            self._error(key, "Không khôi phục được", exc)
                            retry[key] = now + 2
                            continue
                        del restore[key]
                        if key not in failed:
                            self.errors.pop(key, None)
                        retry.pop(key, None)
                        logging.info("Đã khôi phục %s", NAMES[key])
                    if key not in restore:
                        applied.pop(key, None)
                    continue
                if key in applied:
                    applied[key] = end
                elif failed.get(key) != end:
                    try:
                        if key == "mic":
                            release = self.backend.mute_mic()
                        else:
                            mode = self.settings.enter_mode if self.settings else "standard"
                            release = activate(self.backend, self.enter_method, mode)
                        if release:
                            restore[key] = release
                            if self.stats is not None and not trial:
                                self.stats.intervention(key)
                        if trial:
                            if key == "mic" and release is None:
                                self.trial_result = "Mic đã tắt sẵn · Giữ nguyên"
                                continue
                            trial.until = end = time.monotonic() + config.TRIAL_SECONDS
                        applied[key] = end
                        self.errors.pop(key, None)
                        logging.info("%s · %d giây", NAMES[key], math.ceil(end-time.monotonic()))
                    except Exception as exc:
                        failed[key] = end
                        self._error(key, "Không bật được", exc)
            self.active = applied.copy()
            self.processed = requested
            if trial and trial.key not in applied:
                failed.pop(trial.key, None)
                if trial.key not in self.errors and not self.trial_result:
                    if trial.cancelled:
                        self.trial_result = "Đã dừng thử"
                    else:
                        self.trial_result = "Đã khôi phục mic" if trial.key == "mic" else "Đã gỡ bộ chặn Enter"
                self.trial = None
            if closing:
                return
            if "enter" in restore and hasattr(self.backend, "pump"):
                try:
                    self.backend.pump()
                except Exception as exc:
                    failed["enter"] = applied["enter"]
                    self._error("enter", "Lỗi", exc)
            self.wake.wait(0.01 if "enter" in restore and hasattr(self.backend, "pump")
                           else 0.05 if applied else None)

    def _error(self, key, message, exc):
        detail = f"{message} {NAMES[key]}: {exc}"
        self.errors[key] = detail
        logging.warning("%s", detail)

    def close(self):
        self.stopping = True
        self.wake.set()
        if self.thread:
            self.thread.join()
