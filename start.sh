#!/usr/bin/env bash
# ClipForge one-command start (macOS / Linux):
#   creates .venv, installs everything, serves on http://127.0.0.1:8766
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null || { echo "Python 3.10+ is required: https://www.python.org/downloads/"; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "Python 3.10+ is required (found $("$PY" --version))."; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "Creating .venv…"
  "$PY" -m venv .venv
fi
echo "Installing / updating dependencies (first run downloads ~150 MB)…"
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt
if ! command -v ffmpeg >/dev/null; then
  echo "Note: no system ffmpeg found; using the bundled imageio-ffmpeg build."
fi
if ! command -v node >/dev/null && ! command -v deno >/dev/null; then
  echo "Note: install Node.js or Deno for reliable YouTube downloads (yt-dlp needs a JS runtime)."
fi
echo "ClipForge -> http://${HOST:-127.0.0.1}:${PORT:-8766}"
exec .venv/bin/python server.py
