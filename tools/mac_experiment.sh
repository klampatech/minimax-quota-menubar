#!/usr/bin/env bash
# Experiment: does a self-contained bundle whose CFBundleExecutable is a REAL
# file (not a symlink to an external interpreter) get accepted by
# usernotificationsd / NotificationCenter on macOS 26.2?
set -uo pipefail

UVPY=/Users/kylelampa/.local/share/uv/python/cpython-3.12.8-macos-aarch64-none
VENV=/Users/kylelampa/Development/minimax-quota-menubar/.venv
SP="$VENV/lib/python3.12/site-packages"
BUNDLE=/tmp/bt9.app
BID=com.klampatech.mmquota9

echo "### 0. is the uv python binary a real file?"
ls -l "$UVPY/bin/python3.12" || true
file "$UVPY/bin/python3.12" 2>/dev/null || true

echo
echo "### 1. codesign status of the INSTALLED app"
codesign -dv --verbose=2 /Users/kylelampa/Applications/MiniMaxQuota.app 2>&1 | head -12
echo "--- verify ---"
codesign --verify --deep --strict --verbose=2 /Users/kylelampa/Applications/MiniMaxQuota.app 2>&1 | head -12

echo
echo "### 2. clang available?"
which clang || echo "no clang"

echo
echo "### 3. build self-contained bundle"
rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
cp -R "$UVPY" "$BUNDLE/Contents/Resources/python"
cp "$UVPY/bin/python3.12" "$BUNDLE/Contents/MacOS/py"      # REAL file, not symlink
chmod +x "$BUNDLE/Contents/MacOS/py"
cat > "$BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>MMQuotaProbe9</string>
  <key>CFBundleDisplayName</key><string>MMQuotaProbe9</string>
  <key>CFBundleIdentifier</key><string>$BID</string>
  <key>CFBundleExecutable</key><string>py</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

cat > /tmp/probe9.py <<'PYEOF'
import os, sys, time
print("PROBE bundle:", __import__("Foundation").NSBundle.mainBundle().bundleIdentifier())
sys.path.insert(0, "/Users/kylelampa/Development/minimax-quota-menubar/.venv/lib/python3.12/site-packages")
try:
    import rumps
    rumps.notification("PROBE9", "selfcontained", "BT9_SELF_CONTAINED_MARKER")
    print("rumps sent")
except Exception as e:
    print("rumps err:", e)
time.sleep(4)
print("done")
PYEOF

cat > "$BUNDLE/Contents/MacOS/run" <<SH
#!/bin/bash
export PYTHONHOME="$BUNDLE/Contents/Resources/python"
export PYTHONPATH="$SP"
export PYTHONUNBUFFERED=1
exec "$BUNDLE/Contents/MacOS/py" /tmp/probe9.py
SH
chmod +x "$BUNDLE/Contents/MacOS/run"

echo "--- sign ---"
codesign --force --deep --sign - "$BUNDLE" 2>&1 | head -5
codesign -dv --verbose=2 "$BUNDLE" 2>&1 | head -8

echo
echo "### 4. start daemon log stream"
LOGF=/tmp/bt9.log
: > "$LOGF"
log stream --style compact --predicate 'process == "usernotificationsd" OR process == "NotificationCenter" OR process == "usernoted"' > "$LOGF" 2>/dev/null &
LOGPID=$!
sleep 3

echo "### 5. launch the self-contained bundle"
open -a "$BUNDLE" 2>&1 || echo "open failed"
sleep 8
kill "$LOGPID" 2>/dev/null

echo
echo "### 6. daemon log for our bundle id"
grep -i -E "$BID|bt9|mmquota9" "$LOGF" | head -40
echo "--- any 'dropping' / 'not allowed' lines ---"
grep -i -E "dropping|not allowed|Presenting|Delivering" "$LOGF" | head -30
