#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [[ -x .venv/bin/python ]]; then
    exec .venv/bin/python -B macos/build.py --run
fi
exec python3.12 -B macos/build.py --run
