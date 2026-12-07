#!/usr/bin/env bash
set -euo pipefail

# Native macOS Installer for Al-Quran Azan Companion (MacBook — Apple Silicon & Intel)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUPPORT_DIR="$HOME/Library/Application Support/QuranAzan"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"
PLIST="$LAUNCH_AGENTS/art.alaminshoron.quranazan.plist"
APP_BUNDLE="$HOME/Applications/Quran-Azan.app"
BIN_DIR="$HOME/.local/bin"

echo "========================================================"
echo "  Installing Al-Quran Azan Companion (macOS / MacBook)"
echo "========================================================"

mkdir -p "$SUPPORT_DIR" "$LAUNCH_AGENTS" "$BIN_DIR"
cp "$SCRIPT_DIR/quran_azan_mac.py" "$SUPPORT_DIR/quran_azan_mac.py"
chmod +x "$SUPPORT_DIR/quran_azan_mac.py"

# 1. CLI helper (`quran-azan`)
cat <<EOF > "$BIN_DIR/quran-azan"
#!/usr/bin/env bash
exec /usr/bin/env python3 "$SUPPORT_DIR/quran_azan_mac.py" "\$@"
EOF
chmod +x "$BIN_DIR/quran-azan"

# 2. Clickable macOS .app launcher with your real AppIcon.icns
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
if [ -f "$SCRIPT_DIR/icons/AppIcon.icns" ]; then
  cp "$SCRIPT_DIR/icons/AppIcon.icns" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"
fi

cat <<'EOF' > "$APP_BUNDLE/Contents/Info.plist"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Al-Quran</string>
  <key>CFBundleDisplayName</key><string>Al-Quran</string>
  <key>CFBundleIdentifier</key><string>art.alaminshoron.quran.mac</string>
  <key>CFBundleVersion</key><string>2.1.0</string>
  <key>CFBundleExecutable</key><string>launch</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
</dict>
</plist>
EOF

cat <<'EOF' > "$APP_BUNDLE/Contents/MacOS/launch"
#!/usr/bin/env bash
open "https://quran.alaminshoron.art"
EOF
chmod +x "$APP_BUNDLE/Contents/MacOS/launch"

# 3. Auto-start LaunchAgent for Dhaka background Azan alerts
cat <<EOF > "$PLIST"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>art.alaminshoron.quranazan</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/env</string>
    <string>python3</string>
    <string>$SUPPORT_DIR/quran_azan_mac.py</string>
    <string>--daemon</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
EOF

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"

echo ""
echo "[OK] Installed Al-Quran Azan Companion for macOS!"
echo "     App Launcher : ~/Applications/Quran-Azan.app (with your real logo)"
echo "     CLI Commands : ~/.local/bin/quran-azan --status | --test | --stop"
