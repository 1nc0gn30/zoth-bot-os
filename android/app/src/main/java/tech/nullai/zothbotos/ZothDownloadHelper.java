package tech.nullai.zothbotos;

import android.app.DownloadManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.text.TextUtils;
import android.webkit.URLUtil;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/**
 * Reliable native download and text/Markdown export helper for Android WebView.
 * Saves exported transcripts/briefings into Downloads/ZothBotOS via MediaStore (API 29+)
 * and delegates HTTP/HTTPS file downloads to DownloadManager with auth headers.
 */
public final class ZothDownloadHelper {

    public static final class SaveResult {
        public final boolean ok;
        public final String filename;
        public final String displayPath;
        public final String error;

        public SaveResult(boolean ok, String filename, String displayPath, String error) {
            this.ok = ok;
            this.filename = filename;
            this.displayPath = displayPath;
            this.error = error;
        }
    }

    private ZothDownloadHelper() {
    }

    @NonNull
    public static SaveResult saveTextFile(
            @NonNull Context context,
            @Nullable String rawFilename,
            @Nullable String content,
            @Nullable String mimeType) {
        String filename = AppPreferences.sanitizeFilename(rawFilename, "zoth-bot-export.md");
        String safeMime = TextUtils.isEmpty(mimeType) ? "text/markdown" : mimeType.trim();
        byte[] bytes = (content != null ? content : "").getBytes(StandardCharsets.UTF_8);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            try {
                ContentResolver resolver = context.getContentResolver();
                ContentValues values = new ContentValues();
                values.put(MediaStore.Downloads.DISPLAY_NAME, filename);
                values.put(MediaStore.Downloads.MIME_TYPE, safeMime);
                values.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/ZothBotOS");
                values.put(MediaStore.Downloads.IS_PENDING, 1);

                Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                if (uri != null) {
                    try (OutputStream out = resolver.openOutputStream(uri)) {
                        if (out == null) {
                            throw new IOException("Unable to open MediaStore stream");
                        }
                        out.write(bytes);
                        out.flush();
                    }
                    values.clear();
                    values.put(MediaStore.Downloads.IS_PENDING, 0);
                    resolver.update(uri, values, null, null);
                    return new SaveResult(true, filename, "Downloads/ZothBotOS/" + filename, null);
                }
            } catch (Exception ignored) {
                // Fall through to app-scoped Downloads directory
            }
        }

        try {
            File baseDir = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            if (baseDir == null) {
                baseDir = new File(context.getCacheDir(), "exports");
            }
            File outDir = new File(baseDir, "ZothBotOS");
            if (!outDir.exists() && !outDir.mkdirs()) {
                return new SaveResult(false, filename, null, "Unable to create export folder");
            }
            File dest = new File(outDir, filename);
            try (FileOutputStream fos = new FileOutputStream(dest)) {
                fos.write(bytes);
                fos.flush();
            }
            return new SaveResult(true, filename, dest.getAbsolutePath(), null);
        } catch (Exception ex) {
            return new SaveResult(false, filename, null, ex.getMessage());
        }
    }

    public static boolean enqueueHttpDownload(
            @NonNull Context context,
            @NonNull String url,
            @Nullable String contentDisposition,
            @Nullable String mimeType,
            @Nullable String authToken) {
        return enqueueHttpDownload(context, url, contentDisposition, mimeType, authToken, null);
    }

    public static boolean enqueueHttpDownload(
            @NonNull Context context,
            @NonNull String url,
            @Nullable String contentDisposition,
            @Nullable String mimeType,
            @Nullable String authToken,
            @Nullable String configuredServerUrl) {
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            return false;
        }
        try {
            DownloadManager dm = (DownloadManager) context.getSystemService(Context.DOWNLOAD_SERVICE);
            if (dm == null) {
                return false;
            }
            Uri parsedUri = Uri.parse(url);
            String guessed = URLUtil.guessFileName(url, contentDisposition, mimeType);
            String safeName = AppPreferences.sanitizeFilename(guessed, "zoth-download.bin");
            DownloadManager.Request req = new DownloadManager.Request(parsedUri);
            req.setTitle(safeName);
            req.setDescription("Downloading from Zoth Bot OS");
            if (!TextUtils.isEmpty(mimeType)) {
                req.setMimeType(mimeType);
            }
            boolean attachAuth = !TextUtils.isEmpty(authToken)
                    && (configuredServerUrl == null || AppPreferences.isSameOrigin(parsedUri, configuredServerUrl));
            if (attachAuth) {
                req.addRequestHeader("Authorization", "Bearer " + authToken);
                req.addRequestHeader("X-Zoth-Token", authToken);
            }
            req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "ZothBotOS/" + safeName);
            dm.enqueue(req);
            return true;
        } catch (Exception ignored) {
            return false;
        }
    }
}
