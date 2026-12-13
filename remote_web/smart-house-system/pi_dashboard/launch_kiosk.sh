#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
URL="${1:-http://127.0.0.1:5000/}"

# Start server only if not already running via systemd
if ! curl -sf http://127.0.0.1:5000/api/state >/dev/null 2>&1; then
  cd "$DIR"
  python3 app.py &
  SERVER_PID=$!
  trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT
fi

# Wait up to 20s for local server
for _ in $(seq 1 40); do
  if curl -sf http://127.0.0.1:5000/api/state >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

export DISPLAY="${DISPLAY:-:0}"

# Disable screen blanking on X11 (ignored cleanly on Wayland)
if command -v xset >/dev/null 2>&1; then
  xset s off || true
  xset -dpms || true
  xset s noblank || true
fi

BROWSER="$(command -v chromium-browser || command -v chromium)"
exec "$BROWSER" \
  --kiosk \
  --touch-events=enabled \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --incognito \
  --check-for-update-interval=31536000 \
  "$URL"
