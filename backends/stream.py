"""Mỗi driver chạy trong tiến trình riêng để có thể ngắt open/read bị treo."""

import multiprocessing as mp
import queue
import time
from concurrent.futures import CancelledError
from functools import partial

import cv2

import config
from backends import open_camera
from probe_cameras import Monochrome


def fit_frame(frame, limit=config.MAX_SIZE):
    """Giữ tỷ lệ khung hình và không phóng to nguồn độ phân giải thấp."""
    h, w = frame.shape[:2]
    scale = min(limit[0] / w, limit[1] / h)
    if scale >= 1:
        return frame
    return cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def _capture(device, output, stop, opener, limit, economy):
    cv2.setNumThreads(1)
    cap = None
    try:
        cap, fmt = opener(device)
        failures = 0
        deadline = time.monotonic()
        while not stop.is_set():
            if not cap.grab():
                failures += 1
                if failures >= 5:
                    raise OSError("mất tín hiệu")
                stop.wait(0.05)
                continue
            now = time.monotonic()
            if now < deadline or output.full():
                continue
            ok, frame = cap.retrieve()
            if not ok or frame is None or not frame.size:
                raise OSError("không đọc được khung hình")
            failures = 0
            h, w = frame.shape[:2]
            mode = economy.value
            target = config.ECO_SIZE if mode == 2 else limit
            output.put((now, fit_frame(frame, target), fmt, (w, h)))
            # Giữ nhịp trung bình khi tốc độ camera không chia hết cho FPS đích.
            deadline = max(deadline + 1 / (config.ECO_FPS if mode else config.FPS), now)
    except (OSError, RuntimeError, ValueError, cv2.error) as exc:
        try:
            output.put(exc if isinstance(exc, Monochrome) else str(exc), timeout=0.2)
        except queue.Full:
            pass
    finally:
        if cap is not None:
            cap.release()


class Stream:
    def __init__(self, device, opener=open_camera, cancel=None, rgb_size=None):
        self.cancel = cancel
        if cancel is not None and cancel.is_set():
            raise CancelledError
        ctx = mp.get_context("spawn")
        self.output = ctx.Queue(maxsize=1)
        self.stop = ctx.Event()
        self.economy = ctx.Value("B", 0, lock=False)
        if rgb_size:
            opener = partial(opener, rgb_size=rgb_size)
        self.worker = ctx.Process(target=_capture, args=(
            device, self.output, self.stop, opener, rgb_size or config.MAX_SIZE, self.economy))
        self.worker.start()

    def set_economy(self, hidden, enabled=True):
        self.economy.value = (2 if hidden else 1) if enabled else 0

    def read(self, timeout=config.FRAME_TIMEOUT):
        deadline = time.monotonic() + timeout
        while True:
            if self.cancel is not None and self.cancel.is_set():
                raise CancelledError
            try:
                item = self.output.get(timeout=min(timeout, 0.1))
                break
            except queue.Empty:
                timeout = deadline - time.monotonic()
                if timeout <= 0 or not self.worker.is_alive():
                    raise OSError("camera ngừng phản hồi") from None
        if isinstance(item, Monochrome):
            raise item
        if isinstance(item, str):
            raise OSError(item)
        return item

    def close(self):
        self.stop.set()
        # Xả frame cuối để luồng ghi của multiprocessing.Queue có thể kết thúc.
        try:
            self.output.get_nowait()
        except queue.Empty:
            pass
        self.worker.join(0.4)
        if self.worker.is_alive():
            self.worker.kill()
            self.worker.join()
        self.worker.close()
        self.output.close()
