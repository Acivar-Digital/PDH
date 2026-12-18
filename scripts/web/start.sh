#!/usr/bin/env bash
export PATH="$HOME/.bun/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:$PATH"
set -euo pipefail

# Resolve project root (scripts/web/ -> council root)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DEFAULT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
ROOT_DIR="$DEFAULT_ROOT"
FULL_PARENT="$(dirname "$ROOT_DIR")"
WORKING_FOLDER="$(basename "$ROOT_DIR")"
cd "$ROOT_DIR"

HOST="${WEB_HOST:-127.0.0.1}"
PORT="${WEB_PORT:-7932}"
PERSONA="${COUNCIL_WEB_PERSONA:-synthesizer}"

TMUX_SESSION="council-web"
PID_FILE=".council-web.pid"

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

HOST="${WEB_HOST:-$HOST}"
PORT="${WEB_PORT:-$PORT}"
PERSONA="${COUNCIL_WEB_PERSONA:-$PERSONA}"

# Check if already running via tmux
if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
    echo "⚠️ Council Web UI is already running in tmux session '$TMUX_SESSION'."
    echo "Check status with: bash scripts/web/status.sh"
    echo "Attach with:       tmux attach -t $TMUX_SESSION"
    exit 0
fi

# Ensure logs directory exists
mkdir -p logs

echo "🚀 Starting Pydantic Council Web UI on ${HOST}:${PORT} (persona: ${PERSONA}) at ${ROOT_DIR}..."

# Quiet launch: pane starts directly with server output, no typed-command echo.
tmux new-session -d -s "$TMUX_SESSION" "cd '$ROOT_DIR' && COUNCIL_WEB_PERSONA='$PERSONA' uv run uvicorn council.web:app --host '$HOST' --port '$PORT'"

# Wait for server ready with health polling
MAX_WAIT=20
WAIT_COUNT=0
SERVER_READY=0

while [ $WAIT_COUNT -lt $MAX_WAIT ]; do
    if curl -sk -m 2 "http://${HOST}:${PORT}/health" 2>/dev/null | grep -q "healthy" || \
       curl -sk -m 2 "http://${HOST}:${PORT}/" 2>/dev/null | grep -q "Council Deliberation Chamber"; then
        SERVER_READY=1
        break
    fi
    sleep 1
    WAIT_COUNT=$((WAIT_COUNT + 1))
done

if [ "$SERVER_READY" -eq 1 ]; then
    UVICORN_PID=$(pgrep -f "uvicorn council.web:app" | head -n 1 || true)
    if [ -n "$UVICORN_PID" ]; then
        echo "$UVICORN_PID" > "$PID_FILE"
    fi

    # Best-effort LAN IP discovery for box display
    LAN_IP=$(ip -4 addr show scope global 2>/dev/null | awk '/inet / {print $2}' | cut -d/ -f1 | head -n 1 || true)
    if [ -z "$LAN_IP" ]; then
        LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || true)
    fi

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
    title="  🟢 Council Deliberation Chamber Active (Tripartite Web UI)"
    t_len=${#title}
    t_pad=$(( 70 - t_len ))
    printf "║%s%*s║\n" "$title" "$t_pad" ""
    printf "║%*s║\n" 70 ""
    format_box_line "Parent Dir:" "$FULL_PARENT"
    format_box_line "Working Folder:" "$WORKING_FOLDER"
    format_box_line "Persona:" "$PERSONA"
    format_box_line "Browser URL:" "http://${HOST}:${PORT}"
    if [ -n "$LAN_IP" ] && [ "$HOST" != "$LAN_IP" ]; then
        format_box_line "LAN Browser URL:" "http://${LAN_IP}:${PORT}"
    fi
    format_box_line "Process PID:" "${UVICORN_PID:-tmux-managed}"
    format_box_line "Tmux Session:" "$TMUX_SESSION"
    echo "╚══════════════════════════════════════════════════════════════════════╝"
    echo "Attach to live logs: tmux attach -t $TMUX_SESSION"
else
    echo "❌ Error: Council Web UI failed to respond on http://${HOST}:${PORT}/ within timeout."
    if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
        echo "--- Recent tmux output ---"
        tmux capture-pane -pt "$TMUX_SESSION" | tail -n 20 || true
        echo "--------------------------"
    fi
    bash scripts/web/stop.sh >/dev/null 2>&1 || true
    exit 1
fi
