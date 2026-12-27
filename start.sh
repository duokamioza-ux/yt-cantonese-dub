#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
PORT="${PORT:-3000}"

if [ ! -d ".venv" ]; then
  echo "[YuetVoice] Creating Python virtual environment..."
  python3 -m venv .venv
fi

echo "[YuetVoice] Installing / updating dependencies (including yt-dlp)..."
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install --upgrade -r requirements.txt

echo ""
echo "=========================================================="
echo "  粵聲 YuetVoice Studio is starting on http://localhost:${PORT}"
echo "  Press Ctrl+C to stop."
echo "=========================================================="
echo ""

# Open browser after server binds (macOS / Linux)
(
  sleep 2
  if command -v open >/dev/null 2>&1; then
    open "http://localhost:${PORT}"
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "http://localhost:${PORT}" >/dev/null 2>&1 || true
  fi
) &

PORT="$PORT" exec .venv/bin/python server.py
