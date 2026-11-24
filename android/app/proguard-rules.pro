# Keep JS bridge methods if minification is ever enabled
-keepclassmembers class tech.nullai.zothbotos.MainActivity$ZothNativeBridge {
    @android.webkit.JavascriptInterface <methods>;
}
