#!/usr/bin/env bash
set -euo pipefail

# Universal Installer for Al-Quran Azan Companion (Linux)
# Supports: Ubuntu, Debian, Linux Mint, Pop!_OS, Fedora, Arch, Manjaro, openSUSE

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/quran-azan"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
SYSTEMD_DIR="$HOME/.config/systemd/user"

echo "========================================================"
echo "  Installing Al-Quran Azan Companion (Universal Linux)"
echo "========================================================"

# 1. Check audio & notification helpers
if ! command -v mpv >/dev/null 2>&1 && ! command -v ffplay >/dev/null 2>&1; then
  echo "[INFO] Audio player (mpv) not detected. Recommended install command:"
  if command -v apt >/dev/null 2>&1; then
    echo "       sudo apt update && sudo apt install -y mpv libnotify-bin"
  elif command -v dnf >/dev/null 2>&1; then
    echo "       sudo dnf install -y mpv libnotify"
  elif command -v pacman >/dev/null 2>&1; then
    echo "       sudo pacman -S --needed mpv libnotify"
  elif command -v zypper >/dev/null 2>&1; then
    echo "       sudo zypper install -y mpv libnotify-tools"
  fi
fi

# 2. Install daemon script & CLI wrapper
mkdir -p "$APP_DIR" "$BIN_DIR" "$APPS_DIR" "$SYSTEMD_DIR"
cp "$SCRIPT_DIR/quran_azan_linux.py" "$APP_DIR/quran_azan_linux.py"
chmod +x "$APP_DIR/quran_azan_linux.py"

cat <<EOF > "$BIN_DIR/quran-azan"
#!/usr/bin/env bash
exec python3 "$APP_DIR/quran_azan_linux.py" "\$@"
EOF
chmod +x "$BIN_DIR/quran-azan"

# 3. Install real brand hicolor icons
for sz in 128 256 512; do
  if [ -f "$SCRIPT_DIR/icons/quran-azan-${sz}.png" ]; then
    mkdir -p "$HOME/.local/share/icons/hicolor/${sz}x${sz}/apps"
    cp "$SCRIPT_DIR/icons/quran-azan-${sz}.png" \
       "$HOME/.local/share/icons/hicolor/${sz}x${sz}/apps/quran-azan.png"
  fi
done
command -v gtk-update-icon-cache >/dev/null 2>&1 && \
  gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true

# 4. Create Desktop Launcher (.desktop)
cat <<EOF > "$APPS_DIR/quran-azan.desktop"
[Desktop Entry]
Type=Application
Name=Al-Quran Studio
Comment=Dhaka Prayer Times, Azan & Al-Quran (quran.alaminshoron.art)
Exec=xdg-open https://quran.alaminshoron.art
Icon=quran-azan
Terminal=false
Categories=Utility;Audio;
EOF

# 5. Install & enable systemd --user service
cat <<EOF > "$SYSTEMD_DIR/quran-azan.service"
[Unit]
Description=Al-Quran Dhaka Azan Background Companion
After=network-online.target sound.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 %h/.local/share/quran-azan/quran_azan_linux.py --daemon --no-tray
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload
  systemctl --user enable --now quran-azan.service || true
fi

echo ""
echo "[OK] Installed Al-Quran Azan Companion!"
echo "     Commands:"
echo "       quran-azan --status   (View today's Dhaka prayer times)"
echo "       quran-azan --test     (Preview 3s fade-in Adhan)"
echo "       quran-azan --stop     (Silence playing Adhan)"
echo "       quran-azan --quiet on (Switch to silent notifications)"
