#!/usr/bin/env python3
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
