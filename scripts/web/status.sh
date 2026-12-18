#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
cd "$ROOT_DIR"

HOST="${WEB_HOST:-127.0.0.1}"
PORT="${WEB_PORT:-7932}"
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    source .env 2>/dev/null || true
    set +a
fi
HOST="${WEB_HOST:-$HOST}"
PORT="${WEB_PORT:-$PORT}"

TMUX_SESSION="council-web"

if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
    echo "🟢 tmux session '$TMUX_SESSION' is alive."
else
    echo "🔴 tmux session '$TMUX_SESSION' not found."
fi

echo "--- browser probe ---"
if curl -sk -m 3 "http://${HOST}:${PORT}/" 2>/dev/null | grep -q "Pydantic AI"; then
    echo "🟢 Browser UI reachable at http://${HOST}:${PORT}"
else
    echo "🔴 Browser UI unreachable at http://${HOST}:${PORT}"
fi

echo ""
echo "--- pids ---"
pgrep -a -f "uvicorn council.web:app" || echo "no council.web uvicorn process"
