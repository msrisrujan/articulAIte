#!/usr/bin/env bash
# Start ArticulAIte with one command: `make start`.
#
# Installs what is missing, brings the database up to date, builds the UI when it is out
# of date, then starts the app on one local address and opens it in your browser.
# Nothing here signs in to Claude, calls a model or sends anything off this computer.
# Stop the app with Ctrl+C in this window.
set -euo pipefail

cd "$(dirname "$0")/.."

need() {
  command -v "$1" >/dev/null 2>&1 || { echo "$2"; exit 1; }
}
need uv "uv is not installed. See 'Before you start' in README.md."
need npm "Node.js is not installed. See 'Before you start' in README.md."
command -v ffmpeg >/dev/null 2>&1 ||
  echo "Note: ffmpeg is not installed, so spoken answers cannot be processed. Typed answers still work."

echo "Checking the Python packages..."
uv --directory backend sync --frozen --quiet

lock=frontend/package-lock.json
installed=frontend/node_modules/.package-lock.json
if [ ! -f "$installed" ] || [ "$lock" -nt "$installed" ]; then
  echo "Installing the UI packages..."
  (cd frontend && npm ci)
fi

PORT="$(uv --directory backend run python -c 'from app.settings import get_settings; print(get_settings().port)')"
URL="http://127.0.0.1:${PORT}/"

if curl -sf -o /dev/null "${URL}api/v1/health" 2>/dev/null; then
  if curl -sf -o /dev/null "$URL" 2>/dev/null; then
    echo "The app is already running at ${URL}"
    exit 0
  fi
  echo "The app's backend is already running on port ${PORT} without the UI (from \`make dev\`?)."
  echo "Stop it with Ctrl+C in its Terminal window, then run \`make start\` again."
  exit 1
fi

echo "Bringing the database up to date..."
uv --directory backend run alembic upgrade head

ui_is_stale() {
  [ -f frontend/dist/index.html ] || return 0
  newer="$(find frontend/src frontend/index.html frontend/package.json frontend/vite.config.ts \
    -newer frontend/dist/index.html -print 2>/dev/null | head -n 1)"
  [ -n "$newer" ]
}
if ui_is_stale; then
  echo "Building the UI..."
  (cd frontend && npm run build)
fi

open_when_ready() {
  for _ in $(seq 1 120); do
    if curl -sf -o /dev/null "${URL}api/v1/health" 2>/dev/null; then
      if [ "$(uname)" = "Darwin" ]; then
        open "$URL"
      elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$URL" >/dev/null 2>&1 || true
      fi
      return 0
    fi
    sleep 0.5
  done
}
if [ -z "${ARTICULAITE_NO_BROWSER:-}" ]; then
  open_when_ready &
fi

ARTICULAITE_SERVE_UI=1 exec uv --directory backend run python -m app
