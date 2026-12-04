#!/usr/bin/env bash
# Uninstall MiniMax Quota: stop the launch agent and remove the app bundle.
# The config file and keys are LEFT ALONE (delete them by hand if you want).

set -euo pipefail

PLIST="$HOME/Library/LaunchAgents/com.klampatech.minimaxquota.plist"
APP="$HOME/Applications/MiniMaxQuota.app"

launchctl bootout "gui/$(id -u)/com.klampatech.minimaxquota" 2>/dev/null || true
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
rm -rf "$APP"

echo "Removed. Config left at ~/.config/minimax-quota/config.json"
