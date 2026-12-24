"""Behavioral Tilt-O-Meter. Ctrl+C để dừng."""

import argparse
import logging
import time
from concurrent.futures import CancelledError
from contextlib import ExitStack
from pathlib import Path

import cv2

import backends
import config
from backends.enter import options, test_enter
from actions import Interventions
from camera import CameraManager
from model_manager import ensure_model
from settings import Settings
from behavior import Landmarker, Monitor, draw_hud

log = logging.getLogger("camera")


def run(manager, debug=False, once=False, sound=True, mic=False, enter=False, enter_method="auto", settings=None):
    settings = settings or Settings()
    controls = Interventions(mic, enter, enter_method=enter_method, settings=settings)
    failed = None
    try:
        while True:
            if manager.stream is None:
                connected = manager.connect(failed)
                failed = None
                if not connected:
                    log.warning("Không có camera phù hợp. %s", manager.backend.HINT)
                    if once:
                        return 1
                    log.info("Thử lại sau %s giây. Ctrl+C để dừng.", config.RETRY_SECONDS)
                    time.sleep(config.RETRY_SECONDS)
                    continue
                if once:
                    return 0
                if settings.performance:
                    manager.stream.set_economy(hidden=not debug)
                monitor = Monitor(manager.face_check, sound, settings)
                if manager.face_check:
                    log.info("Nhìn thẳng và ngồi bình thường trong %.0f giây.", config.CALIBRATION_SECONDS)
                start, count, fps = time.monotonic(), 0, manager.choice.fps
            try:
                rgb = manager.read()
            except (OSError, ValueError, cv2.error) as exc:
                controls.reset()
                failed = manager.choice.device
                log.warning("Mất %s (%s). Đang tìm camera khác.", failed, exc)
                manager.close()
                if debug:
                    cv2.destroyAllWindows()
                continue
            result = monitor.process(rgb)
            controls.update(result)
            if debug:
                count += 1
                now = time.monotonic()
                if now - start >= 1:
                    fps, count, start = count / (now - start), 0, now
                preview = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                c = manager.choice
                label = f"RGB | {c.device.backend} #{c.device.index} | {fps:.1f} FPS"
                cv2.putText(preview, label, (12, 28), cv2.FONT_HERSHEY_SIMPLEX,
                            0.65, (50, 230, 80), 2, cv2.LINE_AA)
                draw_hud(preview, result, settings.alert)
                if controls.status():
                    cv2.putText(preview, controls.status() + "  [U] unlock", (12, 115),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (80, 180, 255), 2)
                cv2.imshow("Tilt-O-Meter | Q / Esc", preview)
                key = cv2.waitKey(1) & 255
                if key == ord("u"):
                    controls.enable(False, False)
                if key == ord("r"):
                    controls.reset()
                    monitor.reset()
                if key in (27, ord("q")):
                    return 0
    finally:
        controls.close()
        manager.close()
        if debug:
            cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # Chấp nhận lệnh cũ --camera auto/rgb. Mọi luồng đều phải là RGB.
    parser.add_argument("--camera", choices=("auto", "rgb"), help=argparse.SUPPRESS)
    parser.add_argument("--rgb-resolution", choices=config.RGB_SIZES,
                        help="Độ phân giải mong muốn của webcam RGB, mặc định 720p.")
    parser.add_argument("--camera-index", type=int, help="Chỉ dùng index này, Linux tương ứng /dev/videoN.")
    parser.add_argument("--limit", type=int, help="Windows/macOS: chỉ xét index 0..N-1.")
    parser.add_argument("--rescan", action="store_true", help="Bỏ qua cache và đánh giá lại.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check-enter", action="store_true", help="Xem hỗ trợ Enter, không chặn phím.")
    group.add_argument("--test-enter", action="store_true", help="Thử chặn Enter 3 giây, không bật camera.")
    parser.add_argument("--enter-method", metavar="METHOD",
                        help="auto, hook (Windows), hoặc đường dẫn event-kbd (Wayland).")
    group.add_argument("--gui", action="store_true", help="Mở bảng điều khiển camera.")
    group.add_argument("--debug", action="store_true", help="Xem hình trực tiếp và FPS, Q/Esc để đóng.")
    group.add_argument("--headless", action="store_true", help="Chạy không cửa sổ, dừng bằng Ctrl+C.")
    group.add_argument("--once", action="store_true", help="Chọn camera một lần rồi thoát.")
    parser.add_argument("--camera-only", action="store_true", help="Chỉ xem camera, không đo Tilt.")
    parser.add_argument("--mute-mic", action=argparse.BooleanOptionalAction,
                        help="Tắt mic khi vượt ngưỡng đã lưu (mặc định 70).")
    parser.add_argument("--block-enter", action=argparse.BooleanOptionalAction,
                        help="Chặn Enter khi vượt ngưỡng đã lưu (mặc định 80). Lưu ý anti-cheat.")
    parser.add_argument("--silent", action="store_true", help="Tắt âm cảnh báo.")
    parser.add_argument("--face-model", type=Path, help="Model Face Landmarker .task để kiểm tra khuôn mặt.")
    args = parser.parse_args()
    if args.camera_index is not None and args.camera_index < 0:
        parser.error("--camera-index phải >= 0.")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit phải > 0.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    prefs = args.settings = Settings.load()
    remember = args.gui and prefs.remember_actions and not args.camera_only
    args.rgb_resolution = args.rgb_resolution or prefs.resolution
    args.enter_method = args.enter_method or (prefs.enter_method if remember else "auto")
    if args.mute_mic is None:
        args.mute_mic = prefs.mute_mic if remember else config.MUTE_MIC
    if args.block_enter is None:
        args.block_enter = prefs.block_enter if remember else config.BLOCK_ENTER
    if args.camera_only:
        args.mute_mic = args.block_enter = False
    cv2.setNumThreads(1)
    if args.check_enter or args.test_enter or args.block_enter or args.enter_method != "auto":
        tools = backends.system_tools()
        methods = options(tools, args.enter_method, prefs.enter_mode)
        selected = next(m for m in methods if m.key == args.enter_method)
        if args.check_enter:
            for method in methods:
                print(f"{method.key}  |  {prefs.enter_mode.title()} · {method.description}  {method.note}")
            return int(bool(selected.issue))
        if args.test_enter:
            return test_enter(tools, selected, prefs.enter_mode)
        if selected.issue:
            log.warning("Enter: %s", selected.issue)
            args.block_enter = False
        elif args.block_enter:
            log.info("Enter · %s · %s", selected.name, selected.note)
    backend = backends.current()
    log.info("%s | OpenCV %s | camera=RGB", backend.INFO, cv2.__version__)
    if (args.debug or args.gui) and not backend.HAS_DISPLAY:
        parser.error("Không có màn hình, hãy dùng --headless.")
    if args.gui:
        if hasattr(backend, "prepare_gui"):
            backend.prepare_gui()
        try:
            from gui import STYLE, create_app, run_gui
            from model_dialog import prepare_model
        except ImportError as exc:
            parser.error(f"Không mở được GUI ({exc}). Dùng run.py hoặc cài requirements-gui.txt.")
        app = create_app()

    with ExitStack() as stack:
        check = None
        if not args.camera_only and (not args.once or args.face_model):
            try:
                path = args.face_model or (prepare_model(STYLE) if args.gui else ensure_model())
                if path is None:
                    args.camera_only = True
                    args.mute_mic = args.block_enter = False
                else:
                    check = Landmarker(stack, path)
            except CancelledError:
                return 0
            except (ImportError, OSError, RuntimeError, ValueError, AttributeError) as exc:
                parser.error(f"Không tải được Face Landmarker: {exc}. Thử chạy lại hoặc dùng --camera-only.")
        args.sound = prefs.sound and not args.silent
        if args.gui:
            return run_gui(app, backend, args, check)
        preview_size = config.RGB_SIZES[args.rgb_resolution] if args.debug or args.once else None
        manager = CameraManager(backend, args.camera_index, args.rescan,
                                args.limit, check, rgb_size=preview_size)
        return run(manager, args.debug, args.once, args.sound, args.mute_mic, args.block_enter, args.enter_method, prefs)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        log.info("Đã dừng.")
