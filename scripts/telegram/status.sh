#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
cd "$ROOT_DIR"

HOST="${SERVER_HOST:-127.0.0.1}"
PORT="${SERVER_PORT:-8000}"
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    source .env 2>/dev/null || true
    set +a
fi
HOST="${SERVER_HOST:-$HOST}"
PORT="${SERVER_PORT:-$PORT}"

TMUX_SESSION="council"

if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
    echo "🟢 tmux session '$TMUX_SESSION' is alive."
else
    echo "🔴 tmux session '$TMUX_SESSION' not found."
fi

echo "--- health ---"
curl -sk -m 3 "http://${HOST}:${PORT}/health" 2>/dev/null || echo "unreachable"
echo ""
echo "--- pids ---"
pgrep -a -f "uvicorn main:app" || echo "no uvicorn process"
