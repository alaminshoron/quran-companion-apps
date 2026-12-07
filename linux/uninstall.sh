#!/usr/bin/env bash
set -euo pipefail
systemctl --user disable --now quran-azan.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/quran-azan.service"
rm -f "$HOME/.local/bin/quran-azan"
rm -f "$HOME/.local/share/applications/quran-azan.desktop"
rm -rf "$HOME/.local/share/quran-azan"
for sz in 128 256 512; do
  rm -f "$HOME/.local/share/icons/hicolor/${sz}x${sz}/apps/quran-azan.png"
done
systemctl --user daemon-reload 2>/dev/null || true
echo "[OK] Uninstalled Al-Quran Azan Companion."
