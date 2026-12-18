#!/usr/bin/env bash
export PATH="$HOME/.bun/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:$PATH"
set -euo pipefail

# Resolve project root (scripts/telegram/ -> council root)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DEFAULT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
ROOT_DIR="$DEFAULT_ROOT"
FULL_PARENT="$(dirname "$ROOT_DIR")"
WORKING_FOLDER="$(basename "$ROOT_DIR")"
cd "$ROOT_DIR"

HOST="${SERVER_HOST:-127.0.0.1}"
PORT="${SERVER_PORT:-8000}"

TMUX_SESSION="council"
PID_FILE=".council.pid"

# Load config if present
set +e
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    source .env 2>/dev/null
    set +a
fi
if [ -f .env.local ]; then
    set -a
    # shellcheck disable=SC1091
    source .env.local 2>/dev/null
    set +a
fi
set -e

HOST="${SERVER_HOST:-$HOST}"
PORT="${SERVER_PORT:-$PORT}"

# Check if already running via tmux
if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
    echo "⚠️ Council is already running in tmux session '$TMUX_SESSION'."
    echo "Check status with: bash scripts/telegram/status.sh"
    echo "Attach with:       tmux attach -t $TMUX_SESSION"
    exit 0
fi

# Ensure logs directory exists
mkdir -p logs

echo "🚀 Starting Pydantic Telegram Council on ${HOST}:${PORT} at ${ROOT_DIR}..."

# Quiet launch: pane starts directly with server output, no typed-command echo.
tmux new-session -d -s "$TMUX_SESSION" -c "$ROOT_DIR" "bash --noprofile --norc -c 'cd / && cd \"$ROOT_DIR\" && printf \"\\033[2J\\033[H\" && export PATH=\"\$HOME/.bun/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:\$PATH\"; exec uv run uvicorn main:app --host \"$HOST\" --port \"$PORT\" 2>&1 | tee -a logs/uvicorn.log'"

# Wait for server ready with health polling
MAX_RETRIES=15
READY=0
for i in $(seq 1 $MAX_RETRIES); do
    sleep 0.5
    HEALTH_OUTPUT=$(curl -sk -m 1 "http://${HOST}:${PORT}/health" 2>/dev/null || true)
    if echo "$HEALTH_OUTPUT" | grep -q '"status":"healthy"'; then
        READY=1
        break
    fi
done

# Capture PID from tmux session or pgrep
UVICORN_PID=$(pgrep -f "uvicorn main:app" | head -n 1 || true)
if [ -n "$UVICORN_PID" ]; then
    echo "$UVICORN_PID" > "$PID_FILE"
fi

if [ "$READY" -eq 1 ]; then
    # Clear any early shell-init warnings from pane history
    tmux clear-history -t "$TMUX_SESSION" 2>/dev/null || true

    LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "127.0.0.1")

    format_box_line() {
        local label="$1"
        local value="$2"
        local line
        line=$(printf "  %-18s %s" "$label" "$value")
        local len=${#line}
        local pad=$(( 70 - len ))
        printf "║%s%*s║\n" "$line" "$pad" ""
    }

    echo ""
    echo "╔══════════════════════════════════════════════════════════════════════╗"
    title="  🟢 Council FastAPI Active (uvicorn main:app)"
    t_len=${#title}
    t_pad=$(( 70 - t_len ))
    printf "║%s%*s║\n" "$title" "$t_pad" ""
    printf "║%*s║\n" 70 ""
    format_box_line "Parent Dir:" "$FULL_PARENT"
    format_box_line "Working Folder:" "$WORKING_FOLDER"
    format_box_line "Endpoint:" "http://${HOST}:${PORT}"
    if [ -n "$LAN_IP" ] && [ "$HOST" != "$LAN_IP" ]; then
        format_box_line "LAN Endpoint:" "http://${LAN_IP}:${PORT}"
    fi
    format_box_line "Health Probe:" "http://${HOST}:${PORT}/health"
    format_box_line "Process PID:" "${UVICORN_PID:-tmux-managed}"
    format_box_line "Tmux Session:" "$TMUX_SESSION"
    echo "╚══════════════════════════════════════════════════════════════════════╝"
    echo "Attach to live logs: tmux attach -t $TMUX_SESSION"
else
    echo "❌ Error: Council failed to respond on http://${HOST}:${PORT}/health within timeout."
    if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
        echo "--- Recent tmux output ---"
        tmux capture-pane -pt "$TMUX_SESSION" | tail -n 20 || true
        echo "--------------------------"
    fi
    bash scripts/telegram/stop.sh >/dev/null 2>&1 || true
    exit 1
fi
