#!/usr/bin/env bash
export PATH="$HOME/.bun/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:$PATH"
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DEFAULT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)"

ROOT_DIR="$DEFAULT_ROOT"
cd "$ROOT_DIR"

echo "🔄 Restarting Council..."
bash "$ROOT_DIR/scripts/telegram/stop.sh"
sleep 1
bash "$ROOT_DIR/scripts/telegram/start.sh"
