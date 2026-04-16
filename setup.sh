#!/usr/bin/env bash
# setup.sh -- install topic-watch on any Linux VPS
#
# What this does:
#   1. Creates a Python virtualenv and installs dependencies
#   2. Sets up a systemd timer (runs every 30 min) -- no Docker required
#   3. Optionally starts SearXNG via Docker Compose (if Docker is already present)
#      If Docker is absent, SearXNG is skipped; the tool still works via
#      Google News RSS, direct RSS feeds, and Twitter/X.
#
# Usage:
#   bash setup.sh [--config FILE] [--user]
#   --config FILE   config file referenced in the systemd unit (default: config.yaml)
#   --user          install systemd units as a user service (no sudo/root needed)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

CONFIG="config.yaml"
SYSTEMD_USER=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --config) CONFIG="$2"; shift ;;
        --user)   SYSTEMD_USER=true ;;
    esac
    shift
done

# -- 1. Python virtualenv -----------------------------------------------------
echo "[1/4] Setting up Python virtualenv..."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q
echo "      Python deps installed."

# -- 2. Systemd timer (runs every 30 min) -------------------------------------
echo "[2/4] Installing systemd timer..."

_install_units() {
    local unit_dir="$1"
    mkdir -p "$unit_dir"
    sed \
        -e "s|__INSTALL_DIR__|$SCRIPT_DIR|g" \
        -e "s|__CONFIG__|$CONFIG|g" \
        "$SCRIPT_DIR/topic-watch.service" > "$unit_dir/topic-watch.service"
    cp "$SCRIPT_DIR/topic-watch.timer" "$unit_dir/topic-watch.timer"
}

if [[ "$SYSTEMD_USER" == true ]]; then
    _install_units "$HOME/.config/systemd/user"
    systemctl --user daemon-reload
    systemctl --user enable --now topic-watch.timer
    echo "      User timer enabled. Check: systemctl --user status topic-watch.timer"
elif command -v systemctl &>/dev/null && [[ $EUID -eq 0 ]]; then
    _install_units "/etc/systemd/system"
    systemctl daemon-reload
    systemctl enable --now topic-watch.timer
    echo "      System timer enabled. Check: systemctl status topic-watch.timer"
else
    echo "      SKIP: not root or systemd unavailable."
    echo "      To install later as root:  sudo bash setup.sh"
    echo "      Or use cron:"
    echo "        */30 * * * * cd $SCRIPT_DIR && .venv/bin/python watch.py --config $CONFIG --mode collect"
    echo "        */30 * * * * cd $SCRIPT_DIR && .venv/bin/python watch.py --config $CONFIG --mode alerts --send-telegram"
fi

# -- 3. SearXNG via Docker (optional) -----------------------------------------
echo "[3/4] Checking SearXNG..."
if command -v docker &>/dev/null; then
    SETTINGS="$SCRIPT_DIR/searxng/settings.yml"
    if grep -q 'secret_key: ""' "$SETTINGS" 2>/dev/null; then
        SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
        sed -i "s|secret_key: \"\"|secret_key: \"$SECRET\"|" "$SETTINGS"
    fi
    docker compose up -d searxng
    for i in $(seq 1 30); do
        if curl -sf http://127.0.0.1:8889/ -o /dev/null 2>&1; then
            echo "      SearXNG up at http://127.0.0.1:8889 (${i}s)"
            break
        fi
        sleep 1
    done
else
    echo "      Docker not found -- SearXNG skipped."
    echo "      The tool will use Google News RSS + direct RSS + Twitter/X."
    echo ""
    echo "      To add SearXNG later, choose one option:"
    echo "        A) Install Docker then run:  docker compose up -d searxng"
    echo "        B) Use a public instance:    SEARX_BASE=https://searx.be  (in .env)"
    echo "        C) Leave SEARX_BASE unset to skip web/social queries."
fi

# -- 4. Env file --------------------------------------------------------------
echo "[4/4] Checking .env..."
if [[ ! -f "$SCRIPT_DIR/.env" ]]; then
    cp "$SCRIPT_DIR/.env.example" "$SCRIPT_DIR/.env"
    echo "      .env created -- fill in your tokens."
else
    echo "      .env already exists."
fi

echo ""
echo "Setup complete."
echo "  Edit tokens : $SCRIPT_DIR/.env"
echo "  Edit config : $SCRIPT_DIR/$CONFIG"
echo "  Manual run  : cd $SCRIPT_DIR && .venv/bin/python watch.py --config $CONFIG --mode collect"
echo "  View logs   : journalctl -u topic-watch.service -f"
