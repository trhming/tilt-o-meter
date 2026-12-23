#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if command -v python3 >/dev/null 2>&1; then
    exec python3 "$root/run.py" "$@"
elif command -v python >/dev/null 2>&1; then
    exec python "$root/run.py" "$@"
fi
echo "Cần cài Python 3.9+ trước khi chạy Tilt-O-Meter." >&2
exit 1
