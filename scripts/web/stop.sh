#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
cd "$ROOT_DIR"

TMUX_SESSION="council-web"
PID_FILE=".council-web.pid"

if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
    echo "🛑 Stopping tmux session '$TMUX_SESSION'..."
    tmux kill-session -t "$TMUX_SESSION" 2>/dev/null || true
else
    echo "ℹ️ No tmux session '$TMUX_SESSION' found."
fi

if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null || true)
    if [ -n "${OLD_PID:-}" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "🛑 Stopping stale PID $OLD_PID..."
        kill "$OLD_PID" 2>/dev/null || true
    fi
    rm -f "$PID_FILE"
fi

# Fallback: kill stray uvicorn workers for council.web:app only
pgrep -f "uvicorn council.web:app" >/dev/null 2>&1 && pkill -f "uvicorn council.web:app" || true

echo "✅ Council Web UI stopped."
