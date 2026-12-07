#!/usr/bin/env python3
"""
Al-Quran & Azan Windows System Tray Companion Generator
=======================================================
Generates (and optionally compiles) a standalone native Windows .NET 8
System Tray executable (`Quran-Azan.exe`) for https://quran.alaminshoron.art/

Features:
  - Lives quietly in the Windows System Tray with your real brand icon (`app.ico`)
    and a live crimson indicator dot while Adhan is playing
  - Daily sync with https://quran.alaminshoron.art/prayers & local `adhan.mp3` cache
    stored in %APPDATA%\\QuranAzan\\
  - Built-in offline Dhaka astronomical fallback (Karachi 18° / Hanafi Asr) so
    Fajr/Maghrib never miss even if internet is offline
  - Gentle 3-second Adhan volume fade-in (native Windows MCI, zero NuGet deps)
  - Floating bottom-right Stop / Dismiss banner when Adhan triggers
  - Mute Next Prayer, Quiet Mode, Volume control, Start with Windows toggle,
    and 1-click launch of https://quran.alaminshoron.art/

Usage (Windows PowerShell):
  python build_quran_azan_exe.py --out windows\\quran-azan-win --icon icons\\windows\\app.ico --build --self-contained
"""

import argparse
import io
import shutil
import struct
import subprocess
import sys
from pathlib import Path


CSPROJ_XML = r"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>WinExe</OutputType>
    <TargetFramework>net8.0-windows</TargetFramework>
    <UseWindowsForms>true</UseWindowsForms>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>Quran-Azan</AssemblyName>
    <ApplicationIcon>app.ico</ApplicationIcon>
    <Version>2.1.0</Version>
    <Authors>Al Amin Pramanik Shoron</Authors>
    <Product>Al-Quran Azan Companion</Product>
    <Description>Quiet Windows System Tray Azan &amp; Dhaka Prayer Companion for quran.alaminshoron.art</Description>
    <PublishSingleFile>true</PublishSingleFile>
    <IncludeNativeLibrariesForSelfExtract>true</IncludeNativeLibrariesForSelfExtract>
    <EnableCompressionInSingleFile>true</EnableCompressionInSingleFile>
    <DebugType>none</DebugType>
    <DebugSymbols>false</DebugSymbols>
  </PropertyGroup>
  <ItemGroup>
    <EmbeddedResource Include="app.ico" LogicalName="QuranAzan.app.ico" />
  </ItemGroup>
</Project>
"""


PROGRAM_CS = r"""using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace QuranAzan
{
    internal static class Program
    {
        private const string MutexName = "Global\\AlAminShoron_QuranAzan_SingleInstance_v2";

        [STAThread]
        private static void Main()
        {
            using var mutex = new Mutex(true, MutexName, out bool createdNew);
            if (!createdNew)
            {
                MessageBox.Show(
                    "Al-Quran Azan Companion is already running in your Windows System Tray (near the clock).",
                    "Al-Quran Azan",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                return;
            }

            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new AzanTrayContext());
        }
    }

    internal sealed class PrayerEntry
    {
        public string Name { get; set; } = "";
        public string TimeText { get; set; } = "";
        public DateTime LocalTime { get; set; }
    }

    internal sealed class AppSettings
    {
        public int Volume { get; set; } = 85;
        public bool FadeIn { get; set; } = true;
        public bool QuietMode { get; set; } = false;
    }

    internal static class DhakaOfflineCalculator
    {
        private const double Lat = 23.8103;
        private const double Lon = 90.4125;
        private const double TzHours = 6.0;

        private static double SinD(double d) => Math.Sin(d * Math.PI / 180.0);
        private static double CosD(double d) => Math.Cos(d * Math.PI / 180.0);
        private static double FixAngle(double a) => ((a % 360.0) + 360.0) % 360.0;
        private static double FixHour(double h) => ((h % 24.0) + 24.0) % 24.0;

        private static double HourAngleBelow(double depDeg, double declDeg)
        {
            double cosH = (-SinD(depDeg) - SinD(Lat) * SinD(declDeg)) / (CosD(Lat) * CosD(declDeg));
            cosH = Math.Max(-1.0, Math.Min(1.0, cosH));
            return Math.Acos(cosH) * 180.0 / Math.PI / 15.0;
        }

        private static double HourAngleAbove(double altDeg, double declDeg)
        {
            double cosH = (SinD(altDeg) - SinD(Lat) * SinD(declDeg)) / (CosD(Lat) * CosD(declDeg));
            cosH = Math.Max(-1.0, Math.Min(1.0, cosH));
            return Math.Acos(cosH) * 180.0 / Math.PI / 15.0;
        }

        public static List<PrayerEntry> ComputeForDate(DateTime dhakaDate)
        {
            var j2000 = new DateTime(2000, 1, 1, 12, 0, 0, DateTimeKind.Utc);
            var noonUtc = new DateTime(dhakaDate.Year, dhakaDate.Month, dhakaDate.Day, 12, 0, 0, DateTimeKind.Utc);
            double d = (noonUtc - j2000).TotalDays - Lon / 360.0;

            double g = FixAngle(357.529 + 0.98560028 * d);
            double q = FixAngle(280.459 + 0.98564736 * d);
            double l = FixAngle(q + 1.915 * SinD(g) + 0.020 * SinD(2.0 * g));
            double e = 23.439 - 0.00000036 * d;

            double ra = FixHour(Math.Atan2(CosD(e) * SinD(l), CosD(l)) * 180.0 / Math.PI / 15.0);
            double decl = Math.Asin(SinD(e) * SinD(l)) * 180.0 / Math.PI;
            double eqT = q / 15.0 - ra;
            if (eqT > 12.0) eqT -= 24.0;
            if (eqT < -12.0) eqT += 24.0;

            double dhuhr = FixHour(12.0 + TzHours - Lon / 15.0 - eqT);
            double fajr = dhuhr - HourAngleBelow(18.0, decl);
            double maghrib = dhuhr + HourAngleBelow(0.833, decl);
            double isha = dhuhr + HourAngleBelow(18.0, decl);
            double asrAlt = Math.Atan(1.0 / (2.0 + Math.Tan(Math.Abs(Lat - decl) * Math.PI / 180.0))) * 180.0 / Math.PI;
            double asr = dhuhr + HourAngleAbove(asrAlt, decl);

            var offset = TimeSpan.FromHours(TzHours);
            var list = new List<PrayerEntry>();
            var pairs = new (string Name, double Hours)[]
            {
                ("Fajr", fajr),
                ("Dhuhr", dhuhr),
                ("Asr", asr),
                ("Maghrib", maghrib),
                ("Isha", isha)
            };

            foreach (var (name, decHours) in pairs)
            {
                int totalMins = (int)Math.Round(decHours * 60.0);
                int hh = Math.Clamp(totalMins / 60, 0, 23);
                int mm = Math.Clamp(totalMins % 60, 0, 59);
                var dto = new DateTimeOffset(dhakaDate.Year, dhakaDate.Month, dhakaDate.Day, hh, mm, 0, offset);
                DateTime local = dto.ToLocalTime().DateTime;
                list.Add(new PrayerEntry
                {
                    Name = name,
                    LocalTime = local,
                    TimeText = local.ToString("hh:mm tt")
                });
            }
            return list;
        }
    }

    internal static class MonogramIconFactory
    {
        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool DestroyIcon(IntPtr hIcon);

        public static Icon CreateTrayIcon(bool highlightPlaying = false)
        {
            // Prefer the embedded real brand logo (`app.ico`) compiled into the EXE
            try
            {
                using Stream? icoStream = Assembly.GetExecutingAssembly().GetManifestResourceStream("QuranAzan.app.ico");
                if (icoStream != null)
                {
                    using var baseIcon = new Icon(icoStream, new Size(64, 64));
                    if (!highlightPlaying)
                    {
                        return (Icon)baseIcon.Clone();
                    }

                    using var bmpOverlay = baseIcon.ToBitmap();
                    using var gOver = Graphics.FromImage(bmpOverlay);
                    gOver.SmoothingMode = SmoothingMode.AntiAlias;
                    using var ringBrush = new SolidBrush(Color.FromArgb(10, 10, 12));
                    using var dotBrush = new SolidBrush(Color.FromArgb(207, 35, 54));
                    gOver.FillEllipse(ringBrush, 40, 40, 22, 22);
                    gOver.FillEllipse(dotBrush, 43, 43, 16, 16);

                    IntPtr hOver = bmpOverlay.GetHicon();
                    try
                    {
                        using var tmp = Icon.FromHandle(hOver);
                        return (Icon)tmp.Clone();
                    }
                    finally
                    {
                        DestroyIcon(hOver);
                    }
                }
            }
            catch
            {
                // Fall back to geometric tile below if embedded resource is unavailable
            }

            using var bmp = new Bitmap(64, 64);
            using var g = Graphics.FromImage(bmp);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Color.Transparent);

            using (var bgBrush = new SolidBrush(Color.FromArgb(10, 10, 12)))
                g.FillEllipse(bgBrush, 2, 2, 60, 60);

            using (var pen = new Pen(highlightPlaying ? Color.FromArgb(207, 35, 54) : Color.FromArgb(246, 244, 239), 3f))
                g.DrawPolygon(pen, new[] { new Point(32, 10), new Point(54, 32), new Point(32, 54), new Point(10, 32) });

            IntPtr hIcon = bmp.GetHicon();
            try
            {
                using var tmp = Icon.FromHandle(hIcon);
                return (Icon)tmp.Clone();
            }
            finally
            {
                DestroyIcon(hIcon);
            }
        }
    }

    internal sealed class MciAdhanPlayer : IDisposable
    {
        private const string Alias = "shoron_quran_adhan";
        private readonly System.Windows.Forms.Timer _fadeTimer;
        private int _targetVolume = 850;
        private int _currentVolume = 0;
        private int _fadeStep = 0;

        public bool IsPlaying { get; private set; }
        public event Action? PlaybackStopped;

        [DllImport("winmm.dll", CharSet = CharSet.Unicode)]
        private static extern int mciSendString(string command, StringBuilder? buffer, int bufferSize, IntPtr hwndCallback);

        public MciAdhanPlayer()
        {
            _fadeTimer = new System.Windows.Forms.Timer { Interval = 120 };
            _fadeTimer.Tick += OnFadeTick;
        }

        public bool Play(string mp3Path, int volumePercent, bool fadeIn)
        {
            Stop();
            if (!File.Exists(mp3Path)) return false;

            _targetVolume = Math.Clamp(volumePercent, 5, 100) * 10;
            int openRc = mciSendString($"open \"{mp3Path}\" type mpegvideo alias {Alias}", null, 0, IntPtr.Zero);
            if (openRc != 0) return false;

            if (fadeIn)
            {
                _currentVolume = 40;
                _fadeStep = Math.Max(15, (_targetVolume - _currentVolume) / 25); // ~3 seconds
                mciSendString($"setaudio {Alias} volume to {_currentVolume}", null, 0, IntPtr.Zero);
            }
            else
            {
                _currentVolume = _targetVolume;
                mciSendString($"setaudio {Alias} volume to {_targetVolume}", null, 0, IntPtr.Zero);
            }

            int playRc = mciSendString($"play {Alias}", null, 0, IntPtr.Zero);
            if (playRc != 0)
            {
                Stop();
                return false;
            }

            IsPlaying = true;
            _fadeTimer.Start();
            return true;
        }

        private void OnFadeTick(object? sender, EventArgs e)
        {
            if (!IsPlaying)
            {
                _fadeTimer.Stop();
                return;
            }

            if (_currentVolume < _targetVolume)
            {
                _currentVolume = Math.Min(_targetVolume, _currentVolume + _fadeStep);
                mciSendString($"setaudio {Alias} volume to {_currentVolume}", null, 0, IntPtr.Zero);
            }

            var sb = new StringBuilder(64);
            if (mciSendString($"status {Alias} mode", sb, sb.Capacity, IntPtr.Zero) == 0)
            {
                string mode = sb.ToString().Trim().ToLowerInvariant();
                if (mode != "playing" && mode != "seeking")
                {
                    Stop();
                }
            }
        }

        public void Stop()
        {
            _fadeTimer.Stop();
            bool wasPlaying = IsPlaying;
            IsPlaying = false;
            try
            {
                mciSendString($"stop {Alias}", null, 0, IntPtr.Zero);
                mciSendString($"close {Alias}", null, 0, IntPtr.Zero);
            }
            catch { }

            if (wasPlaying)
            {
                PlaybackStopped?.Invoke();
            }
        }

        public void Dispose()
        {
            Stop();
            _fadeTimer.Dispose();
        }
    }

    internal sealed class AdhanBannerForm : Form
    {
        public AdhanBannerForm(string prayerName, Action onStop, Action onOpenSite)
        {
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            ShowInTaskbar = false;
            TopMost = true;
            Width = 340;
            Height = 132;
            BackColor = Color.FromArgb(14, 14, 18);
            ForeColor = Color.FromArgb(244, 241, 234);

            var area = Screen.PrimaryScreen?.WorkingArea ?? new Rectangle(0, 0, 1280, 720);
            Location = new Point(area.Right - Width - 18, area.Bottom - Height - 18);

            Paint += (_, e) =>
            {
                using var pen = new Pen(Color.FromArgb(158, 27, 36), 2);
                e.Graphics.DrawRectangle(pen, 1, 1, Width - 2, Height - 2);
            };

            var kicker = new Label
            {
                Text = "DHAKA PRAYER TIME · AL-QURAN",
                Font = new Font("Consolas", 8f, FontStyle.Bold),
                ForeColor = Color.FromArgb(207, 35, 54),
                Location = new Point(16, 14),
                AutoSize = true
            };

            var title = new Label
            {
                Text = $"Time for {prayerName}",
                Font = new Font("Segoe UI", 13.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(244, 241, 234),
                Location = new Point(14, 34),
                AutoSize = true
            };

            var stopBtn = new Button
            {
                Text = "Stop Adhan",
                BackColor = Color.FromArgb(158, 27, 36),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat,
                Font = new Font("Segoe UI", 9f, FontStyle.Bold),
                Size = new Size(135, 34),
                Location = new Point(16, 80),
                Cursor = Cursors.Hand
            };
            stopBtn.FlatAppearance.BorderSize = 0;
            stopBtn.Click += (_, _) =>
            {
                onStop();
                Close();
            };

            var openBtn = new Button
            {
                Text = "Open Quran",
                BackColor = Color.FromArgb(28, 28, 36),
                ForeColor = Color.FromArgb(244, 241, 234),
                FlatStyle = FlatStyle.Flat,
                Font = new Font("Segoe UI", 9f),
                Size = new Size(110, 34),
                Location = new Point(160, 80),
                Cursor = Cursors.Hand
            };
            openBtn.FlatAppearance.BorderColor = Color.FromArgb(64, 64, 78);
            openBtn.Click += (_, _) => onOpenSite();

            var hideBtn = new Button
            {
                Text = "×",
                BackColor = Color.Transparent,
                ForeColor = Color.FromArgb(160, 160, 172),
                FlatStyle = FlatStyle.Flat,
                Font = new Font("Segoe UI", 12f, FontStyle.Bold),
                Size = new Size(32, 30),
                Location = new Point(Width - 38, 6),
                Cursor = Cursors.Hand
            };
            hideBtn.FlatAppearance.BorderSize = 0;
            hideBtn.Click += (_, _) => Close();

            Controls.AddRange(new Control[] { kicker, title, stopBtn, openBtn, hideBtn });
        }
    }

    internal sealed class AzanTrayContext : ApplicationContext
    {
        private const string BaseUrl = "https://quran.alaminshoron.art";
        private const string StartupRegKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        private const string StartupValueName = "QuranAzanCompanion";

        private readonly string _dataDir;
        private readonly string _cacheJsonPath;
        private readonly string _adhanMp3Path;
        private readonly string _settingsPath;

        private readonly HttpClient _http;
        private readonly NotifyIcon _trayIcon;
        private readonly ContextMenuStrip _menu;
        private readonly MciAdhanPlayer _player;
        private readonly System.Windows.Forms.Timer _tickTimer;

        private readonly Icon _idleIcon;
        private readonly Icon _playingIcon;

        private AppSettings _settings = new();
        private List<PrayerEntry> _todayPrayers = new();
        private List<PrayerEntry> _tomorrowPrayers = new();
        private string _sourceLabel = "Syncing...";
        private DateTime _lastLoadedDate = DateTime.MinValue;
        private string _lastTriggeredKey = "";
        private string? _mutedPrayerKey = null;
        private AdhanBannerForm? _banner;

        private readonly ToolStripMenuItem _headerItem;
        private readonly ToolStripMenuItem _scheduleItem;
        private readonly ToolStripMenuItem _stopItem;
        private readonly ToolStripMenuItem _muteNextItem;
        private readonly ToolStripMenuItem _quietItem;
        private readonly ToolStripMenuItem _fadeItem;
        private readonly ToolStripMenuItem _startupItem;

        public AzanTrayContext()
        {
            _dataDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "QuranAzan"
            );
            Directory.CreateDirectory(_dataDir);
            _cacheJsonPath = Path.Combine(_dataDir, "prayers-cache.json");
            _adhanMp3Path = Path.Combine(_dataDir, "adhan.mp3");
            _settingsPath = Path.Combine(_dataDir, "settings.json");

            LoadSettings();

            _http = new HttpClient { Timeout = TimeSpan.FromSeconds(15) };
            _http.DefaultRequestHeaders.UserAgent.ParseAdd("QuranAzanWin/2.1");

            _idleIcon = MonogramIconFactory.CreateTrayIcon(false);
            _playingIcon = MonogramIconFactory.CreateTrayIcon(true);

            _player = new MciAdhanPlayer();
            _player.PlaybackStopped += OnAudioStopped;

            _menu = new ContextMenuStrip();
            _headerItem = new ToolStripMenuItem("Al-Quran Azan · Dhaka") { Enabled = false };
            _scheduleItem = new ToolStripMenuItem("Today's Dhaka Schedule");
            _stopItem = new ToolStripMenuItem("Stop Adhan", null, (_, _) => StopAdhan()) { Enabled = false };
            _muteNextItem = new ToolStripMenuItem("Mute Next Adhan", null, (_, _) => ToggleMuteNext());

            var testItem = new ToolStripMenuItem("Test Adhan (3s Fade-In)", null, async (_, _) => await TestAdhanAsync());
            var openItem = new ToolStripMenuItem("Open quran.alaminshoron.art", null, (_, _) => OpenWebsite());
            var syncItem = new ToolStripMenuItem("Sync Schedule Now", null, async (_, _) => await SyncScheduleAsync(true));

            _quietItem = new ToolStripMenuItem("Quiet Mode (Toast Only)", null, (_, _) =>
            {
                _settings.QuietMode = !_settings.QuietMode;
                _quietItem.Checked = _settings.QuietMode;
                SaveSettings();
            })
            { Checked = _settings.QuietMode };

            _fadeItem = new ToolStripMenuItem("Gentle 3s Fade-In", null, (_, _) =>
            {
                _settings.FadeIn = !_settings.FadeIn;
                _fadeItem.Checked = _settings.FadeIn;
                SaveSettings();
            })
            { Checked = _settings.FadeIn };

            var volMenu = new ToolStripMenuItem("Adhan Volume");
            foreach (int pct in new[] { 40, 60, 80, 90, 100 })
            {
                int captured = pct;
                var vItem = new ToolStripMenuItem($"{captured}%", null, (_, _) =>
                {
                    _settings.Volume = captured;
                    SaveSettings();
                    foreach (ToolStripMenuItem sub in volMenu.DropDownItems)
                        sub.Checked = sub.Text == $"{captured}%";
                })
                { Checked = _settings.Volume == captured };
                volMenu.DropDownItems.Add(vItem);
            }

            _startupItem = new ToolStripMenuItem("Start with Windows", null, (_, _) => ToggleStartup())
            { Checked = IsStartupEnabled() };

            var quitItem = new ToolStripMenuItem("Quit", null, (_, _) => ExitApp());

            _menu.Items.AddRange(new ToolStripItem[]
            {
                _headerItem,
                new ToolStripSeparator(),
                _scheduleItem,
                _stopItem,
                _muteNextItem,
                testItem,
                new ToolStripSeparator(),
                openItem,
                syncItem,
                new ToolStripSeparator(),
                _quietItem,
                _fadeItem,
                volMenu,
                _startupItem,
                new ToolStripSeparator(),
                quitItem
            });

            _trayIcon = new NotifyIcon
            {
                Icon = _idleIcon,
                Text = "Al-Quran Azan · Syncing...",
                ContextMenuStrip = _menu,
                Visible = true
            };
            _trayIcon.DoubleClick += (_, _) => OpenWebsite();

            _tickTimer = new System.Windows.Forms.Timer { Interval = 1000 };
            _tickTimer.Tick += OnTick;
            _tickTimer.Start();

            LoadOfflineFallback();
            _ = SyncScheduleAsync(false);
        }

        private void LoadSettings()
        {
            try
            {
                if (File.Exists(_settingsPath))
                {
                    var loaded = JsonSerializer.Deserialize<AppSettings>(File.ReadAllText(_settingsPath));
                    if (loaded != null) _settings = loaded;
                }
            }
            catch { }
        }

        private void SaveSettings()
        {
            try
            {
                File.WriteAllText(_settingsPath, JsonSerializer.Serialize(_settings, new JsonSerializerOptions { WriteIndented = true }));
            }
            catch { }
        }

        private void LoadOfflineFallback()
        {
            DateTime dhakaNow = DateTimeOffset.UtcNow.ToOffset(TimeSpan.FromHours(6)).DateTime;
            _todayPrayers = DhakaOfflineCalculator.ComputeForDate(dhakaNow);
            _tomorrowPrayers = DhakaOfflineCalculator.ComputeForDate(dhakaNow.AddDays(1));
            _lastLoadedDate = DateTime.Today;
            _sourceLabel = "Offline Dhaka Fallback";
            RebuildScheduleSubmenu();
        }

        private async Task SyncScheduleAsync(bool showToast)
        {
            bool syncedOnline = false;
            try
            {
                string json = await _http.GetStringAsync($"{BaseUrl}/prayers");
                if (TryParsePrayersJson(json, out var today, out var tomorrow))
                {
                    _todayPrayers = today;
                    _tomorrowPrayers = tomorrow;
                    _lastLoadedDate = DateTime.Today;
                    _sourceLabel = "quran.alaminshoron.art";
                    await File.WriteAllTextAsync(_cacheJsonPath, json);
                    syncedOnline = true;
                }
            }
            catch
            {
                if (File.Exists(_cacheJsonPath))
                {
                    try
                    {
                        string cached = await File.ReadAllTextAsync(_cacheJsonPath);
                        if (TryParsePrayersJson(cached, out var today, out var tomorrow) &&
                            today.Any(p => p.LocalTime.Date == DateTime.Today))
                        {
                            _todayPrayers = today;
                            _tomorrowPrayers = tomorrow;
                            _lastLoadedDate = DateTime.Today;
                            _sourceLabel = "Local Cached Schedule";
                        }
                    }
                    catch { }
                }
            }

            // Ensure Adhan MP3 is cached locally for offline playback
            if (!File.Exists(_adhanMp3Path) || new FileInfo(_adhanMp3Path).Length < 10_000)
            {
                try
                {
                    byte[] mp3 = await _http.GetByteArrayAsync($"{BaseUrl}/adhan.mp3");
                    if (mp3.Length > 10_000)
                        await File.WriteAllBytesAsync(_adhanMp3Path, mp3);
                }
                catch { }
            }

            RebuildScheduleSubmenu();
            if (showToast)
            {
                _trayIcon.ShowBalloonTip(
                    2500,
                    "Al-Quran Azan",
                    syncedOnline ? "Synced today's Dhaka prayer times." : "Offline — using local Dhaka calculation.",
                    ToolTipIcon.Info
                );
            }
        }

        private static bool TryParsePrayersJson(string json, out List<PrayerEntry> today, out List<PrayerEntry> tomorrow)
        {
            today = new List<PrayerEntry>();
            tomorrow = new List<PrayerEntry>();
            try
            {
                using var doc = JsonDocument.Parse(json);
                var root = doc.RootElement;
                ParseArray(root, "today", today);
                ParseArray(root, "tomorrow", tomorrow);
                return today.Count > 0;
            }
            catch
            {
                return false;
            }
        }

        private static void ParseArray(JsonElement root, string prop, List<PrayerEntry> target)
        {
            if (!root.TryGetProperty(prop, out var arr) || arr.ValueKind != JsonValueKind.Array) return;
            foreach (var item in arr.EnumerateArray())
            {
                string name = item.TryGetProperty("name", out var nEl) ? (nEl.GetString() ?? "") : "";
                if (string.IsNullOrWhiteSpace(name)) continue;
                if (item.TryGetProperty("at", out var atEl) && atEl.TryGetDouble(out double unixSec))
                {
                    DateTime local = DateTimeOffset.FromUnixTimeSeconds((long)Math.Round(unixSec)).ToLocalTime().DateTime;
                    target.Add(new PrayerEntry
                    {
                        Name = name,
                        LocalTime = local,
                        TimeText = local.ToString("hh:mm tt")
                    });
                }
            }
        }

        private PrayerEntry? GetNextPrayer()
        {
            DateTime now = DateTime.Now;
            return _todayPrayers
                .Concat(_tomorrowPrayers)
                .OrderBy(p => p.LocalTime)
                .FirstOrDefault(p => p.LocalTime > now);
        }

        private void RebuildScheduleSubmenu()
        {
            _scheduleItem.DropDownItems.Clear();
            var next = GetNextPrayer();
            foreach (var p in _todayPrayers)
            {
                string mark = (next != null && next.LocalTime == p.LocalTime) ? "  ◀ Next" : "";
                _scheduleItem.DropDownItems.Add(new ToolStripMenuItem($"{p.Name,-9}  {p.TimeText}{mark}") { Enabled = false });
            }
            _scheduleItem.DropDownItems.Add(new ToolStripSeparator());
            _scheduleItem.DropDownItems.Add(new ToolStripMenuItem($"Source: {_sourceLabel}") { Enabled = false });
        }

        private void OnTick(object? sender, EventArgs e)
        {
            DateTime now = DateTime.Now;
            if (now.Date != _lastLoadedDate.Date)
            {
                LoadOfflineFallback();
                _ = SyncScheduleAsync(false);
            }

            var next = GetNextPrayer();
            if (next != null)
            {
                TimeSpan rem = next.LocalTime - now;
                if (rem < TimeSpan.Zero) rem = TimeSpan.Zero;
                string countdown = $"{(int)rem.TotalHours:00}:{rem.Minutes:00}:{rem.Seconds:00}";
                string tip = $"Next: {next.Name} · {next.TimeText} (-{countdown})";
                _trayIcon.Text = tip.Length > 63 ? tip[..63] : tip;
                _headerItem.Text = $"Next: {next.Name} at {next.TimeText} (-{countdown})";

                string nextKey = $"{next.LocalTime:yyyy-MM-dd}|{next.Name}";
                _muteNextItem.Checked = _mutedPrayerKey == nextKey;
            }

            foreach (var p in _todayPrayers.Concat(_tomorrowPrayers))
            {
                double diff = (now - p.LocalTime).TotalSeconds;
                if (diff >= 0 && diff <= 20)
                {
                    string key = $"{p.LocalTime:yyyy-MM-dd}|{p.Name}";
                    if (key != _lastTriggeredKey)
                    {
                        _lastTriggeredKey = key;
                        TriggerPrayer(p.Name, key);
                    }
                    break;
                }
            }
        }

        private void TriggerPrayer(string prayerName, string key)
        {
            if (_mutedPrayerKey == key)
            {
                _mutedPrayerKey = null;
                _trayIcon.ShowBalloonTip(4000, $"Time for {prayerName}", "Adhan was muted for this prayer.", ToolTipIcon.Info);
                return;
            }

            if (_settings.QuietMode)
            {
                _trayIcon.ShowBalloonTip(6000, $"Time for {prayerName} · Dhaka", "Quiet mode active (no audio).", ToolTipIcon.Info);
                return;
            }

            StartAdhanPlayback(prayerName);
        }

        private async Task TestAdhanAsync()
        {
            if (!File.Exists(_adhanMp3Path))
                await SyncScheduleAsync(false);
            StartAdhanPlayback("Test Adhan");
        }

        private void StartAdhanPlayback(string prayerName)
        {
            if (!File.Exists(_adhanMp3Path))
            {
                _trayIcon.ShowBalloonTip(4000, $"Time for {prayerName}", "adhan.mp3 not cached yet — connect once to download.", ToolTipIcon.Warning);
                return;
            }

            if (_player.Play(_adhanMp3Path, _settings.Volume, _settings.FadeIn))
            {
                _trayIcon.Icon = _playingIcon;
                _stopItem.Enabled = true;
                ShowBanner(prayerName);
            }
        }

        private void ShowBanner(string prayerName)
        {
            try
            {
                _banner?.Close();
                _banner = new AdhanBannerForm(prayerName, StopAdhan, OpenWebsite);
                _banner.Show();
            }
            catch { }
        }

        private void StopAdhan()
        {
            _player.Stop();
            try { _banner?.Close(); } catch { }
            _banner = null;
        }

        private void OnAudioStopped()
        {
            _trayIcon.Icon = _idleIcon;
            _stopItem.Enabled = false;
        }

        private void ToggleMuteNext()
        {
            var next = GetNextPrayer();
            if (next == null) return;
            string key = $"{next.LocalTime:yyyy-MM-dd}|{next.Name}";
            _mutedPrayerKey = (_mutedPrayerKey == key) ? null : key;
            _muteNextItem.Checked = _mutedPrayerKey == key;
        }

        private void OpenWebsite()
        {
            try
            {
                Process.Start(new ProcessStartInfo(BaseUrl) { UseShellExecute = true });
            }
            catch { }
        }

        private bool IsStartupEnabled()
        {
            try
            {
                using var key = Registry.CurrentUser.OpenSubKey(StartupRegKey, false);
                return key?.GetValue(StartupValueName) != null;
            }
            catch { return false; }
        }

        private void ToggleStartup()
        {
            try
            {
                using var key = Registry.CurrentUser.OpenSubKey(StartupRegKey, true);
                if (key == null) return;
                if (IsStartupEnabled())
                {
                    key.DeleteValue(StartupValueName, false);
                    _startupItem.Checked = false;
                }
                else
                {
                    string exePath = Environment.ProcessPath ?? Application.ExecutablePath;
                    key.SetValue(StartupValueName, $"\"{exePath}\"");
                    _startupItem.Checked = true;
                }
            }
            catch { }
        }

        private void ExitApp()
        {
            _tickTimer.Stop();
            StopAdhan();
            _trayIcon.Visible = false;
            _trayIcon.Dispose();
            _player.Dispose();
            _http.Dispose();
            _idleIcon.Dispose();
            _playingIcon.Dispose();
            ExitThread();
        }
    }
}
"""


BUILD_BAT = r"""@echo off
setlocal
dotnet nuget add source https://api.nuget.org/v3/index.json -n nuget.org >nul 2>&1
echo Building Quran-Azan.exe (Self-Contained Single File)...
dotnet publish QuranAzan.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -o dist
if errorlevel 1 (
    echo [ERROR] Build failed. Ensure .NET 8 SDK is installed:
    echo         winget install --id Microsoft.DotNet.SDK.8 -e --source winget
    exit /b 1
)
echo [OK] Built: dist\Quran-Azan.exe
"""


README_TXT = """Al-Quran & Azan Windows System Tray Companion (v2.1.0)
======================================================
Source : https://quran.alaminshoron.art/

- Double-click Quran-Azan.exe to run quietly in your Windows System Tray.
- Hover the tray icon to see the live countdown to the next Dhaka prayer.
- Right-click the tray icon for Today's Schedule, Test Adhan, Stop Adhan,
  Mute Next Prayer, Quiet Mode, Volume, and Start with Windows.
- Offline-ready: caches today's schedule & adhan.mp3 in %APPDATA%\\QuranAzan\\
  with a built-in Dhaka astronomical fallback.
"""


def build_fallback_ico_bytes(size: int = 64) -> bytes:
    """Minimal fallback ICO if no --icon path is supplied."""
    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (size, size), (10, 10, 12, 255))
        draw = ImageDraw.Draw(img)
        draw.polygon([(32, 8), (56, 32), (32, 56), (8, 32)], outline=(246, 244, 239, 255), fill=(158, 27, 36, 255))
        buf = io.BytesIO()
        img.save(buf, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
        return buf.getvalue()
    except Exception:
        png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf"
            b"\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        header = struct.pack("<HHH", 0, 1, 1)
        entry = struct.pack("<BBBBHHII", 1, 1, 0, 0, 1, 32, len(png), 22)
        return header + entry + png


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def generate_project(out_dir: Path, icon_path: Path | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    write_text(out_dir / "QuranAzan.csproj", CSPROJ_XML)
    write_text(out_dir / "Program.cs", PROGRAM_CS)
    write_text(out_dir / "build.bat", BUILD_BAT)
    write_text(out_dir / "README.txt", README_TXT)

    if icon_path is not None:
        if not icon_path.is_file():
            raise FileNotFoundError(f"Custom icon not found: {icon_path}")
        shutil.copy2(icon_path, out_dir / "app.ico")
        icon_note = f"custom icon ({icon_path.resolve()})"
    else:
        (out_dir / "app.ico").write_bytes(build_fallback_ico_bytes(64))
        icon_note = "built-in fallback icon"

    print(f"[OK] Generated Quran-Azan Windows Tray project at: {out_dir.resolve()}")
    print(f"     Icon  : {icon_note}")
    print("     Files : QuranAzan.csproj, Program.cs, app.ico, build.bat, README.txt")


def ensure_nuget_source(dotnet: str) -> None:
    """Ensures official nuget.org source is registered so --self-contained runtime packs resolve."""
    try:
        res = subprocess.run([dotnet, "nuget", "list", "source"], capture_output=True, text=True, check=False)
        if "api.nuget.org" not in (res.stdout or ""):
            subprocess.run(
                [dotnet, "nuget", "add", "source", "https://api.nuget.org/v3/index.json", "-n", "nuget.org"],
                check=False,
            )
    except Exception:
        pass


def try_build_exe(out_dir: Path, self_contained: bool) -> int:
    dotnet = shutil.which("dotnet")
    if not dotnet:
        print(
            "[INFO] .NET 8 SDK (`dotnet`) is not installed yet.\n"
            "       Install it in PowerShell with:\n"
            "         winget install --id Microsoft.DotNet.SDK.8 -e --source winget\n"
            "       Then reopen PowerShell and run `build.bat` inside the output folder."
        )
        return 1

    if self_contained:
        ensure_nuget_source(dotnet)

    dist_dir = (out_dir / "dist").resolve()
    cmd = [
        dotnet,
        "publish",
        "QuranAzan.csproj",
        "-c", "Release",
        "-r", "win-x64",
        "--self-contained", "true" if self_contained else "false",
        "-p:PublishSingleFile=true",
        "-o", str(dist_dir),
    ]
    print("[BUILD] Running:", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(out_dir.resolve()), check=False)
    if proc.returncode == 0:
        exe = dist_dir / "Quran-Azan.exe"
        size_mb = exe.stat().st_size / (1024 * 1024) if exe.is_file() else 0
        print(f"[OK] Built successfully: {exe} ({size_mb:.1f} MB)")
    return proc.returncode


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate and optionally compile the Quran-Azan.exe Windows System Tray app."
    )
    parser.add_argument(
        "--out",
        default="quran-azan-win",
        help="Output folder for the C# .NET 8 project (default: ./quran-azan-win)",
    )
    parser.add_argument(
        "--icon",
        default=None,
        help="Path to custom .ico file generated by generate_platform_icons.py (e.g. icons/windows/app.ico)",
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Run `dotnet publish` immediately to build dist/Quran-Azan.exe",
    )
    parser.add_argument(
        "--self-contained",
        action="store_true",
        help="Bundle .NET 8 runtime inside Quran-Azan.exe so friends do not need .NET installed",
    )
    args = parser.parse_args()

    out_dir = Path(args.out).expanduser()
    icon_path = Path(args.icon).expanduser() if args.icon else None
    try:
        generate_project(out_dir, icon_path=icon_path)
    except Exception as exc:
        print(f"[ERROR] Project generation failed: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.build:
        sys.exit(try_build_exe(out_dir, self_contained=args.self_contained))
    else:
        print("\nNext step:")
        print(f"  cd {out_dir} && build.bat")


if __name__ == "__main__":
    main()