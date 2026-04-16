#!/usr/bin/env bash
# run_watch.sh — full collect + alert cycle
# Usage: ./run_watch.sh [--config my-topic.yaml]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${1:---config config.yaml}"

stamp="$(date -u +'%Y-%m-%d %H:%M:%S UTC')"
echo "[$stamp] topic-watch start  ($CONFIG)"

cd "$SCRIPT_DIR"

# ── Ensure SearXNG is running ────────────────────────────────────────
if ! curl -sf http://127.0.0.1:8889/ -o /dev/null; then
    echo "[run_watch] SearXNG not responding — starting..."
    docker compose up -d searxng
    for i in $(seq 1 30); do
        if curl -sf http://127.0.0.1:8889/ -o /dev/null; then
            echo "[run_watch] SearXNG up (${i}s)."
            break
        fi
        sleep 1
    done
fi

.venv/bin/python watch.py $CONFIG --mode collect
.venv/bin/python watch.py $CONFIG --mode alerts --send-telegram

echo "[$(date -u +'%Y-%m-%d %H:%M:%S UTC')] topic-watch done"
