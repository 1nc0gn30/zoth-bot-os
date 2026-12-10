package tech.nullai.zothbotos;

import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Parcelable;
import android.provider.OpenableColumns;
import android.text.TextUtils;
import android.util.Base64;
import android.webkit.MimeTypeMap;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * Handles Android ACTION_SEND / ACTION_SEND_MULTIPLE share intents containing
 * images, screenshots, videos, audio, or PDFs by uploading them directly to
 * Zoth Bot OS /api/uploads and returning structured attachment JSON for the composer.
 */
public final class ShareMediaUploader {

    private static final int MAX_FILES = 6;
    private static final int MAX_FILE_BYTES = 18 * 1024 * 1024; // Keep under 25MB base64 limit

    public interface Callback {
        void onComplete(@NonNull String payloadJson, @Nullable String errorMessage);
    }

    private ShareMediaUploader() {
    }

    @NonNull
    public static List<Uri> extractSharedUris(@Nullable Intent intent) {
        List<Uri> out = new ArrayList<>();
        if (intent == null) {
            return out;
        }
        String action = intent.getAction();
        if (Intent.ACTION_SEND.equals(action)) {
            Uri single = getParcelableExtraCompat(intent, Intent.EXTRA_STREAM, Uri.class);
            if (single != null) {
                out.add(single);
            }
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            List<Uri> multi = getParcelableArrayListExtraCompat(intent, Intent.EXTRA_STREAM, Uri.class);
            if (multi != null) {
                for (Uri u : multi) {
                    if (u != null && out.size() < MAX_FILES) {
                        out.add(u);
                    }
                }
            }
        }
        return out;
    }

    public static void uploadSharedMediaAsync(
            @NonNull Context context,
            @NonNull String serverUrl,
            @Nullable String authToken,
            @NonNull List<Uri> uris,
            @Nullable String sharedTitle,
            @Nullable String sharedText,
            @NonNull Callback callback) {

        final Context appCtx = context.getApplicationContext();
        final String base = AppPreferences.normalizeServerUrl(serverUrl);
        final List<Uri> copy = new ArrayList<>(uris);

        new Thread(() -> {
            JSONArray uploaded = new JSONArray();
            String lastError = null;

            for (Uri uri : copy) {
                try {
                    JSONObject item = uploadSingleUri(appCtx, base, authToken, uri);
                    if (item != null) {
                        uploaded.put(item);
                    }
                } catch (Exception ex) {
                    lastError = ex.getMessage();
                }
            }

            JSONObject payload = new JSONObject();
            try {
                payload.put("title", sharedTitle != null ? sharedTitle : "");
                payload.put("text", sharedText != null ? sharedText : "");
                payload.put("files", uploaded);
                if (lastError != null && uploaded.length() == 0) {
                    payload.put("error", lastError);
                }
            } catch (Exception ignored) {
            }

            callback.onComplete(payload.toString(), uploaded.length() == 0 ? lastError : null);
        }, "zoth-share-upload").start();
    }

    @Nullable
    private static JSONObject uploadSingleUri(
            @NonNull Context context,
            @NonNull String serverBase,
            @Nullable String authToken,
            @NonNull Uri uri) throws IOException {

        ContentResolver resolver = context.getContentResolver();
        String mime = resolver.getType(uri);
        String displayName = resolveDisplayName(resolver, uri, mime);

        byte[] data = readBoundedBytes(resolver, uri, MAX_FILE_BYTES);
        if (data.length == 0) {
            throw new IOException("Shared file is empty");
        }

        String b64 = Base64.encodeToString(data, Base64.NO_WRAP);
        JSONObject reqBody = new JSONObject();
        try {
            reqBody.put("filename", displayName);
            reqBody.put("data_base64", b64);
        } catch (Exception ex) {
            throw new IOException("Failed to serialize upload", ex);
        }

        HttpURLConnection conn = null;
        try {
            URL url = new URL(serverBase + "/api/uploads");
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setConnectTimeout(15000);
            conn.setReadTimeout(30000);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            if (!TextUtils.isEmpty(authToken)) {
                conn.setRequestProperty("Authorization", "Bearer " + authToken);
                conn.setRequestProperty("X-Zoth-Token", authToken);
            }

            byte[] payloadBytes = reqBody.toString().getBytes(StandardCharsets.UTF_8);
            conn.setFixedLengthStreamingMode(payloadBytes.length);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(payloadBytes);
                out.flush();
            }

            int code = conn.getResponseCode();
            InputStream respStream = (code >= 200 && code < 300) ? conn.getInputStream() : conn.getErrorStream();
            String respBody = readStreamToString(respStream);
            if (code < 200 || code >= 300) {
                throw new IOException("Upload HTTP " + code + (respBody.isEmpty() ? "" : ": " + respBody));
            }

            JSONObject resp = new JSONObject(respBody);
            if (!resp.optBoolean("ok", false)) {
                throw new IOException(resp.optString("error", "Upload rejected"));
            }

            JSONObject attachment = new JSONObject();
            attachment.put("name", displayName);
            attachment.put("filename", resp.optString("filename", displayName));
            attachment.put("path", resp.optString("path", ""));
            attachment.put("url", resp.optString("url", ""));
            attachment.put("size", resp.optLong("size", data.length));
            attachment.put("mime", mime != null ? mime : "application/octet-stream");
            return attachment;
        } catch (IOException ioEx) {
            throw ioEx;
        } catch (Exception ex) {
            throw new IOException("Invalid upload response: " + ex.getMessage(), ex);
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    @NonNull
    private static String resolveDisplayName(
            @NonNull ContentResolver resolver,
            @NonNull Uri uri,
            @Nullable String mime) {
        String name = null;
        try (Cursor cursor = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    name = cursor.getString(idx);
                }
            }
        } catch (Exception ignored) {
        }
        if (TextUtils.isEmpty(name)) {
            String ext = null;
            if (!TextUtils.isEmpty(mime)) {
                ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(mime);
            }
            name = "shared_" + System.currentTimeMillis() + (ext != null ? "." + ext : ".bin");
        }
        return AppPreferences.sanitizeFilename(name, "shared_media.bin");
    }

    @NonNull
    private static byte[] readBoundedBytes(
            @NonNull ContentResolver resolver,
            @NonNull Uri uri,
            int maxBytes) throws IOException {
        try (InputStream in = resolver.openInputStream(uri);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            if (in == null) {
                throw new IOException("Cannot open shared content URI");
            }
            byte[] buf = new byte[16384];
            int total = 0;
            int read;
            while ((read = in.read(buf)) != -1) {
                total += read;
                if (total > maxBytes) {
                    throw new IOException("Shared file exceeds 18 MB limit");
                }
                out.write(buf, 0, read);
            }
            return out.toByteArray();
        }
    }

    @NonNull
    private static String readStreamToString(@Nullable InputStream in) {
        if (in == null) return "";
        StringBuilder sb = new StringBuilder();
        try (BufferedReader br = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = br.readLine()) != null) {
                sb.append(line);
            }
        } catch (Exception ignored) {
        }
        return sb.toString();
    }

    @SuppressWarnings("deprecation")
    @Nullable
    private static <T extends Parcelable> T getParcelableExtraCompat(@NonNull Intent intent, @NonNull String key, @NonNull Class<T> clazz) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return intent.getParcelableExtra(key, clazz);
        }
        return intent.getParcelableExtra(key);
    }

    @SuppressWarnings("deprecation")
    @Nullable
    private static <T extends Parcelable> ArrayList<T> getParcelableArrayListExtraCompat(@NonNull Intent intent, @NonNull String key, @NonNull Class<T> clazz) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return intent.getParcelableArrayListExtra(key, clazz);
        }
        return intent.getParcelableArrayListExtra(key);
    }
}
