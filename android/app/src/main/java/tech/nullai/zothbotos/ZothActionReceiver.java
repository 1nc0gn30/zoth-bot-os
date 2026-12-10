package tech.nullai.zothbotos;

import android.content.BroadcastReceiver;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.text.TextUtils;
import android.widget.Toast;

import androidx.core.app.NotificationManagerCompat;

import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Handles direct notification shade actions:
 *  - ACTION_COPY_REPLY: copies completed agent reply straight to clipboard.
 *  - ACTION_STOP_ACTIVE_RUN: cancels an active agent run directly on the host & stops KeepAliveService.
 */
public class ZothActionReceiver extends BroadcastReceiver {

    public static final String ACTION_COPY_REPLY = "tech.nullai.zothbotos.ACTION_COPY_REPLY";
    public static final String ACTION_STOP_ACTIVE_RUN = "tech.nullai.zothbotos.ACTION_STOP_ACTIVE_RUN";
    public static final String ACTION_LOCAL_STOP_RUN = "tech.nullai.zothbotos.LOCAL_STOP_RUN";
    public static final String EXTRA_REPLY_TEXT = "reply_text";
    public static final String EXTRA_NOTIF_ID = "notif_id";
    public static final String EXTRA_JOB_ID = "job_id";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (context == null || intent == null) {
            return;
        }
        String action = intent.getAction();
        if (ACTION_COPY_REPLY.equals(action)) {
            String text = intent.getStringExtra(EXTRA_REPLY_TEXT);
            if (!TextUtils.isEmpty(text)) {
                ClipboardManager cm = (ClipboardManager) context.getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm != null) {
                    cm.setPrimaryClip(ClipData.newPlainText("Zoth Bot Reply", text));
                }
                Toast.makeText(context, "Copied Zoth Bot reply", Toast.LENGTH_SHORT).show();
            }
            int notifId = intent.getIntExtra(EXTRA_NOTIF_ID, -1);
            if (notifId > 0) {
                try {
                    NotificationManagerCompat.from(context).cancel(notifId);
                } catch (Exception ignored) {
                }
            }
            return;
        }

        if (ACTION_STOP_ACTIVE_RUN.equals(action)) {
            String jobId = intent.getStringExtra(EXTRA_JOB_ID);
            ZothKeepAliveService.stop(context);
            try {
                NotificationManagerCompat.from(context).cancel(NotificationHelper.NOTIF_ID_LIVE);
            } catch (Exception ignored) {
            }

            // Notify MainActivity if alive
            Intent localStop = new Intent(ACTION_LOCAL_STOP_RUN);
            localStop.setPackage(context.getPackageName());
            if (!TextUtils.isEmpty(jobId)) {
                localStop.putExtra(EXTRA_JOB_ID, jobId);
            }
            context.sendBroadcast(localStop);

            // Also send direct HTTP stop to host server so paused WebView never delays cancel
            if (!TextUtils.isEmpty(jobId)) {
                final Context appCtx = context.getApplicationContext();
                final String cleanJobId = AppPreferences.sanitizeFilename(jobId, "");
                if (!cleanJobId.isEmpty()) {
                    new Thread(() -> stopHostJob(appCtx, cleanJobId), "zoth-stop-job").start();
                }
            }
            Toast.makeText(context, "Stopping active Zoth Bot run…", Toast.LENGTH_SHORT).show();
        }
    }

    private static void stopHostJob(Context context, String jobId) {
        HttpURLConnection conn = null;
        try {
            AppPreferences prefs = new AppPreferences(context);
            URL url = new URL(prefs.getServerUrl() + "/api/chat/stop/" + jobId);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(6000);
            conn.setReadTimeout(6000);
            String token = prefs.getAuthToken();
            if (!TextUtils.isEmpty(token)) {
                conn.setRequestProperty("Authorization", "Bearer " + token);
                conn.setRequestProperty("X-Zoth-Token", token);
            }
            conn.getResponseCode();
        } catch (Exception ignored) {
        } finally {
            if (conn != null) conn.disconnect();
        }
    }
}
