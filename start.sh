#!/usr/bin/env bash
# ClipForge one-command start: venv + deps + server on 127.0.0.1:8766
set -e
cd "$(dirname "$0")"
command -v ffmpeg >/dev/null || { echo "ffmpeg is required: install it first (e.g. sudo apt install ffmpeg)"; exit 1; }
if [ ! -d .venv ]; then python3 -m venv .venv; fi
.venv/bin/pip install -q -r requirements.txt
echo "ClipForge -> http://127.0.0.1:${PORT:-8766}"
exec .venv/bin/python server.py
