package art.alaminshoron.quran

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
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
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.abs

/**
 * MainActivity for Al-Quran (https://quran.alaminshoron.art/)
 *
 * Bridges the redesigned web studio with native Android capabilities:
 *  - Dynamic Studio Dark / Gallery Light / Warm Sepia system bar theming
 *  - Real-time magnetometer/rotation-vector Qibla compass rotation
 *  - Foreground playback service so Surah recitation & Adhan keep playing when screen sleeps
 *  - Local Dhaka prayer notification scheduling from /prayers
 *  - Offline cache fallback and intuitive Android back-button navigation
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
    private val ioExecutor = Executors.newSingleThreadExecutor()

    private val requestNotificationPerm =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                scheduleDhakaPrayerNotifications()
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
        stopAudioService()
        ioExecutor.shutdownNow()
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
        // Only enable pull-to-refresh when WebView is scrolled to the very top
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
        settings.userAgentString = "${settings.userAgentString} AlQuranShoronApp/2.0"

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
                // Open external links (portfolio, WhatsApp, etc.) in external browser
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

    /**
     * Injects lightweight, non-invasive hooks into quran.alaminshoron.art:
     *  1. Syncs Studio Dark / Gallery Light / Warm Sepia system bars whenever data-theme changes.
     *  2. Starts/stops Android foreground playback service whenever any <audio> plays/stops.
     *  3. Registers a live compass handler so the Qibla needle rotates with the phone's sensor.
     */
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

              // Live Hardware Qibla Compass Handler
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
     * Smart Back Navigation:
     *  1. Close Tafsir or Quick-Jump modals if open.
     *  2. If on Mushaf/Prayers/Names/Learn tab, return to the Read tab.
     *  3. Otherwise require a double-back tap to exit cleanly.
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

    // ---------- Hardware Qibla Compass Sensor ----------
    override fun onSensorChanged(event: SensorEvent?) {
        if (event == null || event.sensor.type != Sensor.TYPE_ROTATION_VECTOR) return
        val rotMatrix = FloatArray(9)
        val orientation = FloatArray(3)
        SensorManager.getRotationMatrixFromVector(rotMatrix, event.values)
        SensorManager.getOrientation(rotMatrix, orientation)

        val rawDeg = ((Math.toDegrees(orientation[0].toDouble()) + 360.0) % 360.0).toFloat()
        // Smooth circular interpolation to avoid needle jitter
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

    // ---------- System Bar Theme Sync ----------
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

    // ---------- Background Audio Foreground Service Control ----------
    private fun startAudioService(title: String, subtitle: String) {
        val intent = Intent(this, AudioPlaybackService::class.java).apply {
            action = AudioPlaybackService.ACTION_START
            putExtra(AudioPlaybackService.EXTRA_TITLE, title)
            putExtra(AudioPlaybackService.EXTRA_SUBTITLE, subtitle)
        }
        try {
            ContextCompat.startForegroundService(this, intent)
        } catch (_: Exception) {
            // Gracefully ignore if OS blocks background foreground-service start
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

    // ---------- Dhaka Prayer Notification Scheduler (/prayers) ----------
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
                scheduleDhakaPrayerNotifications()
            } else {
                requestNotificationPerm.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        } else {
            scheduleDhakaPrayerNotifications()
        }
    }

    private fun scheduleDhakaPrayerNotifications() {
        ioExecutor.execute {
            try {
                val conn = URL("${BASE_URL}prayers").openConnection() as HttpURLConnection
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                if (conn.responseCode != 200) return@execute
                val body = conn.inputStream.bufferedReader().use { it.readText() }
                val json = JSONObject(body)
                val todayArr = json.optJSONArray("today") ?: return@execute
                val nowMs = System.currentTimeMillis()
                val alarmManager = getSystemService(Context.ALARM_SERVICE) as AlarmManager

                for (i in 0 until todayArr.length()) {
                    val item = todayArr.optJSONObject(i) ?: continue
                    val name = item.optString("name", "")
                    val atSec = item.optDouble("at", 0.0)
                    val triggerMs = (atSec * 1000.0).toLong()
                    if (name.isBlank() || triggerMs <= nowMs + 15_000L) continue

                    val alarmIntent = Intent(this, PrayerAlarmReceiver::class.java).apply {
                        putExtra(PrayerAlarmReceiver.EXTRA_PRAYER_NAME, name)
                    }
                    val pi = PendingIntent.getBroadcast(
                        this,
                        200 + i,
                        alarmIntent,
                        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                    )
                    alarmManager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMs, pi)
                }
            } catch (_: Exception) {
                // Silent fallback if offline at startup
            }
        }
    }

    // ---------- JavaScript <-> Android Bridge ----------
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
