#!/usr/bin/env bash
set -euo pipefail
PLIST="$HOME/Library/LaunchAgents/art.alaminshoron.quranazan.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST" "$HOME/.local/bin/quran-azan"
rm -rf "$HOME/Applications/Quran-Azan.app" "$HOME/Library/Application Support/QuranAzan"
echo "[OK] Uninstalled Al-Quran Azan Companion from macOS."
