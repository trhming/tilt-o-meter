"""Điểm vào bộ cài. Phân luồng camera trước khi nạp Qt hay chạy ứng dụng."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()

    import os
    if sys.argv[1:] == ["--self-test"]:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
        from contextlib import ExitStack
        import numpy as np
        import backends
        from behavior import Landmarker
        from model_manager import ensure_model
        backend = backends.current()
        if hasattr(backend, "prepare_gui"):
            backend.prepare_gui()
        from gui import create_app, Window
        from types import SimpleNamespace
        app = create_app()
        noop = SimpleNamespace(discover=lambda _: [], INFO=backend.INFO, HINT=backend.HINT)
        window = Window(noop, SimpleNamespace(camera_index=None, rescan=True, limit=None))
        try:
            window.show()
            window.open_settings()
            window.open_dashboard()
            app.processEvents()
        finally:
            window.close()
        with ExitStack() as stack:
            path = ensure_model()
            print("Model verified. Loading MediaPipe...", flush=True)
            tracker = Landmarker(stack, path)
            tracker.landmarks(np.zeros((240, 320, 3), dtype=np.uint8))
        print("Inference completed. Testing spawn...", flush=True)
        process = multiprocessing.get_context("spawn").Process(target=backends.current)
        process.start()
        process.join(30)
        if process.exitcode != 0:
            if process.is_alive():
                process.kill()
                process.join()
            sys.exit(1)
        sys.exit(0)

    from main import main
    if not set(sys.argv[1:]).intersection({"--gui", "--headless", "--debug", "--once",
                                        "--check-enter", "--test-enter", "--help", "-h"}):
        sys.argv.append("--gui")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
