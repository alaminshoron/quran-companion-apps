# Preserve JS bridge methods exposed to quran.alaminshoron.art WebView
-keepclassmembers class art.alaminshoron.quran.MainActivity$AndroidBridge {
    @android.webkit.JavascriptInterface <methods>;
}
