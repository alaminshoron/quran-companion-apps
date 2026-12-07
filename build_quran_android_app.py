#!/usr/bin/env python3
"""
Al-Quran Android App Project Generator for https://quran.alaminshoron.art/

Generates a complete, ready-to-compile Kotlin Android Studio / Gradle project
tailored to the redesigned quran.alaminshoron.art studio:
  - Seamless WebView shell wired to https://quran.alaminshoron.art/
    (Read, Mushaf, Dhaka Prayers, Hijri Calendar, Qibla, 99 Names, and Learn tabs)
  - Automatic Studio Dark / Gallery Light / Warm Sepia status & nav bar sync
  - Live hardware magnetometer/rotation-vector Qibla compass bridge
  - Background media foreground service so Surah recitation & Adhan keep playing
    when the screen turns off
  - Local Dhaka prayer notification scheduling from /prayers
  - Offline cache fallback + smart Android back-button handling
  - Supports custom unified brand icons from generate_platform_icons.py (`--icons`)

Usage:
  python3 build_quran_android_app.py
  python3 build_quran_android_app.py --out android/quran-android-app --icons icons/android
  python3 build_quran_android_app.py --out android/quran-android-app --icons icons/android --build
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# 1. GRADLE & MANIFEST TEMPLATES
# ---------------------------------------------------------------------------

SETTINGS_GRADLE_KTS = """pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "AlQuranShoron"
include(":app")
"""

ROOT_BUILD_GRADLE_KTS = """plugins {
    id("com.android.application") version "8.5.2" apply false
    id("org.jetbrains.kotlin.android") version "1.9.24" apply false
}
"""

GRADLE_PROPERTIES = """org.gradle.jvmargs=-Xmx3072m -Dfile.encoding=UTF-8
kotlin.compiler.execution.strategy=in-process
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true
"""

APP_BUILD_GRADLE_KTS = """plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "art.alaminshoron.quran"
    compileSdk = 35

    defaultConfig {
        applicationId = "art.alaminshoron.quran"
        minSdk = 26
        targetSdk = 35
        versionCode = 4
        versionName = "2.2.0"
    }

    lint {
        checkReleaseBuilds = false
        abortOnError = false
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    implementation("androidx.webkit:webkit:1.11.0")
}
"""

PROGUARD_RULES = """# Preserve JS bridge methods exposed to quran.alaminshoron.art WebView
-keepclassmembers class art.alaminshoron.quran.MainActivity$AndroidBridge {
    @android.webkit.JavascriptInterface <methods>;
}
"""

ANDROID_MANIFEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">

    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.WAKE_LOCK" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED" />

    <uses-feature
        android:name="android.hardware.sensor.compass"
        android:required="false" />

    <application
        android:allowBackup="true"
        android:icon="@mipmap/ic_launcher"
        android:roundIcon="@mipmap/ic_launcher_round"
        android:label="@string/app_name"
        android:supportsRtl="true"
        android:theme="@style/Theme.AlQuranShoron"
        android:usesCleartextTraffic="false">

        <activity
            android:name=".MainActivity"
            android:configChanges="orientation|screenSize|smallestScreenSize|screenLayout|keyboardHidden"
            android:exported="true"
            android:launchMode="singleTop">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>

            <!-- Allow opening https://quran.alaminshoron.art directly in the app -->
            <intent-filter>
                <action android:name="android.intent.action.VIEW" />
                <category android:name="android.intent.category.DEFAULT" />
                <category android:name="android.intent.category.BROWSABLE" />
                <data
                    android:scheme="https"
                    android:host="quran.alaminshoron.art" />
            </intent-filter>
        </activity>

        <!-- Foreground Media Service keeps recitation & Adhan alive when screen sleeps -->
        <service
            android:name=".AudioPlaybackService"
            android:exported="false"
            android:foregroundServiceType="mediaPlayback" />

        <!-- Local Dhaka Prayer Time Notification Receiver -->
        <receiver
            android:name=".PrayerAlarmReceiver"
            android:exported="false" />

        <!-- Re-schedules Dhaka prayer alerts automatically after phone reboot or app update -->
        <receiver
            android:name=".BootReceiver"
            android:exported="false">
            <intent-filter>
                <action android:name="android.intent.action.BOOT_COMPLETED" />
                <action android:name="android.intent.action.MY_PACKAGE_REPLACED" />
            </intent-filter>
        </receiver>
    </application>
</manifest>
"""


# ---------------------------------------------------------------------------
# 2. ANDROID RESOURCES (LAYOUT, THEMES, STRINGS, FALLBACK ICON)
# ---------------------------------------------------------------------------

STRINGS_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">Al-Quran</string>
</resources>
"""

THEMES_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <style name="Theme.AlQuranShoron" parent="Theme.Material3.DayNight.NoActionBar">
        <item name="android:windowBackground">#0a0a0c</item>
        <item name="android:statusBarColor">#0a0a0c</item>
        <item name="android:navigationBarColor">#0a0a0c</item>
        <item name="colorPrimary">#9e1b24</item>
        <item name="colorSecondary">#be123c</item>
    </style>
</resources>
"""

ACTIVITY_MAIN_XML = """<?xml version="1.0" encoding="utf-8"?>
<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:id="@+id/root_container"
    android:layout_width="match_parent"
    android:layout_height="match_parent"
    android:background="#0a0a0c"
    android:fitsSystemWindows="true">

    <androidx.swiperefreshlayout.widget.SwipeRefreshLayout
        android:id="@+id/swipe_refresh"
        android:layout_width="match_parent"
        android:layout_height="match_parent">

        <WebView
            android:id="@+id/quran_webview"
            android:layout_width="match_parent"
            android:layout_height="match_parent"
            android:background="#0a0a0c"
            android:overScrollMode="never" />
    </androidx.swiperefreshlayout.widget.SwipeRefreshLayout>

    <ProgressBar
        android:id="@+id/top_progress"
        style="?android:attr/progressBarStyleHorizontal"
        android:layout_width="match_parent"
        android:layout_height="3dp"
        android:indeterminate="false"
        android:max="100"
        android:progressTint="#9e1b24"
        android:progressBackgroundTint="#229e1b24"
        android:visibility="gone" />
</FrameLayout>
"""

IC_LAUNCHER_BACKGROUND_XML = """<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <path
        android:fillColor="#0a0a0c"
        android:pathData="M0,0h108v108h-108z" />
</vector>
"""

IC_LAUNCHER_FOREGROUND_XML = """<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <group
        android:translateX="22"
        android:translateY="22">
        <path
            android:fillColor="#27272f"
            android:pathData="M32,12 L10,24 L26,28 Z" />
        <path
            android:fillColor="#f59e0b"
            android:pathData="M32,12 L54,24 L38,28 Z" />
        <path
            android:fillColor="#9e1b24"
            android:pathData="M10,24 L28,52 L26,28 Z" />
        <path
            android:fillColor="#84a955"
            android:pathData="M54,24 L28,52 L38,28 Z" />
        <path
            android:fillColor="#00000000"
            android:strokeColor="#f6f4ef"
            android:strokeWidth="2.6"
            android:strokeLineJoin="round"
            android:pathData="M32,12 L10,24 L28,52 L54,24 Z" />
    </group>
</vector>
"""

IC_LAUNCHER_ANYDPI_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_launcher_background" />
    <foreground android:drawable="@drawable/ic_launcher_foreground" />
</adaptive-icon>
"""


# ---------------------------------------------------------------------------
# 3. KOTLIN SOURCE FILES
# ---------------------------------------------------------------------------

MAIN_ACTIVITY_KT = r'''package art.alaminshoron.quran

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.ProgressBar
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import kotlin.math.abs

/**
 * MainActivity for Al-Quran (https://quran.alaminshoron.art/) — v2.2.0
 *
 * Bridges the web studio with native Android capabilities:
 *  - Dynamic Studio Dark / Gallery Light / Warm Sepia system bar theming
 *  - Real-time magnetometer/rotation-vector Qibla compass rotation
 *  - Foreground playback service with lock-screen Pause/Stop control
 *  - Local Dhaka prayer notification scheduling (today + tomorrow + reboot safe)
 *  - Smart Android back-button navigation synced with the Home hub
 */
class MainActivity : AppCompatActivity(), SensorEventListener {

    companion object {
        const val BASE_URL = "https://quran.alaminshoron.art/"
        const val ALLOWED_HOST = "quran.alaminshoron.art"
        const val PRAYER_CHANNEL_ID = "dhaka_prayer_alerts"
        const val EXTRA_OPEN_TAB = "open_tab"
    }

    private lateinit var rootContainer: FrameLayout
    private lateinit var swipeRefresh: SwipeRefreshLayout
    private lateinit var webView: WebView
    private lateinit var topProgress: ProgressBar

    private lateinit var sensorManager: SensorManager
    private var rotationSensor: Sensor? = null
    private var smoothedAzimuthDeg: Float = 0f
    private var lastCompassEmitMs: Long = 0L

    private var lastBackPressedMs: Long = 0L
    private var pendingOpenTab: String? = null
    private var audioControlReceiverRegistered = false

    private val audioControlReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action == AudioPlaybackService.ACTION_WEBVIEW_PAUSE_AUDIO) {
                runOnUiThread {
                    webView.evaluateJavascript(
                        "document.querySelectorAll('audio').forEach(function(a){ try { a.pause(); } catch(e){} });",
                        null
                    )
                }
            }
        }
    }

    private val requestNotificationPerm =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                PrayerScheduler.scheduleAsync(applicationContext)
            }
        }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        rootContainer = findViewById(R.id.root_container)
        swipeRefresh = findViewById(R.id.swipe_refresh)
        webView = findViewById(R.id.quran_webview)
        topProgress = findViewById(R.id.top_progress)

        pendingOpenTab = intent?.getStringExtra(EXTRA_OPEN_TAB)

        // Keep screen comfortably awake while reading Quran / Mushaf pages
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        sensorManager = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        rotationSensor = sensorManager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)

        createNotificationChannels()
        registerAudioControlReceiver()
        configureSwipeRefresh()
        configureWebView()
        configureBackHandler()

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState)
        } else {
            loadQuranStudio()
        }

        maybeRequestNotificationPermissionAndSchedule()
    }

    private fun registerAudioControlReceiver() {
        if (audioControlReceiverRegistered) return
        val filter = IntentFilter(AudioPlaybackService.ACTION_WEBVIEW_PAUSE_AUDIO)
        ContextCompat.registerReceiver(
            this,
            audioControlReceiver,
            filter,
            ContextCompat.RECEIVER_NOT_EXPORTED
        )
        audioControlReceiverRegistered = true
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val tab = intent.getStringExtra(EXTRA_OPEN_TAB)
        if (!tab.isNullOrBlank()) {
            openWebTab(tab)
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        webView.saveState(outState)
    }

    override fun onResume() {
        super.onResume()
        webView.onResume()
        rotationSensor?.let {
            sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_UI)
        }
    }

    override fun onPause() {
        sensorManager.unregisterListener(this)
        super.onPause()
        // Do NOT call webView.onPause() so background Surah recitation keeps playing
        // when the user turns off the screen.
    }

    override fun onDestroy() {
        sensorManager.unregisterListener(this)
        if (audioControlReceiverRegistered) {
            try {
                unregisterReceiver(audioControlReceiver)
            } catch (_: Exception) {
            }
            audioControlReceiverRegistered = false
        }
        stopAudioService()
        webView.destroy()
        super.onDestroy()
    }

    private fun configureSwipeRefresh() {
        swipeRefresh.setColorSchemeColors(Color.parseColor("#9e1b24"))
        swipeRefresh.setProgressBackgroundColorSchemeColor(Color.parseColor("#111115"))
        swipeRefresh.setOnRefreshListener {
            updateCacheMode()
            webView.reload()
        }
        webView.setOnScrollChangeListener { _, _, scrollY, _, _ ->
            swipeRefresh.isEnabled = scrollY == 0
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView() {
        val settings: WebSettings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.databaseEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        settings.loadWithOverviewMode = true
        settings.useWideViewPort = true
        settings.builtInZoomControls = true
        settings.displayZoomControls = false
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        settings.userAgentString = "${settings.userAgentString} AlQuranShoronApp/2.2"

        updateCacheMode()
        webView.addJavascriptInterface(AndroidBridge(), "AndroidBridge")

        webView.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                if (newProgress in 1..99) {
                    topProgress.visibility = View.VISIBLE
                    topProgress.progress = newProgress
                } else {
                    topProgress.visibility = View.GONE
                }
            }
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView?,
                request: WebResourceRequest?
            ): Boolean {
                val uri = request?.url ?: return false
                val host = uri.host ?: return false
                if (host.equals(ALLOWED_HOST, ignoreCase = true)) {
                    return false
                }
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                } catch (_: Exception) {
                    Toast.makeText(this@MainActivity, uri.toString(), Toast.LENGTH_SHORT).show()
                }
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                swipeRefresh.isRefreshing = false
                topProgress.visibility = View.GONE
                injectNativeHooks()
                pendingOpenTab?.let { tab ->
                    openWebTab(tab)
                    pendingOpenTab = null
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    swipeRefresh.isRefreshing = false
                    topProgress.visibility = View.GONE
                    renderOfflineFallback()
                }
            }
        }
    }

    private fun updateCacheMode() {
        webView.settings.cacheMode = if (isOnline()) {
            WebSettings.LOAD_DEFAULT
        } else {
            WebSettings.LOAD_CACHE_ELSE_NETWORK
        }
    }

    private fun isOnline(): Boolean {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    private fun loadQuranStudio() {
        updateCacheMode()
        webView.loadUrl(BASE_URL)
    }

    private fun openWebTab(tab: String) {
        val safeTab = tab.replace(Regex("[^a-z]"), "")
        val js = """
            (function() {
              var btn = document.querySelector('.nav-tab[data-tab="$safeTab"]');
              if (btn) btn.click();
            })();
        """.trimIndent()
        webView.evaluateJavascript(js, null)
    }

    private fun injectNativeHooks() {
        val hookScript = """
            (function() {
              if (window.__shoronAndroidHooked) return;
              window.__shoronAndroidHooked = true;

              function notifyTheme() {
                try {
                  var th = document.documentElement.getAttribute('data-theme') || 'dark';
                  if (window.AndroidBridge && window.AndroidBridge.onThemeChanged) {
                    window.AndroidBridge.onThemeChanged(th);
                  }
                } catch (e) {}
              }
              notifyTheme();

              var themeObs = new MutationObserver(notifyTheme);
              themeObs.observe(document.documentElement, {
                attributes: true,
                attributeFilter: ['data-theme']
              });

              function checkAnyAudioPlaying() {
                var audios = document.querySelectorAll('audio');
                for (var i = 0; i < audios.length; i++) {
                  if (!audios[i].paused && !audios[i].ended) return true;
                }
                return false;
              }

              function notifyAudioState() {
                try {
                  var playing = checkAnyAudioPlaying();
                  var titleEl = document.getElementById('dock-title') || document.getElementById('surah-title-heading');
                  var subEl = document.getElementById('dock-sub');
                  var title = titleEl ? titleEl.textContent.trim() : 'Al-Quran Recitation';
                  var sub = subEl ? subEl.textContent.trim() : 'quran.alaminshoron.art';
                  if (window.AndroidBridge && window.AndroidBridge.onAudioStateChanged) {
                    window.AndroidBridge.onAudioStateChanged(playing, title, sub);
                  }
                } catch (e) {}
              }

              document.querySelectorAll('audio').forEach(function(a) {
                a.addEventListener('play', notifyAudioState);
                a.addEventListener('pause', notifyAudioState);
                a.addEventListener('ended', notifyAudioState);
              });

              window.__shoronUpdateCompass = function(phoneAzimuthDeg) {
                var needle = document.getElementById('qibla-needle');
                var badge = document.getElementById('qibla-deg-badge');
                if (!needle) return;
                var qiblaBearing = 277.57;
                if (badge) {
                  var parsed = parseFloat(badge.textContent);
                  if (!isNaN(parsed)) qiblaBearing = parsed;
                }
                var relDeg = (qiblaBearing - phoneAzimuthDeg + 360) % 360;
                needle.setAttribute('transform', 'rotate(' + relDeg.toFixed(1) + ' 110 110)');
              };
            })();
        """.trimIndent()
        webView.evaluateJavascript(hookScript, null)
    }

    private fun renderOfflineFallback() {
        val html = """
            <!DOCTYPE html>
            <html>
            <head>
              <meta name="viewport" content="width=device-width, initial-scale=1.0" />
              <style>
                body {
                  margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
                  background: #0a0a0c; color: #f3efe6; font-family: sans-serif; padding: 24px; text-align: center;
                }
                .card {
                  max-width: 360px; width: 100%; background: #111115; border: 1px solid rgba(255,255,255,0.09);
                  border-radius: 20px; padding: 28px 22px;
                }
                .tag { color: #9e1b24; font-size: 11px; letter-spacing: 2px; text-transform: uppercase; }
                h2 { margin: 10px 0 8px; font-weight: 500; }
                p { color: #a1a1aa; font-size: 14px; line-height: 1.6; }
                button {
                  margin-top: 18px; background: #9e1b24; color: #fff; border: none; border-radius: 999px;
                  padding: 12px 28px; font-size: 13px; letter-spacing: 1px; text-transform: uppercase;
                }
              </style>
            </head>
            <body>
              <div class="card">
                <div class="tag">quran.alaminshoron.art</div>
                <h2>Connection Interrupted</h2>
                <p>Unable to reach the Quran station right now. Check your internet connection and try again.</p>
                <button onclick="window.AndroidBridge && window.AndroidBridge.retryLoad()">Retry</button>
              </div>
            </body>
            </html>
        """.trimIndent()
        webView.loadDataWithBaseURL(BASE_URL, html, "text/html", "UTF-8", null)
    }

    /**
     * Smart Back Navigation (v2.2.0):
     *  1. Close Tafsir or Quick-Jump modals if open.
     *  2. If not on the Home tab (`view-home`), return cleanly to Home.
     *  3. On Home, require a double-back tap to exit cleanly.
     */
    private fun configureBackHandler() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                val js = """
                    (function() {
                      var tm = document.getElementById('tafsir-modal');
                      if (tm && !tm.classList.contains('hidden')) {
                        document.getElementById('tafsir-close-btn')?.click();
                        return 'handled';
                      }
                      var sm = document.getElementById('search-modal');
                      if (sm && !sm.classList.contains('hidden')) {
                        document.getElementById('close-search-btn')?.click();
                        return 'handled';
                      }
                      var homeView = document.getElementById('view-home');
                      if (homeView) {
                        if (homeView.classList.contains('hidden')) {
                          document.querySelector('.nav-tab[data-tab="home"]')?.click();
                          return 'handled';
                        }
                        return 'exit';
                      }
                      var readView = document.getElementById('view-read');
                      if (readView && readView.classList.contains('hidden')) {
                        document.querySelector('.nav-tab[data-tab="read"]')?.click();
                        return 'handled';
                      }
                      return 'exit';
                    })();
                """.trimIndent()

                webView.evaluateJavascript(js) { result ->
                    if (result != null && result.contains("handled")) {
                        return@evaluateJavascript
                    }
                    if (webView.canGoBack()) {
                        webView.goBack()
                    } else {
                        val now = System.currentTimeMillis()
                        if (now - lastBackPressedMs < 2000L) {
                            finish()
                        } else {
                            lastBackPressedMs = now
                            Toast.makeText(
                                this@MainActivity,
                                "Press back again to exit",
                                Toast.LENGTH_SHORT
                            ).show()
                        }
                    }
                }
            }
        })
    }

    override fun onSensorChanged(event: SensorEvent?) {
        if (event == null || event.sensor.type != Sensor.TYPE_ROTATION_VECTOR) return
        val rotMatrix = FloatArray(9)
        val orientation = FloatArray(3)
        SensorManager.getRotationMatrixFromVector(rotMatrix, event.values)
        SensorManager.getOrientation(rotMatrix, orientation)

        val rawDeg = ((Math.toDegrees(orientation[0].toDouble()) + 360.0) % 360.0).toFloat()
        var delta = rawDeg - smoothedAzimuthDeg
        if (delta > 180f) delta -= 360f
        if (delta < -180f) delta += 360f
        smoothedAzimuthDeg = (smoothedAzimuthDeg + delta * 0.18f + 360f) % 360f

        val now = System.currentTimeMillis()
        if (now - lastCompassEmitMs > 120L && abs(delta) > 0.4f) {
            lastCompassEmitMs = now
            val degStr = String.format(java.util.Locale.US, "%.1f", smoothedAzimuthDeg)
            webView.evaluateJavascript(
                "window.__shoronUpdateCompass && window.__shoronUpdateCompass($degStr);",
                null
            )
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {
        // No-op
    }

    private fun applySystemBarTheme(theme: String) {
        val (bgHex, lightIcons) = when (theme) {
            "light" -> Pair("#f6f4ef", true)
            "sepia" -> Pair("#efe7d6", true)
            else -> Pair("#0a0a0c", false)
        }
        val colorInt = Color.parseColor(bgHex)
        rootContainer.setBackgroundColor(colorInt)
        webView.setBackgroundColor(colorInt)
        window.statusBarColor = colorInt
        window.navigationBarColor = colorInt

        val insetsController = WindowInsetsControllerCompat(window, window.decorView)
        insetsController.isAppearanceLightStatusBars = lightIcons
        insetsController.isAppearanceLightNavigationBars = lightIcons
    }

    private fun startAudioService(title: String, subtitle: String) {
        val intent = Intent(this, AudioPlaybackService::class.java).apply {
            action = AudioPlaybackService.ACTION_START
            putExtra(AudioPlaybackService.EXTRA_TITLE, title)
            putExtra(AudioPlaybackService.EXTRA_SUBTITLE, subtitle)
        }
        try {
            ContextCompat.startForegroundService(this, intent)
        } catch (_: Exception) {
        }
    }

    private fun stopAudioService() {
        val intent = Intent(this, AudioPlaybackService::class.java).apply {
            action = AudioPlaybackService.ACTION_STOP
        }
        try {
            startService(intent)
        } catch (_: Exception) {
        }
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val prayerChannel = NotificationChannel(
                PRAYER_CHANNEL_ID,
                "Dhaka Prayer Times",
                NotificationManager.IMPORTANCE_DEFAULT
            ).apply {
                description = "Gentle reminders for Fajr, Dhuhr, Asr, Maghrib, and Isha in Dhaka."
            }
            nm.createNotificationChannel(prayerChannel)
        }
    }

    private fun maybeRequestNotificationPermissionAndSchedule() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (granted) {
                PrayerScheduler.scheduleAsync(applicationContext)
            } else {
                requestNotificationPerm.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        } else {
            PrayerScheduler.scheduleAsync(applicationContext)
        }
    }

    inner class AndroidBridge {
        @JavascriptInterface
        fun onThemeChanged(theme: String) {
            runOnUiThread { applySystemBarTheme(theme) }
        }

        @JavascriptInterface
        fun onAudioStateChanged(playing: Boolean, title: String, subtitle: String) {
            runOnUiThread {
                if (playing) {
                    startAudioService(title, subtitle)
                } else {
                    stopAudioService()
                }
            }
        }

        @JavascriptInterface
        fun retryLoad() {
            runOnUiThread { loadQuranStudio() }
        }
    }
}
'''

AUDIO_PLAYBACK_SERVICE_KT = """package art.alaminshoron.quran

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat

/**
 * Lightweight foreground media service that holds a partial wake-lock and shows
 * a lock-screen notification with a one-tap Stop/Pause button while Quran recitation
 * or Adhan audio is playing in the WebView.
 */
class AudioPlaybackService : Service() {

    companion object {
        const val CHANNEL_ID = "quran_audio_playback"
        const val NOTIFICATION_ID = 1042
        const val ACTION_START = "art.alaminshoron.quran.ACTION_START_AUDIO"
        const val ACTION_STOP = "art.alaminshoron.quran.ACTION_STOP_AUDIO"
        const val ACTION_STOP_FROM_NOTIF = "art.alaminshoron.quran.ACTION_STOP_FROM_NOTIF"
        const val ACTION_WEBVIEW_PAUSE_AUDIO = "art.alaminshoron.quran.ACTION_WEBVIEW_PAUSE_AUDIO"
        const val EXTRA_TITLE = "extra_title"
        const val EXTRA_SUBTITLE = "extra_subtitle"
    }

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        ensureChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP_FROM_NOTIF -> {
                val pauseIntent = Intent(ACTION_WEBVIEW_PAUSE_AUDIO).apply {
                    setPackage(packageName)
                }
                sendBroadcast(pauseIntent)
                releaseWakeLock()
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_STOP -> {
                releaseWakeLock()
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_START -> {
                val title = intent.getStringExtra(EXTRA_TITLE) ?: "Al-Quran Recitation"
                val subtitle = intent.getStringExtra(EXTRA_SUBTITLE) ?: "quran.alaminshoron.art"
                acquireWakeLock()
                val notification = buildNotification(title, subtitle)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    startForeground(
                        NOTIFICATION_ID,
                        notification,
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
                    )
                } else {
                    startForeground(NOTIFICATION_ID, notification)
                }
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        releaseWakeLock()
        super.onDestroy()
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val ch = NotificationChannel(
                CHANNEL_ID,
                "Quran Recitation Playback",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Keeps Surah recitation playing while the screen is off."
                setSound(null, null)
            }
            nm.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(title: String, subtitle: String): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val contentPi = PendingIntent.getActivity(
            this,
            0,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val stopIntent = Intent(this, AudioPlaybackService::class.java).apply {
            action = ACTION_STOP_FROM_NOTIF
        }
        val stopPi = PendingIntent.getService(
            this,
            1,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle(title)
            .setContentText(subtitle)
            .setContentIntent(contentPi)
            .addAction(android.R.drawable.ic_media_pause, "Pause / Stop", stopPi)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setSilent(true)
            .setCategory(NotificationCompat.CATEGORY_TRANSPORT)
            .build()
    }

    private fun acquireWakeLock() {
        if (wakeLock == null) {
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AlQuranShoron::RecitationLock")
        }
        if (wakeLock?.isHeld == false) {
            wakeLock?.acquire(2 * 60 * 60 * 1000L)
        }
    }

    private fun releaseWakeLock() {
        try {
            if (wakeLock?.isHeld == true) {
                wakeLock?.release()
            }
        } catch (_: Exception) {
        }
    }
}
"""

PRAYER_ALARM_RECEIVER_KT = """package art.alaminshoron.quran

import android.Manifest
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/**
 * Posts a calm local notification when a scheduled Dhaka prayer time arrives.
 */
class PrayerAlarmReceiver : BroadcastReceiver() {

    companion object {
        const val EXTRA_PRAYER_NAME = "extra_prayer_name"
    }

    override fun onReceive(context: Context, intent: Intent?) {
        val prayerName = intent?.getStringExtra(EXTRA_PRAYER_NAME) ?: "Prayer"

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) return
        }

        val openIntent = Intent(context, MainActivity::class.java).apply {
            putExtra(MainActivity.EXTRA_OPEN_TAB, "prayers")
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pi = PendingIntent.getActivity(
            context,
            prayerName.hashCode(),
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notification = NotificationCompat.Builder(context, MainActivity.PRAYER_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle("Time for $prayerName · Dhaka")
            .setContentText("Tap to open Dhaka Prayer Schedule & Adhan")
            .setContentIntent(pi)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .build()

        try {
            NotificationManagerCompat.from(context).notify(prayerName.hashCode(), notification)
        } catch (_: SecurityException) {
        }
    }
}
"""

PRAYER_SCHEDULER_KT = """package art.alaminshoron.quran

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Fetches and caches Dhaka prayer times (today + tomorrow) from quran.alaminshoron.art/prayers
 * and schedules local AlarmManager alerts so Fajr/Dhuhr never miss across midnight or reboots.
 */
object PrayerScheduler {

    private const val PREFS_NAME = "dhaka_prayer_cache"
    private const val KEY_JSON = "prayers_json"
    private val executor = Executors.newSingleThreadExecutor()

    fun scheduleAsync(context: Context) {
        val appCtx = context.applicationContext
        executor.execute {
            val prefs = appCtx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            var jsonBody: String? = null

            try {
                val conn = URL("${MainActivity.BASE_URL}prayers").openConnection() as HttpURLConnection
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                if (conn.responseCode == 200) {
                    jsonBody = conn.inputStream.bufferedReader().use { it.readText() }
                    prefs.edit().putString(KEY_JSON, jsonBody).apply()
                }
            } catch (_: Exception) {
                // Fall back to last cached schedule when offline
            }

            if (jsonBody.isNullOrBlank()) {
                jsonBody = prefs.getString(KEY_JSON, null)
            }
            if (jsonBody.isNullOrBlank()) return@execute

            try {
                val json = JSONObject(jsonBody)
                val alarmManager = appCtx.getSystemService(Context.ALARM_SERVICE) as AlarmManager
                val nowMs = System.currentTimeMillis()
                scheduleArray(appCtx, alarmManager, json.optJSONArray("today"), 200, nowMs)
                scheduleArray(appCtx, alarmManager, json.optJSONArray("tomorrow"), 300, nowMs)
            } catch (_: Exception) {
            }
        }
    }

    private fun scheduleArray(
        context: Context,
        alarmManager: AlarmManager,
        arr: JSONArray?,
        baseReqCode: Int,
        nowMs: Long
    ) {
        if (arr == null) return
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            val name = item.optString("name", "")
            val atSec = item.optDouble("at", 0.0)
            val triggerMs = (atSec * 1000.0).toLong()
            if (name.isBlank() || triggerMs <= nowMs + 15_000L) continue

            val alarmIntent = Intent(context, PrayerAlarmReceiver::class.java).apply {
                putExtra(PrayerAlarmReceiver.EXTRA_PRAYER_NAME, name)
            }
            val pi = PendingIntent.getBroadcast(
                context,
                baseReqCode + i,
                alarmIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            alarmManager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMs, pi)
        }
    }
}
"""

BOOT_RECEIVER_KT = """package art.alaminshoron.quran

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Restores scheduled Dhaka prayer notifications after phone reboot or app update.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val action = intent?.action ?: return
        if (action == Intent.ACTION_BOOT_COMPLETED || action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            PrayerScheduler.scheduleAsync(context.applicationContext)
        }
    }
}
"""


# ---------------------------------------------------------------------------
# 4. GENERATOR ENGINE
# ---------------------------------------------------------------------------

def write_file(base_dir: Path, rel_path: str, content: str) -> None:
    target = base_dir / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def copy_custom_icons(icons_dir: Path, res_dir: Path) -> int:
    """
    Copies generated Android mipmaps & adaptive icon assets from
    `generate_platform_icons.py` (`icons/android/`) into `app/src/main/res/`.
    Removes the legacy vector `drawable/ic_launcher_foreground.xml` so Android
    uses the real PNG logo without duplicate resource conflicts.
    """
    if not icons_dir.is_dir():
        raise FileNotFoundError(f"Android icons directory not found: {icons_dir}")

    legacy_fg_xml = res_dir / "drawable" / "ic_launcher_foreground.xml"
    if legacy_fg_xml.exists():
        legacy_fg_xml.unlink()

    copied = 0
    for src in icons_dir.rglob("*"):
        if src.is_file():
            rel = src.relative_to(icons_dir)
            dest = res_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            copied += 1
    return copied


def generate_project(out_dir: Path, icons_dir: Path | None = None) -> None:
    pkg_dir = "app/src/main/java/art/alaminshoron/quran"
    files = {
        "settings.gradle.kts": SETTINGS_GRADLE_KTS,
        "build.gradle.kts": ROOT_BUILD_GRADLE_KTS,
        "gradle.properties": GRADLE_PROPERTIES,
        "app/build.gradle.kts": APP_BUILD_GRADLE_KTS,
        "app/proguard-rules.pro": PROGUARD_RULES,
        "app/src/main/AndroidManifest.xml": ANDROID_MANIFEST_XML,
        "app/src/main/res/values/strings.xml": STRINGS_XML,
        "app/src/main/res/values/themes.xml": THEMES_XML,
        "app/src/main/res/layout/activity_main.xml": ACTIVITY_MAIN_XML,
        "app/src/main/res/drawable/ic_launcher_background.xml": IC_LAUNCHER_BACKGROUND_XML,
        "app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml": IC_LAUNCHER_ANYDPI_XML,
        "app/src/main/res/mipmap-anydpi-v26/ic_launcher_round.xml": IC_LAUNCHER_ANYDPI_XML,
        f"{pkg_dir}/MainActivity.kt": MAIN_ACTIVITY_KT,
        f"{pkg_dir}/AudioPlaybackService.kt": AUDIO_PLAYBACK_SERVICE_KT,
        f"{pkg_dir}/PrayerAlarmReceiver.kt": PRAYER_ALARM_RECEIVER_KT,
        f"{pkg_dir}/PrayerScheduler.kt": PRAYER_SCHEDULER_KT,
        f"{pkg_dir}/BootReceiver.kt": BOOT_RECEIVER_KT,
    }

    if icons_dir is None:
        files["app/src/main/res/drawable/ic_launcher_foreground.xml"] = IC_LAUNCHER_FOREGROUND_XML

    for rel_path, content in files.items():
        write_file(out_dir, rel_path, content)

    icon_count = 0
    if icons_dir is not None:
        icon_count = copy_custom_icons(icons_dir, out_dir / "app/src/main/res")

    print(f"[OK] Generated Al-Quran Android project at: {out_dir.resolve()}")
    print(f"     Project files written : {len(files)}")
    if icons_dir is not None:
        print(f"     Custom logo icons     : {icon_count} files copied from {icons_dir.resolve()}")


def try_build_apk(out_dir: Path) -> int:
    gradlew = out_dir / ("gradlew.bat" if os.name == "nt" else "gradlew")
    gradle_bin = str(gradlew) if gradlew.exists() else shutil.which("gradle")
    if not gradle_bin:
        print(
            "[INFO] Gradle not found on PATH. Open the folder in Android Studio "
            "or install Gradle + Android SDK to compile the APK."
        )
        return 1

    print(f"[BUILD] Running: {gradle_bin} assembleDebug")
    try:
        proc = subprocess.run(
            [gradle_bin, "assembleDebug"],
            cwd=str(out_dir),
            check=False,
        )
        if proc.returncode == 0:
            apk = out_dir / "app/build/outputs/apk/debug/app-debug.apk"
            print(f"[OK] APK built successfully: {apk}")
        return proc.returncode
    except Exception as exc:
        print(f"[ERROR] Build failed: {exc}", file=sys.stderr)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the Al-Quran Android app project for quran.alaminshoron.art"
    )
    parser.add_argument(
        "--out",
        default="quran-android-app",
        help="Output directory for the Android Studio / Gradle project (default: ./quran-android-app)",
    )
    parser.add_argument(
        "--icons",
        default=None,
        help="Path to generated icons/android folder to embed your real logo",
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Attempt to run `gradle assembleDebug` immediately after generating files",
    )
    args = parser.parse_args()

    out_dir = Path(args.out).expanduser()
    icons_dir = Path(args.icons).expanduser() if args.icons else None
    try:
        generate_project(out_dir, icons_dir=icons_dir)
    except Exception as exc:
        print(f"[ERROR] Could not generate project: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.build:
        sys.exit(try_build_apk(out_dir))
    else:
        print("\nNext steps:")
        print(f"  1. Open `{out_dir}` in Android Studio (or run `cd {out_dir} && gradle assembleDebug`)")
        print("  2. Build Signed Release APK -> rename to Al-Quran-Shoron.apk")


if __name__ == "__main__":
    main()