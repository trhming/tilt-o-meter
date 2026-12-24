"""MediaPipe Tasks nạp thư viện C động từ đường dẫn bên trong package."""

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

binaries = collect_dynamic_libs("mediapipe")
datas = collect_data_files("mediapipe", includes=["**/*.binarypb", "**/*.tflite", "**/*.task"])
