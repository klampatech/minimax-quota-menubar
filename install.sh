#!/usr/bin/env bash
# Install MiniMax Quota on macOS.
#
#   ./install.sh                   install deps + build the .app + start at login
#   ./install.sh --no-login        install deps + build the .app only
#   ./install.sh --source proxy    read quota from the local minimax-key-proxy
#
# Quota source, chosen in ~/.config/minimax-quota/config.json:
#   api    — poll MiniMax directly (needs your Token Plan keys)
#   proxy  — read the minimax-key-proxy's /v1/keys (no keys on this machine)

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="$HOME/.config/minimax-quota"
CONFIG_FILE="$CONFIG_DIR/config.json"
VENV_DIR="$REPO_DIR/.venv"
APP_DIR="$HOME/Applications"
SOURCE="api"
PROXY_URL="${MINIMAX_PROXY_URL:-http://127.0.0.1:8789}"
LOGIN=1

log() { printf '\033[1;36m==>\033[0m %s\n' "$1"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$1"; }
die()  { printf '\033[1;31mxx\033[0m %s\n' "$1" >&2; exit 1; }

usage() {
    cat <<'USAGE'
Install MiniMax Quota on macOS.

  ./install.sh                  install deps, build the app, start at login
  ./install.sh --no-login       install deps and build the app only
  ./install.sh --source proxy   read quota from a minimax-key-proxy
  ./install.sh --source api     poll MiniMax directly (needs your keys)

The proxy source needs no MiniMax API keys on this machine. Point it at the
proxy with MINIMAX_PROXY_URL, e.g.

  MINIMAX_PROXY_URL=http://100.95.111.112:8789 ./install.sh --source proxy
USAGE
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --source)   SOURCE="${2:-api}"; shift 2 ;;
        --source=*) SOURCE="${1#*=}"; shift ;;
        --no-login) LOGIN=0; shift ;;
        -h|--help)  usage; exit 0 ;;
        *)          usage; die "unknown option: $1" ;;
    esac
done

if [[ "$(uname -s)" != "Darwin" ]]; then
    warn "This installer is for macOS. You are on $(uname -s)."
    warn "The library and CLI still work anywhere: python3 -m mmquota"
    exit 1
fi

# ── 1. find a usable Python ───────────────────────────────────────────────
#
# Some Python installs on macOS are broken in ways that break pip itself:
# a mismatched libexpat makes `import plistlib` fail, which empties
# platform.mac_ver(), which crashes pip's vendored truststore. `python -m venv`
# then fails at the ensurepip step.
#
# So we test candidates for "can this interpreter actually bootstrap pip?"
# and prefer uv, which ships its own interpreter and never calls ensurepip.

PYTHON=""

log "Looking for a usable Python"

# Does this interpreter work for pip purposes?
python_works() {
    local py="$1"
    # plistlib must import (broken expat shows up here)
    "$py" -c "import plistlib" >/dev/null 2>&1 || return 1
    # platform.mac_ver() must not be empty (pip's truststore parses it)
    "$py" -c "import platform, sys; sys.exit(0 if platform.mac_ver()[0] else 1)" >/dev/null 2>&1 || return 1
    return 0
}

export PATH="$HOME/.local/bin:$PATH"
if command -v uv >/dev/null 2>&1; then
    log "Found uv at $(command -v uv) — using it (it does not depend on system pip)"
    PYTHON="uv"
else
    for candidate in python3.13 python3.12 python3.11 python3 python3.14; do
        path="$(command -v "$candidate" 2>/dev/null || true)"
        [[ -n "$path" ]] || continue
        python_works "$path" || continue
        PYTHON="$path"
        break
    done
fi

if [[ -z "$PYTHON" ]]; then
    die "No usable Python found.
    Every python3 on this machine is broken for pip (a libexpat mismatch makes
    'import plistlib' fail, which empties platform.mac_ver(), which crashes
    pip's truststore).

    Fix:  brew reinstall python@3.13
    Or:   brew install uv          (then re-run this script)
    Or:   install uv from https://docs.astral.sh/uv/getting-started/installer/"
fi

# ── 2. create the venv ────────────────────────────────────────────────────

if [[ "$PYTHON" == "uv" ]]; then
    log "Creating the virtualenv with uv"
    rm -rf "$VENV_DIR"
    # 3.12 has pyobjc wheels available; 3.13+ may need to build them.
    uv venv --python 3.12 "$VENV_DIR" 2>&1 | sed 's/^/    /'
    PIP_INSTALL=(uv pip install --python "$VENV_DIR/bin/python")
    VENV_PYTHON="$VENV_DIR/bin/python3.12"
    [[ -x "$VENV_PYTHON" ]] || VENV_PYTHON="$VENV_DIR/bin/python"
else
    log "Creating the virtualenv with $PYTHON"
    rm -rf "$VENV_DIR"
    "$PYTHON" -m venv "$VENV_DIR" 2>&1 | sed 's/^/    /' \
        || die "Could not create the virtualenv (ensurepip failed). See the note above about uv."
    "$VENV_DIR/bin/pip" install --upgrade pip >/dev/null 2>&1 || true
    PIP_INSTALL=("$VENV_DIR/bin/pip" install)
    VENV_PYTHON="$VENV_DIR/bin/python"
fi

# ── 3. install the app and its dependencies ───────────────────────────────

log "Installing MiniMax Quota and its dependencies"
"${PIP_INSTALL[@]}" -e "$REPO_DIR" 2>&1 | tail -5 | sed 's/^/    /'

if ! "$VENV_PYTHON" -c "import rumps, mmquota" 2>/dev/null; then
    warn "rumps did not import cleanly — installing it explicitly"
    "${PIP_INSTALL[@]}" rumps 2>&1 | tail -5 | sed 's/^/    /'
fi

# The modern Notification Center framework is what gives the banner this
# app's name. Without it every alert falls back to osascript, which macOS
# attributes to Script Editor.
if ! "$VENV_PYTHON" -c "import UserNotifications" 2>/dev/null; then
    warn "The UserNotifications framework is missing — installing it"
    "${PIP_INSTALL[@]}" pyobjc-framework-UserNotifications 2>&1 | tail -5 | sed 's/^/    /'
fi

"$VENV_PYTHON" -c "
import mmquota, rumps
print('    imports OK: mmquota', mmquota.__version__, '+ rumps')
try:
    import UserNotifications
    print('    imports OK: UserNotifications (banners are attributed to this app)')
except ImportError:
    print('    WARNING: no UserNotifications — banners will say Script Editor')
"

# ── 4. config ─────────────────────────────────────────────────────────────

log "Writing the config to $CONFIG_FILE"
mkdir -p "$CONFIG_DIR"

if [[ -f "$CONFIG_FILE" ]]; then
    warn "Config already exists — leaving it alone."
    warn "Edit it here if you want to change the source or keys:"
    warn "  $CONFIG_FILE"
else
    if [[ "$SOURCE" == "proxy" ]]; then
        cat > "$CONFIG_FILE" <<JSON
{
  "source": "proxy",
  "proxy_url": "$PROXY_URL",
  "key_labels": ["bucket-a", "bucket-b"],
  "thresholds": [25, 10, 5, 0],
  "interval_seconds": 120
}
JSON
    else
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
    fi
    chmod 600 "$CONFIG_FILE"
    if [[ "$SOURCE" == "proxy" ]]; then
        warn "Edit $CONFIG_FILE if the proxy lives somewhere else."
    else
        warn "Edit $CONFIG_FILE and paste your two MiniMax Token Plan keys."
        warn "   (or re-run with: ./install.sh --source proxy)"
    fi
fi

# ── 5. build the app bundle ───────────────────────────────────────────────

# Stop any running instance *before* rebuilding. The build replaces the
# bundle on disk, so an app that is still running would be left executing
# files that no longer exist. And two instances is worse than one broken
# one: each one puts its own status item in the menu bar, they fight over
# the same "MM" title, and the dropdown the user sees is whichever
# instance rendered last. `launchctl bootout` in step 6 only stops the
# instance the launch agent started -- an app that was opened by hand
# survives that, which is how a stray instance outlives a reinstall.
log "Stopping any running instance"
pkill -f "$APP_DIR/MiniMaxQuota[.]app/Contents/MacOS" 2>/dev/null || true

log "Building the app bundle in $APP_DIR"
"$VENV_PYTHON" "$REPO_DIR/tools/build_app.py" \
    --output-dir "$APP_DIR" \
    --python "$VENV_PYTHON" 2>&1 | sed 's/^/    /'

# ── 6. start at login ─────────────────────────────────────────────────────

if [[ "$LOGIN" -eq 1 ]]; then
    log "Registering the launch agent (starts at login)"
    "$VENV_PYTHON" "$REPO_DIR/tools/build_app.py" \
        --output-dir "$APP_DIR" \
        --python "$VENV_PYTHON" \
        --launch-agent 2>&1 | sed 's/^/    /'
    PLIST="$HOME/Library/LaunchAgents/com.klampatech.minimaxquota.plist"
    launchctl bootout "gui/$(id -u)/com.klampatech.minimaxquota" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>&1 | sed 's/^/    /' \
        || launchctl load "$PLIST" 2>&1 | sed 's/^/    /' \
        || warn "Could not load the launch agent — start it by hand instead."
fi

log "Done."
log "Check it works:   $VENV_PYTHON -m mmquota"
log "Start it:         open $APP_DIR/MiniMaxQuota.app"

# ── 7. verify ──────────────────────────────────────────────────────────────

log "Verifying the bundle"
BUNDLE="$APP_DIR/MiniMaxQuota.app"

if [[ ! -x "$BUNDLE/Contents/MacOS/MiniMaxQuota" ]]; then
    die "The bundle launcher is missing or not executable: $BUNDLE"
fi

if [[ ! -e "$BUNDLE/Contents/MacOS/py" ]]; then
    die "The bundle has no interpreter: $BUNDLE/Contents/MacOS/py"
fi

# The interpreter must be a regular file, not a symlink out of the bundle.
# A bundle containing an escaping symlink cannot be sealed, and macOS then
# drops every notification ("app not found").
if [[ -L "$BUNDLE/Contents/MacOS/py" ]]; then
    die "The bundle interpreter is a symlink -- the signature cannot verify"
    die "and Notification Center would drop every alert."
fi

# The signature has to verify. An unsigned bundle is not registered with
# Notification Center, so no banner ever appears.
if ! codesign --verify --deep --strict "$BUNDLE" 2>/dev/null; then
    warn "The bundle signature does not verify."
    warn "Notification Center will drop every alert until this is fixed."
    warn "Fix: codesign --force --deep --sign - '$BUNDLE'"
fi

# The interpreter must live inside the bundle, otherwise Notification Center
# cannot attribute alerts to the app and they are silently dropped.
BUNDLE_PY="$("$BUNDLE/Contents/MacOS/py" -c 'import sys; print(sys.executable)' 2>/dev/null || true)"
if [[ -n "$BUNDLE_PY" ]]; then
    log "Bundle interpreter: $BUNDLE_PY"
fi

# One live read of the quota, so a broken config is caught here and not
# the first time the user opens the menu.
if ! "$VENV_PYTHON" -m mmquota >/dev/null 2>&1; then
    warn "Could not read the quota just now."
    warn "If you just installed, edit $CONFIG_FILE (paste your keys, or set"
    warn "the proxy URL) and the menu bar will recover on the next poll."
fi

# Exactly one instance may run. Each extra one adds another status item to
# the menu bar, and the dropdown the user opens is whichever instance
# rendered last -- which is how the real quota menu was replaced by a
# stray diagnostic app's placeholder rows.
if [[ "$LOGIN" -eq 1 ]]; then
    RUNNING=0
    for _ in 1 2 3 4 5; do
        RUNNING="$(pgrep -f "$APP_DIR/MiniMaxQuota[.]app/Contents/MacOS" 2>/dev/null | wc -l | tr -d ' ')"
        [[ "${RUNNING:-0}" -ge 1 ]] && break
        sleep 1
    done
    if [[ "${RUNNING:-0}" == "1" ]]; then
        log "One app instance running."
    else
        warn "${RUNNING:-0} app instances are running."
        warn "Each extra instance adds another status item to the menu bar."
    fi
fi
