#!/usr/bin/env bash
# Install MiniMax Quota on macOS.
#
#   ./install.sh              install deps + build the .app + start-at-login
#   ./install.sh --no-login   install deps + build the .app only
#
# Keys are read from ~/.config/minimax-quota/config.json (created below if
# missing) or from MINIMAX_API_KEY / MINIMAX_API_KEY_2 in the environment.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="$HOME/.config/minimax-quota"
CONFIG_FILE="$CONFIG_DIR/config.json"
VENV_DIR="$REPO_DIR/.venv"
APP_DIR="$HOME/Applications"

log() { printf '\033[1;36m==>\033[0m %s\n' "$1"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$1"; }

if [[ "$(uname -s)" != "Darwin" ]]; then
    warn "This installer is for macOS. You are on $(uname -s)."
    warn "The library and CLI still work anywhere: python3 -m mmquota"
    exit 1
fi

log "Creating virtualenv at $VENV_DIR"
python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install -e "$REPO_DIR"

log "Installing menu bar dependencies (rumps)"
"$VENV_DIR/bin/pip" install rumps

log "Writing config to $CONFIG_FILE"
mkdir -p "$CONFIG_DIR"
if [[ ! -f "$CONFIG_FILE" ]]; then
    cat > "$CONFIG_FILE" <<'JSON'
{
  "api_keys": [
    { "label": "bucket-a", "api_key": "PASTE_MINIMAX_TOKEN_PLAN_KEY_A" },
    { "label": "bucket-b", "api_key": "PASTE_MINIMAX_TOKEN_PLAN_KEY_B" }
  ],
  "thresholds": [25, 10, 5, 0],
  "interval_seconds": 120
}
JSON
    chmod 600 "$CONFIG_FILE"
    warn "Edit $CONFIG_FILE and paste your two MiniMax Token Plan keys."
else
    warn "Config already exists at $CONFIG_FILE — leaving it alone."
fi

log "Building the app bundle in $APP_DIR"
"$VENV_DIR/bin/python" "$REPO_DIR/tools/build_app.py" \
    --output-dir "$APP_DIR" \
    --python "$VENV_DIR/bin/python"

if [[ "${1:-}" != "--no-login" ]]; then
    log "Registering the launch agent (starts at login)"
    PLIST="$HOME/Library/LaunchAgents/com.klampatech.minimaxquota.plist"
    "$VENV_DIR/bin/python" "$REPO_DIR/tools/build_app.py" \
        --output-dir "$APP_DIR" \
        --python "$VENV_DIR/bin/python" \
        --launch-agent
    launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || \
        launchctl load "$PLIST"
fi

log "Done. Start it with: open $APP_DIR/MiniMaxQuota.app"
log "Or run it directly: $VENV_DIR/bin/python -m mmquota.app"
