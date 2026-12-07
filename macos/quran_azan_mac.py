#!/usr/bin/env python3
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
