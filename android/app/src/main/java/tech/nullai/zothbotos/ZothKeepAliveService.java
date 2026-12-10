package tech.nullai.zothbotos;

import android.app.Notification;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;

/**
 * Lightweight Android Foreground Service (dataSync) that keeps Zoth Bot OS alive
 * while an AGY / Hermes / Cove agent run streams in the background, with a 1-tap
 * "Stop Run" notification action and an automatic 10-minute safety timeout.
 */
public class ZothKeepAliveService extends Service {

    public static final String ACTION_START = "tech.nullai.zothbotos.KEEPALIVE_START";
    public static final String ACTION_STOP = "tech.nullai.zothbotos.KEEPALIVE_STOP";
    public static final String EXTRA_ENGINE = "engine";
    public static final String EXTRA_LABEL = "label";
    public static final String EXTRA_JOB_ID = "job_id";

    private static final long MAX_FOREGROUND_MS = 10 * 60 * 1000L; // 10 min safety cap

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable safetyStopRunnable = () -> {
        stopForegroundCompat();
        stopSelf();
    };

    public static void start(@NonNull Context context, @Nullable String engine, @Nullable String label, @Nullable String jobId) {
        Intent intent = new Intent(context, ZothKeepAliveService.class);
        intent.setAction(ACTION_START);
        intent.putExtra(EXTRA_ENGINE, engine != null ? engine : "agent");
        intent.putExtra(EXTRA_LABEL, label != null ? label : "");
        intent.putExtra(EXTRA_JOB_ID, jobId != null ? jobId : "");
        try {
            ContextCompat.startForegroundService(context, intent);
        } catch (Exception ignored) {
            // Fall back silently to regular status notification on strict OEM background rules
        }
    }

    public static void stop(@NonNull Context context) {
        try {
            context.stopService(new Intent(context, ZothKeepAliveService.class));
        } catch (Exception ignored) {
        }
    }

    @Override
    public int onStartCommand(@Nullable Intent intent, int flags, int startId) {
        if (intent == null || ACTION_STOP.equals(intent.getAction())) {
            stopForegroundCompat();
            stopSelf();
            return START_NOT_STICKY;
        }

        String engine = intent.getStringExtra(EXTRA_ENGINE);
        String label = intent.getStringExtra(EXTRA_LABEL);
        String jobId = intent.getStringExtra(EXTRA_JOB_ID);

        NotificationHelper helper = new NotificationHelper(this);
        Notification notif = helper.buildLiveStreamingNotification(
                engine != null ? engine : "agent",
                label,
                jobId
        );

        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                        NotificationHelper.NOTIF_ID_LIVE,
                        notif,
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
                );
            } else {
                startForeground(NotificationHelper.NOTIF_ID_LIVE, notif);
            }
        } catch (Exception ignored) {
            stopSelf();
            return START_NOT_STICKY;
        }

        handler.removeCallbacks(safetyStopRunnable);
        handler.postDelayed(safetyStopRunnable, MAX_FOREGROUND_MS);
        return START_NOT_STICKY;
    }

    private void stopForegroundCompat() {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                stopForeground(STOP_FOREGROUND_REMOVE);
            } else {
                stopForegroundLegacy();
            }
        } catch (Exception ignored) {
        }
    }

    @SuppressWarnings("deprecation")
    private void stopForegroundLegacy() {
        stopForeground(true);
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacks(safetyStopRunnable);
        stopForegroundCompat();
        super.onDestroy();
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
