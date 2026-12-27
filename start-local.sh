#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_PY="/tmp/sketchmind_venv/bin/python"

if [ ! -x "$BACKEND_PY" ]; then
  echo "Creating Python venv at /tmp/sketchmind_venv..."
  python3 -m venv /tmp/sketchmind_venv
  /tmp/sketchmind_venv/bin/pip install -q -r "$ROOT_DIR/backend/requirements.txt"
fi

echo "Starting SketchMind Studio backend on http://127.0.0.1:8000 ..."
cd "$ROOT_DIR/backend"
"$BACKEND_PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload &
BACK_PID=$!

echo "Starting SketchMind Studio frontend on http://localhost:5173 ..."
cd "$ROOT_DIR/frontend"
npm run dev -- --port 5173 &
FRONT_PID=$!

cleanup() {
  echo "Stopping SketchMind Studio..."
  kill "$BACK_PID" "$FRONT_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

wait
