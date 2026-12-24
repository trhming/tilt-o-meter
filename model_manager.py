"""Tải và xác minh Face Landmarker mặc định. Không ghi đè --face-model."""

import hashlib
import logging
from concurrent.futures import CancelledError
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import config

log = logging.getLogger("model")
CHUNK = 64 * 1024


class ModelError(RuntimeError):
    pass


def model_ready():
    path = config.FACE_MODEL
    try:
        return (path.stat().st_size == config.FACE_MODEL_BYTES
                and hashlib.sha256(path.read_bytes()).hexdigest() == config.FACE_MODEL_SHA256)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ModelError(f"Không đọc được {path}: {exc}") from exc


def ensure_model(progress=None, cancelled=None):
    """Trả đường dẫn đã kiểm tra. Chỉ công bố tệp sau khi tải đủ và khớp SHA-256."""
    if model_ready():
        return config.FACE_MODEL

    def check_cancel():
        if cancelled and cancelled():
            raise CancelledError

    path = config.FACE_MODEL
    total = config.FACE_MODEL_BYTES
    digest = hashlib.sha256()
    received = 0
    tmp = None
    check_cancel()
    log.info("Đang tải Face Landmarker từ Google (%.1f MB)…", total / 1e6)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".part",
                                delete=False) as output:
            tmp = Path(output.name)
            with urlopen(config.FACE_MODEL_URL, timeout=12) as response:
                while True:
                    check_cancel()
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > total:
                        raise ModelError("Tệp tải về lớn hơn phiên bản đã chọn.")
                    digest.update(chunk)
                    output.write(chunk)
                    if progress:
                        progress(received, total)
        check_cancel()
        if received != total:
            raise ModelError(f"Tải chưa đủ dữ liệu ({received}/{total} byte).")
        if digest.hexdigest() != config.FACE_MODEL_SHA256:
            raise ModelError("SHA-256 không khớp. Đã bỏ bản tải về.")
        tmp.replace(path)
        tmp = None
        log.info("Đã xác minh và lưu %s", path)
        return path
    except (OSError, HTTPException) as exc:
        raise ModelError(f"Không tải hoặc lưu được model: {exc}") from exc
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
