# Al-Quran & Azan Companions — `quran.alaminshoron.art`

Cross-platform companion apps and unified brand icon pipeline for [**quran.alaminshoron.art**](https://quran.alaminshoron.art) — built for calm, distraction-free Quran reading and reliable Dhaka prayer/Adhan alerts across every device.

## Downloads (Latest Release)

Grab pre-built packages and verify checksums (`SHA256SUMS.txt`) from the [**Releases**](../../releases/latest) page:

| Platform | Package | Highlights |
| :--- | :--- | :--- |
| **Android** | `Al-Quran-Shoron.apk` | WebView studio, hardware magnetometer Qibla compass, background recitation foreground service, local Dhaka prayer notifications |
| **Windows (10/11)** | `Quran-Azan.exe` | Native `.NET 8` System Tray companion, live hover countdown, offline Dhaka calculation fallback, gentle 3s Adhan fade-in, Stop/Dismiss banner |
| **Linux (All Distros)** | `quran-azan-linux.tar.gz` | Universal installer (`Ubuntu`, `Debian`, `Mint`, `Fedora`, `Arch`, `openSUSE`), `systemd --user` background daemon, `mpv` 3s fade-in, `.desktop` launcher |
| **macOS (MacBook)** | `quran-azan-macos.tar.gz` | Apple Silicon & Intel support, clickable `Quran-Azan.app` bundle, native `afplay` playback, Notification Center alerts, LaunchAgent auto-start |
| **iPad & iPhone** | Installable PWA | Open [**quran.alaminshoron.art**](https://quran.alaminshoron.art) in Safari → **Share** → **Add to Home Screen** (fullscreen, offline-cached, never expires) |

## Quick Install

### Windows
1. Download `Quran-Azan.exe` from **Releases**.
2. Double-click to launch quietly in your Windows System Tray (near the clock).
3. Right-click the tray icon for **Today's Dhaka Schedule**, **Test Adhan**, **Mute Next Prayer**, **Quiet Mode**, and **Start with Windows**.

### Linux (Ubuntu, Debian, Mint, Fedora, Arch, Manjaro, openSUSE)
```bash
tar -xzf quran-azan-linux.tar.gz -C /tmp/quran-azan-install
bash /tmp/quran-azan-install/install.sh
quran-azan --status
```
*Commands:* `quran-azan --test` · `quran-azan --stop` · `quran-azan --quiet on`

### macOS (MacBook)
```bash
tar -xzf quran-azan-macos.tar.gz -C /tmp/quran-azan-mac
bash /tmp/quran-azan-mac/install-mac.sh
~/.local/bin/quran-azan --status
```
*Uninstall anytime:* `bash uninstall-mac.sh`

## Building From Source

All platform icons are generated from a single master logo (`brand/logo.png`) so every OS stays visually unified:

```bash
pip install pillow

# 1. Generate icons for Web/iPad, Android, Windows, Linux, and macOS
python generate_platform_icons.py --source brand/logo.png --out icons

# 2. Generate Android Studio / Gradle project
python build_quran_android_app.py --out android/quran-android-app --icons icons/android

# 3. Generate & compile standalone Windows System Tray EXE (.NET 8 SDK required)
python build_quran_azan_exe.py --out windows/quran-azan-win --icon icons/windows/app.ico --build --self-contained

# 4. Generate universal Linux, macOS, and iPad/iPhone PWA packages
python build_linux_macos_pwa.py --icons icons --out .
```

## Security & Verification

Verify any downloaded release file against `SHA256SUMS.txt` on Windows PowerShell:
```powershell
Get-FileHash Quran-Azan.exe -Algorithm SHA256
```

Or on Linux / macOS:
```bash
sha256sum -c SHA256SUMS.txt
```

Crafted by [**Al Amin Pramanik Shoron**](https://alaminshoron.art) · Dhaka, Bangladesh