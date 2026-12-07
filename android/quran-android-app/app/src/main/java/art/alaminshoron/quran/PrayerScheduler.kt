package art.alaminshoron.quran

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
