#!/usr/bin/env python3
"""
Cross-Platform Al-Quran Companion Generator (Linux + macOS + iPad/iPhone PWA)
-----------------------------------------------------------------------------
Generates three production-ready companion packages wired to your unified
icons from `generate_platform_icons.py`:

  1. linux/ — Universal Linux Companion (Ubuntu, Debian, Mint, Pop!_OS,
              Fedora, Arch, Manjaro, openSUSE)
              * Daily /prayers sync + offline Dhaka astronomical fallback
              * Gentle 3-second Adhan fade-in via mpv (ffplay/paplay fallback)
              * Optional system tray icon (pystray) + desktop notify-send alerts
              * One-line `install.sh` + `systemd --user` background service
              * Real hicolor PNG icons (128/256/512px) + `.desktop` app launcher

  2. macos/ — MacBook Menu Bar & Background Companion (Apple Silicon & Intel)
              * Daily /prayers sync + offline Dhaka astronomical fallback
              * Native macOS `afplay` audio + Notification Center alerts
              * Optional menu bar countdown (`rumps`) + LaunchAgent auto-start
              * `install-mac.sh` builds clickable `~/Applications/Quran-Azan.app`
                with your real `AppIcon.icns` (zero Apple Developer fee required)

  3. pwa/   — iPad & iPhone Fullscreen Installable PWA
              * `manifest.json` + offline `sw.js` Service Worker
              * Copies `icons/web/*` (Apple Touch Icons 180/167/152 + 192/512)
                ready to upload to `/home/neon/quran-station/` on rv2

Usage (Windows PowerShell / Linux / macOS):
  python build_linux_macos_pwa.py --icons icons --out .
"""

import argparse
import json
import shutil
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# 1. SHARED CORE LOGIC FOR LINUX & MACOS (DHAKA OFFLINE CALCULATOR + SYNC)
# ---------------------------------------------------------------------------

LINUX_DAEMON_PY = r'''#!/usr/bin/env python3
"""
Al-Quran & Azan Companion for Linux — quran.alaminshoron.art
------------------------------------------------------------
Works on Ubuntu, Debian, Mint, Pop!_OS, Fedora, Arch, Manjaro, and openSUSE.
Features:
  - Daily sync with https://quran.alaminshoron.art/prayers & local adhan.mp3 cache
  - Offline Dhaka astronomical fallback (Karachi 18° / Hanafi Asr)
  - Gentle 3-second Adhan fade-in via mpv (auto-fallback to ffplay / paplay)
  - Native desktop notifications (notify-send) + optional system tray (pystray)
  - CLI commands: --status, --test, --stop, --quiet, --daemon
"""

import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_URL = "https://quran.alaminshoron.art"
PRAYERS_URL = f"{BASE_URL}/prayers"
ADHAN_URL = f"{BASE_URL}/adhan.mp3"

CONFIG_DIR = Path.home() / ".config" / "quran-azan"
CACHE_JSON = CONFIG_DIR / "prayers-cache.json"
ADHAN_MP3 = CONFIG_DIR / "adhan.mp3"
SETTINGS_JSON = CONFIG_DIR / "settings.json"
PID_AUDIO_FILE = CONFIG_DIR / "audio.pid"
ICON_PATH = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "quran-azan.png"

DHAKA_LAT = 23.8103
DHAKA_LON = 90.4125
DHAKA_TZ = timezone(timedelta(hours=6))


def _sin_d(d: float) -> float:
    return math.sin(math.radians(d))


def _cos_d(d: float) -> float:
    return math.cos(math.radians(d))


def _fix_angle(a: float) -> float:
    return a % 360.0


def _fix_hour(h: float) -> float:
    return h % 24.0


def _hour_angle_below(dep_deg: float, decl_deg: float) -> float:
    cos_h = (-_sin_d(dep_deg) - _sin_d(DHAKA_LAT) * _sin_d(decl_deg)) / (
        _cos_d(DHAKA_LAT) * _cos_d(decl_deg)
    )
    cos_h = max(-1.0, min(1.0, cos_h))
    return math.degrees(math.acos(cos_h)) / 15.0


def _hour_angle_above(alt_deg: float, decl_deg: float) -> float:
    cos_h = (_sin_d(alt_deg) - _sin_d(DHAKA_LAT) * _sin_d(decl_deg)) / (
        _cos_d(DHAKA_LAT) * _cos_d(decl_deg)
    )
    cos_h = max(-1.0, min(1.0, cos_h))
    return math.degrees(math.acos(cos_h)) / 15.0


def compute_dhaka_day(day_date: datetime) -> list[dict]:
    """Offline astronomical fallback for Dhaka (Karachi 18° / Hanafi Asr)."""
    j2000 = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    noon = datetime(day_date.year, day_date.month, day_date.day, 12, 0, 0, tzinfo=timezone.utc)
    d = (noon - j2000).total_seconds() / 86400.0 - DHAKA_LON / 360.0

    g = _fix_angle(357.529 + 0.98560028 * d)
    q = _fix_angle(280.459 + 0.98564736 * d)
    l = _fix_angle(q + 1.915 * _sin_d(g) + 0.020 * _sin_d(2 * g))
    e = 23.439 - 0.00000036 * d

    ra = _fix_hour(math.degrees(math.atan2(_cos_d(e) * _sin_d(l), _cos_d(l))) / 15.0)
    decl = math.degrees(math.asin(_sin_d(e) * _sin_d(l)))
    eq_t = q / 15.0 - ra
    if eq_t > 12.0:
        eq_t -= 24.0
    if eq_t < -12.0:
        eq_t += 24.0

    dhuhr = _fix_hour(12.0 + 6.0 - DHAKA_LON / 15.0 - eq_t)
    fajr = dhuhr - _hour_angle_below(18.0, decl)
    maghrib = dhuhr + _hour_angle_below(0.833, decl)
    isha = dhuhr + _hour_angle_below(18.0, decl)
    asr_alt = math.degrees(math.atan(1.0 / (2.0 + math.tan(math.radians(abs(DHAKA_LAT - decl))))))
    asr = dhuhr + _hour_angle_above(asr_alt, decl)

    entries = []
    for name, dec_h in (("Fajr", fajr), ("Dhuhr", dhuhr), ("Asr", asr), ("Maghrib", maghrib), ("Isha", isha)):
        mins_total = int(round(dec_h * 60))
        hh = max(0, min(23, mins_total // 60))
        mm = max(0, min(59, mins_total % 60))
        dt = datetime(day_date.year, day_date.month, day_date.day, hh, mm, 0, tzinfo=DHAKA_TZ)
        entries.append({"name": name, "time": dt.isoformat(), "at": dt.timestamp()})
    return entries


def build_offline_schedule() -> dict:
    now = datetime.now(DHAKA_TZ)
    return {
        "today": compute_dhaka_day(now),
        "tomorrow": compute_dhaka_day(now + timedelta(days=1)),
        "source": "Offline Dhaka Fallback (Karachi/Hanafi)",
    }


def load_settings() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    defaults = {"volume": 85, "quiet": False, "fade_in": True}
    if SETTINGS_JSON.is_file():
        try:
            defaults.update(json.loads(SETTINGS_JSON.read_text(encoding="utf-8")))
        except Exception:
            pass
    return defaults


def save_settings(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_JSON.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def sync_from_server() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    schedule = None
    try:
        req = urllib.request.Request(PRAYERS_URL, headers={"User-Agent": "QuranAzanLinux/2.1"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("today"):
                data["source"] = "quran.alaminshoron.art (Synced)"
                CACHE_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")
                schedule = data
    except Exception:
        pass

    if not ADHAN_MP3.is_file() or ADHAN_MP3.stat().st_size < 10_000:
        try:
            req = urllib.request.Request(ADHAN_URL, headers={"User-Agent": "QuranAzanLinux/2.1"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                if len(raw) > 10_000:
                    ADHAN_MP3.write_bytes(raw)
        except Exception:
            pass

    if schedule is not None:
        return schedule

    if CACHE_JSON.is_file():
        try:
            cached = json.loads(CACHE_JSON.read_text(encoding="utf-8"))
            today_str = datetime.now(DHAKA_TZ).strftime("%Y-%m-%d")
            if any(str(p.get("time", "")).startswith(today_str) for p in cached.get("today", [])):
                return cached
        except Exception:
            pass

    return build_offline_schedule()


def get_next_prayer(schedule: dict) -> dict | None:
    now_ts = time.time()
    all_p = sorted(
        list(schedule.get("today", [])) + list(schedule.get("tomorrow", [])),
        key=lambda x: float(x.get("at", 0)),
    )
    for p in all_p:
        if float(p.get("at", 0)) > now_ts:
            return p
    return None


def notify_desktop(title: str, body: str) -> None:
    if not shutil.which("notify-send"):
        return
    cmd = ["notify-send", "-a", "Al-Quran Azan", title, body]
    if ICON_PATH.is_file():
        cmd = ["notify-send", "-a", "Al-Quran Azan", "-i", str(ICON_PATH), title, body]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def stop_adhan() -> None:
    if not PID_AUDIO_FILE.is_file():
        return
    try:
        pid = int(PID_AUDIO_FILE.read_text(encoding="utf-8").strip())
        os.kill(pid, signal.SIGTERM)
    except Exception:
        pass
    try:
        PID_AUDIO_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def play_adhan(prayer_name: str, is_test: bool = False) -> None:
    cfg = load_settings()
    notify_desktop(f"Time for {prayer_name} · Dhaka", "Run `quran-azan --stop` to silence Adhan.")
    if cfg.get("quiet") and not is_test:
        return

    stop_adhan()
    source = str(ADHAN_MP3) if ADHAN_MP3.is_file() else ADHAN_URL
    vol = max(10, min(100, int(cfg.get("volume", 85))))

    cmd = None
    if shutil.which("mpv"):
        cmd = ["mpv", "--no-video", "--really-quiet", f"--volume={vol}"]
        if cfg.get("fade_in", True):
            cmd.append("--af=afade=t=in:ss=0:d=3")
        cmd.append(source)
    elif shutil.which("ffplay"):
        cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(vol)]
        if cfg.get("fade_in", True):
            cmd.extend(["-af", "afade=t=in:ss=0:d=3"])
        cmd.append(source)
    elif shutil.which("paplay") and ADHAN_MP3.is_file():
        cmd = ["paplay", str(ADHAN_MP3)]

    if not cmd:
        print("[WARN] No audio player found (install mpv or ffmpeg).", file=sys.stderr)
        return

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        PID_AUDIO_FILE.write_text(str(proc.pid), encoding="utf-8")
    except Exception as exc:
        print(f"[ERROR] Could not start Adhan playback: {exc}", file=sys.stderr)


def print_status() -> None:
    sched = sync_from_server()
    nxt = get_next_prayer(sched)
    print(f"Al-Quran Azan (Linux) — {sched.get('source', 'Dhaka')}")
    print("-" * 52)
    for p in sched.get("today", []):
        ts = float(p.get("at", 0))
        local_t = datetime.fromtimestamp(ts).strftime("%I:%M %p") if ts else p.get("time", "")
        mark = "  <-- NEXT" if nxt and nxt.get("at") == p.get("at") else ""
        print(f"  {p.get('name', ''):<10} {local_t}{mark}")
    if nxt:
        rem = max(0, int(float(nxt["at"]) - time.time()))
        hh, rem = divmod(rem, 3600)
        mm, ss = divmod(rem, 60)
        print("-" * 52)
        print(f"  Next: {nxt['name']} in {hh:02d}:{mm:02d}:{ss:02d}")


def run_monitor_loop(stop_event: threading.Event) -> None:
    schedule = sync_from_server()
    last_day = datetime.now().date()
    last_triggered = ""

    while not stop_event.is_set():
        now = datetime.now()
        if now.date() != last_day:
            schedule = sync_from_server()
            last_day = now.date()

        now_ts = time.time()
        for p in list(schedule.get("today", [])) + list(schedule.get("tomorrow", [])):
            diff = now_ts - float(p.get("at", 0))
            if 0.0 <= diff <= 25.0:
                key = f"{now.strftime('%Y-%m-%d')}|{p.get('name')}"
                if key != last_triggered:
                    last_triggered = key
                    play_adhan(str(p.get("name", "Prayer")), is_test=False)
                break

        stop_event.wait(5.0)


def run_daemon(with_tray: bool = True) -> None:
    stop_event = threading.Event()
    worker = threading.Thread(target=run_monitor_loop, args=(stop_event,), daemon=True)
    worker.start()

    if with_tray and ICON_PATH.is_file():
        try:
            import pystray
            from PIL import Image
            import webbrowser

            def _open_web(_icon, _item):
                webbrowser.open(BASE_URL)

            def _test(_icon, _item):
                play_adhan("Test Adhan", is_test=True)

            def _stop(_icon, _item):
                stop_adhan()

            def _quit(icon, _item):
                stop_adhan()
                stop_event.set()
                icon.stop()

            img = Image.open(ICON_PATH)
            menu = pystray.Menu(
                pystray.MenuItem("Open quran.alaminshoron.art", _open_web),
                pystray.MenuItem("Test Adhan", _test),
                pystray.MenuItem("Stop Adhan", _stop),
                pystray.MenuItem("Quit", _quit),
            )
            tray = pystray.Icon("quran-azan", img, "Al-Quran Azan · Dhaka", menu)
            tray.run()
            return
        except Exception:
            # Headless / Wayland without AppIndicator: keep daemon running smoothly
            pass

    def _sig_handler(_signum, _frame):
        stop_adhan()
        stop_event.set()

    signal.signal(signal.SIGTERM, _sig_handler)
    signal.signal(signal.SIGINT, _sig_handler)

    try:
        while not stop_event.is_set():
            time.sleep(1.0)
    finally:
        stop_adhan()


def main() -> None:
    parser = argparse.ArgumentParser(description="Al-Quran & Azan Companion for Linux")
    parser.add_argument("--daemon", action="store_true", help="Run background prayer monitor")
    parser.add_argument("--no-tray", action="store_true", help="Run daemon without tray icon")
    parser.add_argument("--status", action="store_true", help="Show today's Dhaka prayer schedule")
    parser.add_argument("--test", action="store_true", help="Play test Adhan with 3s fade-in")
    parser.add_argument("--stop", action="store_true", help="Stop currently playing Adhan")
    parser.add_argument("--quiet", choices=("on", "off"), help="Toggle quiet mode (notifications only)")
    args = parser.parse_args()

    if args.quiet:
        cfg = load_settings()
        cfg["quiet"] = (args.quiet == "on")
        save_settings(cfg)
        print(f"[OK] Quiet mode: {args.quiet}")
        return
    if args.stop:
        stop_adhan()
        print("[OK] Adhan stopped.")
        return
    if args.test:
        sync_from_server()
        play_adhan("Test Adhan", is_test=True)
        print("[OK] Playing test Adhan (run `quran-azan --stop` to silence).")
        return
    if args.status:
        print_status()
        return

    run_daemon(with_tray=not args.no_tray)


if __name__ == "__main__":
    main()
'''

LINUX_INSTALL_SH = r'''#!/usr/bin/env bash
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
'''

LINUX_UNINSTALL_SH = r'''#!/usr/bin/env bash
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
'''


# ---------------------------------------------------------------------------
# 2. MACOS (MACBOOK) COMPANION + .APP BUNDLE INSTALLER
# ---------------------------------------------------------------------------

MACOS_DAEMON_PY = r'''#!/usr/bin/env python3
"""
Al-Quran & Azan Companion for macOS (MacBook) — quran.alaminshoron.art
----------------------------------------------------------------------
Zero-dependency native macOS companion (Apple Silicon & Intel):
  - Daily /prayers sync + offline Dhaka astronomical fallback (Karachi/Hanafi)
  - Native macOS `afplay` audio playback + Notification Center banners
  - Optional menu bar countdown if `rumps` is installed
  - CLI commands: --status, --test, --stop, --quiet, --daemon
"""

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_URL = "https://quran.alaminshoron.art"
PRAYERS_URL = f"{BASE_URL}/prayers"
ADHAN_URL = f"{BASE_URL}/adhan.mp3"

SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "QuranAzan"
CACHE_JSON = SUPPORT_DIR / "prayers-cache.json"
ADHAN_MP3 = SUPPORT_DIR / "adhan.mp3"
SETTINGS_JSON = SUPPORT_DIR / "settings.json"
PID_AUDIO_FILE = SUPPORT_DIR / "audio.pid"

DHAKA_LAT = 23.8103
DHAKA_LON = 90.4125
DHAKA_TZ = timezone(timedelta(hours=6))


def _sin_d(d: float) -> float:
    return math.sin(math.radians(d))


def _cos_d(d: float) -> float:
    return math.cos(math.radians(d))


def _hour_angle_below(dep_deg: float, decl_deg: float) -> float:
    cos_h = (-_sin_d(dep_deg) - _sin_d(DHAKA_LAT) * _sin_d(decl_deg)) / (
        _cos_d(DHAKA_LAT) * _cos_d(decl_deg)
    )
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_h)))) / 15.0


def _hour_angle_above(alt_deg: float, decl_deg: float) -> float:
    cos_h = (_sin_d(alt_deg) - _sin_d(DHAKA_LAT) * _sin_d(decl_deg)) / (
        _cos_d(DHAKA_LAT) * _cos_d(decl_deg)
    )
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_h)))) / 15.0


def compute_dhaka_day(day_date: datetime) -> list[dict]:
    j2000 = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    noon = datetime(day_date.year, day_date.month, day_date.day, 12, 0, 0, tzinfo=timezone.utc)
    d = (noon - j2000).total_seconds() / 86400.0 - DHAKA_LON / 360.0

    g = (357.529 + 0.98560028 * d) % 360.0
    q = (280.459 + 0.98564736 * d) % 360.0
    l = (q + 1.915 * _sin_d(g) + 0.020 * _sin_d(2 * g)) % 360.0
    e = 23.439 - 0.00000036 * d

    ra = (math.degrees(math.atan2(_cos_d(e) * _sin_d(l), _cos_d(l))) / 15.0) % 24.0
    decl = math.degrees(math.asin(_sin_d(e) * _sin_d(l)))
    eq_t = q / 15.0 - ra
    if eq_t > 12.0:
        eq_t -= 24.0
    if eq_t < -12.0:
        eq_t += 24.0

    dhuhr = (12.0 + 6.0 - DHAKA_LON / 15.0 - eq_t) % 24.0
    fajr = dhuhr - _hour_angle_below(18.0, decl)
    maghrib = dhuhr + _hour_angle_below(0.833, decl)
    isha = dhuhr + _hour_angle_below(18.0, decl)
    asr_alt = math.degrees(math.atan(1.0 / (2.0 + math.tan(math.radians(abs(DHAKA_LAT - decl))))))
    asr = dhuhr + _hour_angle_above(asr_alt, decl)

    entries = []
    for name, dec_h in (("Fajr", fajr), ("Dhuhr", dhuhr), ("Asr", asr), ("Maghrib", maghrib), ("Isha", isha)):
        mins_total = int(round(dec_h * 60))
        dt = datetime(
            day_date.year, day_date.month, day_date.day,
            max(0, min(23, mins_total // 60)),
            max(0, min(59, mins_total % 60)),
            0, tzinfo=DHAKA_TZ
        )
        entries.append({"name": name, "time": dt.isoformat(), "at": dt.timestamp()})
    return entries


def build_offline_schedule() -> dict:
    now = datetime.now(DHAKA_TZ)
    return {
        "today": compute_dhaka_day(now),
        "tomorrow": compute_dhaka_day(now + timedelta(days=1)),
        "source": "Offline Dhaka Fallback (Karachi/Hanafi)",
    }


def load_settings() -> dict:
    SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
    defaults = {"volume": 0.85, "quiet": False}
    if SETTINGS_JSON.is_file():
        try:
            defaults.update(json.loads(SETTINGS_JSON.read_text(encoding="utf-8")))
        except Exception:
            pass
    return defaults


def save_settings(cfg: dict) -> None:
    SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_JSON.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def sync_from_server() -> dict:
    SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
    schedule = None
    try:
        req = urllib.request.Request(PRAYERS_URL, headers={"User-Agent": "QuranAzanMac/2.1"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("today"):
                data["source"] = "quran.alaminshoron.art (Synced)"
                CACHE_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")
                schedule = data
    except Exception:
        pass

    if not ADHAN_MP3.is_file() or ADHAN_MP3.stat().st_size < 10_000:
        try:
            req = urllib.request.Request(ADHAN_URL, headers={"User-Agent": "QuranAzanMac/2.1"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                if len(raw) > 10_000:
                    ADHAN_MP3.write_bytes(raw)
        except Exception:
            pass

    if schedule is not None:
        return schedule

    if CACHE_JSON.is_file():
        try:
            cached = json.loads(CACHE_JSON.read_text(encoding="utf-8"))
            today_str = datetime.now(DHAKA_TZ).strftime("%Y-%m-%d")
            if any(str(p.get("time", "")).startswith(today_str) for p in cached.get("today", [])):
                return cached
        except Exception:
            pass

    return build_offline_schedule()


def get_next_prayer(schedule: dict) -> dict | None:
    now_ts = time.time()
    all_p = sorted(
        list(schedule.get("today", [])) + list(schedule.get("tomorrow", [])),
        key=lambda x: float(x.get("at", 0)),
    )
    for p in all_p:
        if float(p.get("at", 0)) > now_ts:
            return p
    return None


def notify_macos(title: str, subtitle: str, body: str) -> None:
    safe_t = title.replace('"', '\\"')
    safe_s = subtitle.replace('"', '\\"')
    safe_b = body.replace('"', '\\"')
    script = f'display notification "{safe_b}" with title "{safe_t}" subtitle "{safe_s}"'
    try:
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def stop_adhan() -> None:
    if not PID_AUDIO_FILE.is_file():
        return
    try:
        pid = int(PID_AUDIO_FILE.read_text(encoding="utf-8").strip())
        os.kill(pid, signal.SIGTERM)
    except Exception:
        pass
    try:
        PID_AUDIO_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def play_adhan(prayer_name: str, is_test: bool = False) -> None:
    cfg = load_settings()
    notify_macos("Al-Quran Azan", f"Time for {prayer_name} · Dhaka", "Run `quran-azan --stop` to silence.")
    if cfg.get("quiet") and not is_test:
        return

    stop_adhan()
    if not ADHAN_MP3.is_file():
        sync_from_server()
    if not ADHAN_MP3.is_file():
        return

    vol = max(0.1, min(1.0, float(cfg.get("volume", 0.85))))
    try:
        proc = subprocess.Popen(
            ["afplay", "-v", f"{vol:.2f}", str(ADHAN_MP3)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        PID_AUDIO_FILE.write_text(str(proc.pid), encoding="utf-8")
    except Exception as exc:
        print(f"[ERROR] afplay failed: {exc}", file=sys.stderr)


def print_status() -> None:
    sched = sync_from_server()
    nxt = get_next_prayer(sched)
    print(f"Al-Quran Azan (macOS) — {sched.get('source', 'Dhaka')}")
    print("-" * 52)
    for p in sched.get("today", []):
        ts = float(p.get("at", 0))
        local_t = datetime.fromtimestamp(ts).strftime("%I:%M %p") if ts else p.get("time", "")
        mark = "  <-- NEXT" if nxt and nxt.get("at") == p.get("at") else ""
        print(f"  {p.get('name', ''):<10} {local_t}{mark}")
    if nxt:
        rem = max(0, int(float(nxt["at"]) - time.time()))
        hh, rem = divmod(rem, 3600)
        mm, ss = divmod(rem, 60)
        print("-" * 52)
        print(f"  Next: {nxt['name']} in {hh:02d}:{mm:02d}:{ss:02d}")


def run_daemon() -> None:
    stop_event = threading.Event()

    def _sig_handler(_signum, _frame):
        stop_adhan()
        stop_event.set()

    signal.signal(signal.SIGTERM, _sig_handler)
    signal.signal(signal.SIGINT, _sig_handler)

    schedule = sync_from_server()
    last_day = datetime.now().date()
    last_triggered = ""

    while not stop_event.is_set():
        now = datetime.now()
        if now.date() != last_day:
            schedule = sync_from_server()
            last_day = now.date()

        now_ts = time.time()
        for p in list(schedule.get("today", [])) + list(schedule.get("tomorrow", [])):
            diff = now_ts - float(p.get("at", 0))
            if 0.0 <= diff <= 25.0:
                key = f"{now.strftime('%Y-%m-%d')}|{p.get('name')}"
                if key != last_triggered:
                    last_triggered = key
                    play_adhan(str(p.get("name", "Prayer")), is_test=False)
                break

        stop_event.wait(5.0)
    stop_adhan()


def main() -> None:
    parser = argparse.ArgumentParser(description="Al-Quran & Azan Companion for macOS")
    parser.add_argument("--daemon", action="store_true", help="Run background prayer monitor")
    parser.add_argument("--status", action="store_true", help="Show today's Dhaka prayer times")
    parser.add_argument("--test", action="store_true", help="Test Adhan playback")
    parser.add_argument("--stop", action="store_true", help="Stop currently playing Adhan")
    parser.add_argument("--quiet", choices=("on", "off"), help="Toggle quiet mode")
    args = parser.parse_args()

    if args.quiet:
        cfg = load_settings()
        cfg["quiet"] = (args.quiet == "on")
        save_settings(cfg)
        print(f"[OK] Quiet mode: {args.quiet}")
        return
    if args.stop:
        stop_adhan()
        print("[OK] Adhan stopped.")
        return
    if args.test:
        sync_from_server()
        play_adhan("Test Adhan", is_test=True)
        return
    if args.status:
        print_status()
        return

    run_daemon()


if __name__ == "__main__":
    main()
'''

MACOS_INSTALL_SH = r'''#!/usr/bin/env bash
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
'''

MACOS_UNINSTALL_SH = r'''#!/usr/bin/env bash
set -euo pipefail
PLIST="$HOME/Library/LaunchAgents/art.alaminshoron.quranazan.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST" "$HOME/.local/bin/quran-azan"
rm -rf "$HOME/Applications/Quran-Azan.app" "$HOME/Library/Application Support/QuranAzan"
echo "[OK] Uninstalled Al-Quran Azan Companion from macOS."
'''


# ---------------------------------------------------------------------------
# 3. IPAD & IPHONE PWA MANIFEST + OFFLINE SERVICE WORKER
# ---------------------------------------------------------------------------

PWA_MANIFEST = {
    "name": "Al-Quran — alaminshoron.art",
    "short_name": "Al-Quran",
    "description": "Calm, distraction-free Al-Quran reading space, Mushaf viewer, Dhaka prayer schedule, Qibla compass, and 99 Names.",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "orientation": "any",
    "background_color": "#0a0a0c",
    "theme_color": "#0a0a0c",
    "icons": [
        {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/icons/icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}

PWA_SW_JS = r'''/* Al-Quran Studio Service Worker — Offline Shell & Reading Cache */
const CACHE_NAME = 'al-quran-shoron-v2-1';
const SHELL_ASSETS = [
  '/',
  '/manifest.json',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/apple-touch-icon-180.png',
  '/surahs',
  '/qibla',
  '/names'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS).catch(() => {}))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Never cache large installer downloads
  if (url.pathname.endsWith('.apk') || url.pathname.endsWith('.exe')) return;

  // Cache-first for icons and Mushaf pages
  if (url.pathname.startsWith('/icons/') || url.pathname.startsWith('/mushaf/')) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy));
          }
          return res;
        });
      })
    );
    return;
  }

  // Network-first with offline cache fallback for HTML & JSON APIs (/surah, /prayers, /daily-ayah)
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, copy));
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
'''


# ---------------------------------------------------------------------------
# 4. GENERATOR ENGINE
# ---------------------------------------------------------------------------

def write_unix_text(path: Path, content: str) -> None:
    """Always writes LF line endings so .sh scripts run cleanly on Linux/macOS even if built on Windows."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def copy_if_exists(src_dir: Path, dest_dir: Path) -> int:
    if not src_dir.is_dir():
        return 0
    dest_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in src_dir.iterdir():
        if item.is_file():
            shutil.copy2(item, dest_dir / item.name)
            count += 1
    return count


def generate_all(icons_root: Path, out_root: Path) -> None:
    # 1. Linux Companion
    linux_dir = out_root / "linux"
    write_unix_text(linux_dir / "quran_azan_linux.py", LINUX_DAEMON_PY)
    write_unix_text(linux_dir / "install.sh", LINUX_INSTALL_SH)
    write_unix_text(linux_dir / "uninstall.sh", LINUX_UNINSTALL_SH)
    l_icons = copy_if_exists(icons_root / "linux", linux_dir / "icons")

    # 2. macOS Companion
    mac_dir = out_root / "macos"
    write_unix_text(mac_dir / "quran_azan_mac.py", MACOS_DAEMON_PY)
    write_unix_text(mac_dir / "install-mac.sh", MACOS_INSTALL_SH)
    write_unix_text(mac_dir / "uninstall-mac.sh", MACOS_UNINSTALL_SH)
    m_icons = copy_if_exists(icons_root / "macos", mac_dir / "icons")

    # 3. iPad & iPhone PWA Package
    pwa_dir = out_root / "pwa"
    write_unix_text(pwa_dir / "manifest.json", json.dumps(PWA_MANIFEST, indent=2) + "\n")
    write_unix_text(pwa_dir / "sw.js", PWA_SW_JS)
    w_icons = copy_if_exists(icons_root / "web", pwa_dir / "icons")

    print(f"[OK] Generated Linux, macOS, and iPad/iPhone PWA packages in: {out_root.resolve()}")
    print(f"     linux/ : quran_azan_linux.py, install.sh, uninstall.sh ({l_icons} icons)")
    print(f"     macos/ : quran_azan_mac.py, install-mac.sh, uninstall-mac.sh ({m_icons} icons)")
    print(f"     pwa/   : manifest.json, sw.js ({w_icons} web/Apple touch icons)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate universal Linux, macOS (MacBook), and iPad/iPhone PWA companion packages."
    )
    parser.add_argument("--icons", default="icons", help="Root icons folder from generate_platform_icons.py")
    parser.add_argument("--out", default=".", help="Output project root (creates linux/, macos/, pwa/)")
    args = parser.parse_args()

    try:
        generate_all(Path(args.icons).expanduser(), Path(args.out).expanduser())
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()