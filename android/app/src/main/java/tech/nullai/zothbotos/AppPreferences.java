package tech.nullai.zothbotos;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;
import android.text.TextUtils;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Typed preferences and pure validation helpers for Zoth Bot OS Android shell.
 * Backward-compatible with v1.0.0–v1.7.0 keys (server_url, auth_token).
 */
public final class AppPreferences {

    public static final String PREFS_NAME = "zoth_bot_os_prefs";
    public static final String KEY_SERVER_URL = "server_url";
    public static final String KEY_AUTH_TOKEN = "auth_token";
    public static final String KEY_SAVED_SERVERS = "saved_servers_json";
    public static final String KEY_HAPTICS_ENABLED = "haptics_enabled";
    public static final String KEY_KEEP_SCREEN_ON = "keep_screen_on";
    public static final String KEY_TTS_RATE = "tts_rate";
    public static final String KEY_AUTO_READ_REPLIES = "auto_read_replies";
    public static final String KEY_BG_NOTIFICATIONS = "bg_notifications_enabled";
    public static final String KEY_PULL_TO_REFRESH = "pull_to_refresh_enabled";
    public static final String KEY_APP_LOCK = "app_lock_enabled";
    public static final String KEY_HIDE_FLOATING_CHROME = "hide_floating_chrome";
    public static final String KEY_VOLUME_KEY_VOICE = "volume_key_voice";
    public static final String KEY_TEXT_ZOOM = "text_zoom_pct";
    public static final String KEY_LAST_ERROR = "last_error_summary";
    public static final String KEY_LAST_CONNECTED_MS = "last_connected_ms";
    public static final String KEY_OFFLINE_DRAFTS = "offline_draft_queue_json";
    public static final String KEY_OFFLINE_SNAPSHOT_META = "offline_snapshot_meta";
    public static final String KEY_OFFLINE_SNAPSHOT_BODY = "offline_snapshot_body";
    public static final String KEY_WIDGET_STATUS = "widget_status_line";

    public static final String DEFAULT_SERVER_URL = "https://zothos.tailb0828c.ts.net:8190";
    public static final String LOCAL_ADB_URL = "http://127.0.0.1:8190";
    public static final int MAX_SAVED_SERVERS = 5;
    public static final int MAX_OFFLINE_DRAFTS = 10;

    private final SharedPreferences prefs;

    public AppPreferences(@NonNull Context context) {
        this.prefs = context.getApplicationContext().getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    @NonNull
    public String getServerUrl() {
        String saved = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL);
        return normalizeServerUrl(saved);
    }

    public void setServerUrl(@Nullable String url) {
        String normalized = normalizeServerUrl(url);
        prefs.edit().putString(KEY_SERVER_URL, normalized).apply();
        rememberServerUrl(normalized);
    }

    @NonNull
    public String getAuthToken() {
        String saved = prefs.getString(KEY_AUTH_TOKEN, "");
        return saved != null ? saved.trim() : "";
    }

    public void setAuthToken(@Nullable String token) {
        String clean = token != null ? token.trim() : "";
        prefs.edit().putString(KEY_AUTH_TOKEN, clean).apply();
    }

    public void resetServerDefaults() {
        prefs.edit()
                .putString(KEY_SERVER_URL, DEFAULT_SERVER_URL)
                .remove(KEY_AUTH_TOKEN)
                .apply();
    }

    public boolean isHapticsEnabled() {
        return prefs.getBoolean(KEY_HAPTICS_ENABLED, true);
    }

    public void setHapticsEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_HAPTICS_ENABLED, enabled).apply();
    }

    public boolean isKeepScreenOnEnabled() {
        return prefs.getBoolean(KEY_KEEP_SCREEN_ON, true);
    }

    public void setKeepScreenOnEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_KEEP_SCREEN_ON, enabled).apply();
    }

    public float getTtsRate() {
        return normalizeTtsRate(prefs.getFloat(KEY_TTS_RATE, 1.05f));
    }

    public void setTtsRate(float rate) {
        prefs.edit().putFloat(KEY_TTS_RATE, normalizeTtsRate(rate)).apply();
    }

    public boolean isAutoReadRepliesEnabled() {
        return prefs.getBoolean(KEY_AUTO_READ_REPLIES, false);
    }

    public void setAutoReadRepliesEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_AUTO_READ_REPLIES, enabled).apply();
    }

    public boolean isBgNotificationsEnabled() {
        return prefs.getBoolean(KEY_BG_NOTIFICATIONS, true);
    }

    public void setBgNotificationsEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_BG_NOTIFICATIONS, enabled).apply();
    }

    public boolean isPullToRefreshEnabled() {
        return prefs.getBoolean(KEY_PULL_TO_REFRESH, true);
    }

    public void setPullToRefreshEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_PULL_TO_REFRESH, enabled).apply();
    }

    public boolean isAppLockEnabled() {
        return prefs.getBoolean(KEY_APP_LOCK, false);
    }

    public void setAppLockEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_APP_LOCK, enabled).apply();
    }

    public boolean isHideFloatingChromeEnabled() {
        return prefs.getBoolean(KEY_HIDE_FLOATING_CHROME, false);
    }

    public void setHideFloatingChromeEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_HIDE_FLOATING_CHROME, enabled).apply();
    }

    public boolean isVolumeKeyVoiceEnabled() {
        return prefs.getBoolean(KEY_VOLUME_KEY_VOICE, false);
    }

    public void setVolumeKeyVoiceEnabled(boolean enabled) {
        prefs.edit().putBoolean(KEY_VOLUME_KEY_VOICE, enabled).apply();
    }

    @NonNull
    public String getOfflineSnapshotMeta() {
        String s = prefs.getString(KEY_OFFLINE_SNAPSHOT_META, "");
        return s != null ? s : "";
    }

    @NonNull
    public String getOfflineSnapshotBody() {
        String s = prefs.getString(KEY_OFFLINE_SNAPSHOT_BODY, "");
        return s != null ? s : "";
    }

    public void saveOfflineSnapshot(@Nullable String meta, @Nullable String body) {
        String cleanMeta = formatOfflineSnapshotMeta(meta);
        String cleanBody = formatOfflineSnapshotBody(body);
        prefs.edit()
                .putString(KEY_OFFLINE_SNAPSHOT_META, cleanMeta)
                .putString(KEY_OFFLINE_SNAPSHOT_BODY, cleanBody)
                .apply();
    }

    public int getTextZoom() {
        return normalizeTextZoom(prefs.getInt(KEY_TEXT_ZOOM, 100));
    }

    public void setTextZoom(int percent) {
        prefs.edit().putInt(KEY_TEXT_ZOOM, normalizeTextZoom(percent)).apply();
    }

    @NonNull
    public String getLastError() {
        String s = prefs.getString(KEY_LAST_ERROR, "");
        return s != null ? s : "";
    }

    public void setLastError(@Nullable String error) {
        prefs.edit().putString(KEY_LAST_ERROR, error != null ? error : "").apply();
    }

    public long getLastConnectedMs() {
        return prefs.getLong(KEY_LAST_CONNECTED_MS, 0L);
    }

    public void markConnectedNow() {
        prefs.edit()
                .putLong(KEY_LAST_CONNECTED_MS, System.currentTimeMillis())
                .putString(KEY_LAST_ERROR, "")
                .apply();
    }

    @NonNull
    public String getWidgetStatusLine() {
        return formatWidgetStatus(prefs.getString(KEY_WIDGET_STATUS, "v2.1.0 · READY"));
    }

    public void setWidgetStatusLine(@Nullable String status) {
        prefs.edit().putString(KEY_WIDGET_STATUS, formatWidgetStatus(status)).apply();
    }

    @NonNull
    public List<String> getOfflineDrafts() {
        List<String> out = new ArrayList<>();
        String raw = prefs.getString(KEY_OFFLINE_DRAFTS, "");
        if (!TextUtils.isEmpty(raw)) {
            try {
                JSONArray arr = new JSONArray(raw);
                for (int i = 0; i < arr.length(); i++) {
                    String item = arr.optString(i, "").trim();
                    if (!item.isEmpty()) {
                        out.add(item);
                    }
                }
            } catch (JSONException ignored) {
            }
        }
        return out;
    }

    public int enqueueOfflineDraft(@Nullable String text) {
        String clean = text != null ? text.trim() : "";
        if (clean.isEmpty()) {
            return getOfflineDrafts().size();
        }
        List<String> list = getOfflineDrafts();
        if (list.size() >= MAX_OFFLINE_DRAFTS) {
            list.remove(0);
        }
        list.add(clean);
        JSONArray arr = new JSONArray();
        for (String item : list) {
            arr.put(item);
        }
        prefs.edit().putString(KEY_OFFLINE_DRAFTS, arr.toString()).apply();
        return list.size();
    }

    @NonNull
    public String consumeOfflineDraftsJson() {
        List<String> list = getOfflineDrafts();
        if (list.isEmpty()) {
            return "[]";
        }
        JSONArray arr = new JSONArray();
        for (String item : list) {
            arr.put(item);
        }
        prefs.edit().remove(KEY_OFFLINE_DRAFTS).apply();
        return arr.toString();
    }

    @NonNull
    public List<String> getSavedServers() {
        List<String> out = new ArrayList<>();
        String raw = prefs.getString(KEY_SAVED_SERVERS, "");
        if (!TextUtils.isEmpty(raw)) {
            try {
                JSONArray arr = new JSONArray(raw);
                for (int i = 0; i < arr.length(); i++) {
                    String item = arr.optString(i, "").trim();
                    if (!item.isEmpty() && !out.contains(item)) {
                        out.add(item);
                    }
                }
            } catch (JSONException ignored) {
            }
        }
        if (!out.contains(DEFAULT_SERVER_URL)) {
            out.add(0, DEFAULT_SERVER_URL);
        }
        if (!out.contains(LOCAL_ADB_URL)) {
            out.add(LOCAL_ADB_URL);
        }
        return out;
    }

    public void rememberServerUrl(@NonNull String normalizedUrl) {
        List<String> current = new ArrayList<>();
        current.add(normalizedUrl);
        for (String existing : getSavedServers()) {
            if (!existing.equalsIgnoreCase(normalizedUrl) && current.size() < MAX_SAVED_SERVERS) {
                current.add(existing);
            }
        }
        JSONArray arr = new JSONArray();
        for (String u : current) {
            arr.put(u);
        }
        prefs.edit().putString(KEY_SAVED_SERVERS, arr.toString()).apply();
    }

    public boolean setPreferenceByKey(@Nullable String key, @Nullable String value) {
        if (key == null) return false;
        boolean boolVal = "true".equalsIgnoreCase(value) || "1".equals(value);
        switch (key) {
            case KEY_HAPTICS_ENABLED:
                setHapticsEnabled(boolVal);
                return true;
            case KEY_KEEP_SCREEN_ON:
                setKeepScreenOnEnabled(boolVal);
                return true;
            case KEY_AUTO_READ_REPLIES:
                setAutoReadRepliesEnabled(boolVal);
                return true;
            case KEY_BG_NOTIFICATIONS:
                setBgNotificationsEnabled(boolVal);
                return true;
            case KEY_PULL_TO_REFRESH:
                setPullToRefreshEnabled(boolVal);
                return true;
            case KEY_APP_LOCK:
                setAppLockEnabled(boolVal);
                return true;
            case KEY_HIDE_FLOATING_CHROME:
                setHideFloatingChromeEnabled(boolVal);
                return true;
            case KEY_VOLUME_KEY_VOICE:
                setVolumeKeyVoiceEnabled(boolVal);
                return true;
            case KEY_TEXT_ZOOM:
                try {
                    if (value != null) {
                        setTextZoom(Integer.parseInt(value));
                        return true;
                    }
                } catch (NumberFormatException ignored) {
                }
                return false;
            case KEY_TTS_RATE:
                try {
                    if (value != null) {
                        setTtsRate(Float.parseFloat(value));
                        return true;
                    }
                } catch (NumberFormatException ignored) {
                }
                return false;
            default:
                return false;
        }
    }

    @NonNull
    public String toJsonString() {
        JSONObject obj = new JSONObject();
        try {
            obj.put("server_url", getServerUrl());
            obj.put("has_auth_token", !getAuthToken().isEmpty());
            obj.put(KEY_HAPTICS_ENABLED, isHapticsEnabled());
            obj.put(KEY_KEEP_SCREEN_ON, isKeepScreenOnEnabled());
            obj.put(KEY_TTS_RATE, Math.round(getTtsRate() * 100.0) / 100.0);
            obj.put(KEY_AUTO_READ_REPLIES, isAutoReadRepliesEnabled());
            obj.put(KEY_BG_NOTIFICATIONS, isBgNotificationsEnabled());
            obj.put(KEY_PULL_TO_REFRESH, isPullToRefreshEnabled());
            obj.put(KEY_APP_LOCK, isAppLockEnabled());
            obj.put(KEY_HIDE_FLOATING_CHROME, isHideFloatingChromeEnabled());
            obj.put(KEY_VOLUME_KEY_VOICE, isVolumeKeyVoiceEnabled());
            obj.put(KEY_TEXT_ZOOM, getTextZoom());
            obj.put("has_offline_snapshot", !getOfflineSnapshotBody().isEmpty());
            obj.put(KEY_LAST_CONNECTED_MS, getLastConnectedMs());
            obj.put(KEY_LAST_ERROR, getLastError());
        } catch (JSONException ignored) {
        }
        return obj.toString();
    }

    // ------------------------------------------------------------------------
    // Pure static utilities (covered by JVM JUnit tests)
    // ------------------------------------------------------------------------

    @NonNull
    public static String normalizeServerUrl(@Nullable String raw) {
        if (raw == null) {
            return DEFAULT_SERVER_URL;
        }
        String trimmed = raw.trim();
        if (trimmed.isEmpty()) {
            return DEFAULT_SERVER_URL;
        }
        if (!trimmed.startsWith("http://") && !trimmed.startsWith("https://")) {
            trimmed = "https://" + trimmed;
        }
        while (trimmed.endsWith("/") && trimmed.length() > "https://".length()) {
            trimmed = trimmed.substring(0, trimmed.length() - 1);
        }
        return trimmed;
    }

    public static float normalizeTtsRate(float rate) {
        if (Float.isNaN(rate) || Float.isInfinite(rate)) {
            return 1.05f;
        }
        if (rate < 0.6f) return 0.6f;
        if (rate > 2.0f) return 2.0f;
        return Math.round(rate * 20f) / 20f;
    }

    public static boolean isSameOrLocalHostName(@Nullable String targetHost, @Nullable String configuredHost) {
        if (targetHost == null || targetHost.trim().isEmpty()) {
            return true;
        }
        String cleanTarget = targetHost.trim().toLowerCase(Locale.US);
        if (configuredHost != null && cleanTarget.equals(configuredHost.trim().toLowerCase(Locale.US))) {
            return true;
        }
        return cleanTarget.equals("localhost")
                || cleanTarget.equals("127.0.0.1")
                || cleanTarget.endsWith(".ts.net")
                || cleanTarget.startsWith("100.")
                || cleanTarget.startsWith("192.168.")
                || cleanTarget.startsWith("10.");
    }

    public static boolean isSameOrLocalHost(@Nullable Uri target, @Nullable String configuredUrl) {
        if (target == null) return true;
        String configuredHost = null;
        if (configuredUrl != null) {
            Uri parsed = Uri.parse(configuredUrl);
            configuredHost = parsed.getHost();
        }
        return isSameOrLocalHostName(target.getHost(), configuredHost);
    }

    public static boolean isSameOrigin(@Nullable Uri target, @Nullable String configuredUrl) {
        if (target == null || configuredUrl == null || configuredUrl.trim().isEmpty()) {
            return false;
        }
        Uri base = Uri.parse(configuredUrl.trim());
        String s1 = target.getScheme();
        String s2 = base.getScheme();
        String h1 = target.getHost();
        String h2 = base.getHost();
        if (s1 == null || s2 == null || h1 == null || h2 == null) {
            return false;
        }
        if (!s1.equalsIgnoreCase(s2) || !h1.equalsIgnoreCase(h2)) {
            return false;
        }
        int p1 = target.getPort() > 0 ? target.getPort() : ("https".equalsIgnoreCase(s1) ? 443 : 80);
        int p2 = base.getPort() > 0 ? base.getPort() : ("https".equalsIgnoreCase(s2) ? 443 : 80);
        return p1 == p2;
    }

    public static boolean isTrustedTailnetUpdateOrigin(@Nullable Uri target, @Nullable String configuredUrl) {
        if (isSameOrigin(target, configuredUrl)) {
            return true;
        }
        if (target == null || configuredUrl == null) return false;
        Uri base = Uri.parse(configuredUrl.trim());
        return "https".equalsIgnoreCase(target.getScheme())
                && target.getHost() != null
                && base.getHost() != null
                && target.getHost().equalsIgnoreCase(base.getHost())
                && target.getPort() == 8888;
    }

    @NonNull
    public static String sanitizeFilename(@Nullable String rawName, @NonNull String fallback) {
        if (rawName == null) {
            return fallback;
        }
        String clean = rawName.trim()
                .replace('\\', '_')
                .replace('/', '_')
                .replaceAll("[^a-zA-Z0-9._-]", "_");
        while (clean.contains("..")) {
            clean = clean.replace("..", "_");
        }
        while (clean.startsWith(".") || clean.startsWith("_")) {
            clean = clean.substring(1);
        }
        if (clean.isEmpty()) {
            return fallback;
        }
        if (clean.length() > 96) {
            clean = clean.substring(0, 96);
        }
        return clean;
    }

    @NonNull
    public static String escapeJsString(@Nullable String raw) {
        if (raw == null) return "";
        return raw.replace("\\", "\\\\")
                .replace("'", "\\'")
                .replace("\"", "\\\"")
                .replace("\r", "")
                .replace("\n", "\\n")
                .replace("\u2028", "\\u2028")
                .replace("\u2029", "\\u2029");
    }

    public static boolean isValidApkDownload(long sizeBytes, @Nullable String expectedShaPrefix, @Nullable String actualShaHex) {
        if (sizeBytes < 100_000L) {
            return false;
        }
        if (expectedShaPrefix != null && !expectedShaPrefix.trim().isEmpty()) {
            if (actualShaHex == null) return false;
            return actualShaHex.toLowerCase(Locale.US).startsWith(expectedShaPrefix.trim().toLowerCase(Locale.US));
        }
        return true;
    }

    /**
     * Normalizes Android SpeechRecognizer rmsdB (typically -2dB..10dB) into 0.0..1.0.
     */
    public static float normalizeRmsDb(float rmsdB) {
        if (Float.isNaN(rmsdB) || Float.isInfinite(rmsdB)) {
            return 0f;
        }
        float clamped = Math.max(-2f, Math.min(10f, rmsdB));
        return Math.round(((clamped + 2f) / 12f) * 100f) / 100f;
    }

    @NonNull
    public static String formatWidgetStatus(@Nullable String raw) {
        if (raw == null) return "v2.1.0 · READY";
        String clean = raw.trim().replaceAll("\\s+", " ");
        if (clean.isEmpty()) return "v2.1.0 · READY";
        if (clean.length() > 26) {
            clean = clean.substring(0, 25) + "…";
        }
        return clean.toUpperCase(Locale.US);
    }

    @NonNull
    public static String formatOfflineSnapshotMeta(@Nullable String raw) {
        if (raw == null) return "";
        String clean = raw.trim().replaceAll("\\s+", " ");
        if (clean.length() > 140) {
            clean = clean.substring(0, 139) + "…";
        }
        return clean;
    }

    @NonNull
    public static String formatOfflineSnapshotBody(@Nullable String raw) {
        if (raw == null) return "";
        String clean = raw.replace("\r\n", "\n").trim();
        if (clean.length() > 2200) {
            clean = clean.substring(0, 2197) + "…";
        }
        return clean;
    }

    public static int normalizeTextZoom(int pct) {
        int clamped = Math.max(85, Math.min(130, pct));
        return Math.round(clamped / 5f) * 5;
    }

    @NonNull
    public static String formatProcessTextPrompt(@Nullable String selectedText) {
        if (selectedText == null) return "";
        String clean = selectedText.trim();
        if (clean.isEmpty()) return "";
        if (clean.length() > 2400) {
            clean = clean.substring(0, 2397) + "…";
        }
        String quoted = clean.replace("\r\n", "\n").replace("\n", "\n> ");
        return "Analyze or help with this selected text:\n\n> " + quoted;
    }

    @NonNull
    public static String formatDiagnosticsReport(
            @NonNull String appVersion,
            int versionCode,
            @NonNull String androidRelease,
            int sdkInt,
            @NonNull String webViewVersion,
            @NonNull String serverUrl,
            boolean vpnActive,
            @NonNull String transport,
            @Nullable String lastError) {
        StringBuilder sb = new StringBuilder();
        sb.append("Zoth Bot OS Android Diagnostics\n");
        sb.append("App: v").append(appVersion).append(" (code ").append(versionCode).append(")\n");
        sb.append("Android: ").append(androidRelease).append(" (API ").append(sdkInt).append(")\n");
        sb.append("WebView: ").append(webViewVersion).append("\n");
        sb.append("Server: ").append(normalizeServerUrl(serverUrl)).append("\n");
        sb.append("Network: ").append(transport).append(" · Tailscale VPN: ").append(vpnActive ? "ACTIVE" : "OFF");
        if (lastError != null && !lastError.trim().isEmpty()) {
            sb.append("\nLast Error: ").append(lastError.trim());
        }
        return sb.toString();
    }
}
