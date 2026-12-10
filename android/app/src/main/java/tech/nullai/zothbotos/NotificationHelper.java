package tech.nullai.zothbotos;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.text.TextUtils;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

import java.util.Locale;

/**
 * Manages native Android notification channels and shade actions ("Copy Reply",
 * "Read Aloud", "Stop Run") for background agent runs and completions.
 */
public final class NotificationHelper {

    public static final String CHANNEL_COMPLETE = "zoth_agent_complete";
    public static final String CHANNEL_LIVE = "zoth_agent_live";
    public static final int NOTIF_ID_LIVE = 8191;
    public static final int NOTIF_ID_COMPLETE_BASE = 8200;

    private final Context appContext;
    private int completeSeq = 0;

    public NotificationHelper(@NonNull Context context) {
        this.appContext = context.getApplicationContext();
        ensureChannels();
    }

    public void ensureChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return;
        }
        NotificationManager nm = appContext.getSystemService(NotificationManager.class);
        if (nm == null) {
            return;
        }
        NotificationChannel completeChannel = new NotificationChannel(
                CHANNEL_COMPLETE,
                "Agent Replies & Alerts",
                NotificationManager.IMPORTANCE_DEFAULT
        );
        completeChannel.setDescription("Alerts when Hermes, AGY, or Cove finishes a run while Zoth Bot OS is in the background.");
        nm.createNotificationChannel(completeChannel);

        NotificationChannel liveChannel = new NotificationChannel(
                CHANNEL_LIVE,
                "Active Agent Runs",
                NotificationManager.IMPORTANCE_LOW
        );
        liveChannel.setDescription("Silent status bar indicator while an agent job is streaming.");
        liveChannel.setShowBadge(false);
        nm.createNotificationChannel(liveChannel);
    }

    public boolean canPostNotifications() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(appContext, Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                return false;
            }
        }
        return NotificationManagerCompat.from(appContext).areNotificationsEnabled();
    }

    @NonNull
    public Notification buildLiveStreamingNotification(
            @NonNull String engine,
            @Nullable String label,
            @Nullable String jobId) {
        String cleanEngine = TextUtils.isEmpty(engine) ? "AGENT" : engine.toUpperCase(Locale.US);
        String body = TextUtils.isEmpty(label)
                ? cleanEngine + " is generating a response…"
                : label.trim();

        PendingIntent openIntent = buildLaunchIntent("chat", engine.toLowerCase(Locale.US), false);

        Intent stopIntent = new Intent(appContext, ZothActionReceiver.class);
        stopIntent.setAction(ZothActionReceiver.ACTION_STOP_ACTIVE_RUN);
        if (!TextUtils.isEmpty(jobId)) {
            stopIntent.putExtra(ZothActionReceiver.EXTRA_JOB_ID, jobId);
        }
        PendingIntent stopPending = PendingIntent.getBroadcast(
                appContext,
                301,
                stopIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        return new NotificationCompat.Builder(appContext, CHANNEL_LIVE)
                .setSmallIcon(R.drawable.ic_notif_zoth)
                .setColor(ContextCompat.getColor(appContext, R.color.gold_primary))
                .setContentTitle("Zoth Bot OS · " + cleanEngine + " Active")
                .setContentText(body)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setSilent(true)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .setContentIntent(openIntent)
                .addAction(0, "Stop Run", stopPending)
                .build();
    }

    public void showLiveStreamingNotification(@NonNull String engine, @Nullable String label, @Nullable String jobId) {
        if (!canPostNotifications()) {
            return;
        }
        try {
            NotificationManagerCompat.from(appContext)
                    .notify(NOTIF_ID_LIVE, buildLiveStreamingNotification(engine, label, jobId));
        } catch (SecurityException ignored) {
        }
    }

    public void cancelLiveStreamingNotification() {
        ZothKeepAliveService.stop(appContext);
        try {
            NotificationManagerCompat.from(appContext).cancel(NOTIF_ID_LIVE);
        } catch (Exception ignored) {
        }
    }

    public void showAgentCompleteNotification(@Nullable String title, @Nullable String body, @Nullable String tab) {
        cancelLiveStreamingNotification();
        if (!canPostNotifications()) {
            return;
        }
        String safeTitle = TextUtils.isEmpty(title) ? "Zoth Bot OS Reply Ready" : title.trim();
        String fullBody = TextUtils.isEmpty(body) ? "Tap to view your agent response." : body.trim();
        String preview = fullBody.length() > 420 ? fullBody.substring(0, 417) + "…" : fullBody;
        int notifId = NOTIF_ID_COMPLETE_BASE + (++completeSeq % 16);

        PendingIntent openIntent = buildLaunchIntent(TextUtils.isEmpty(tab) ? "chat" : tab, null, false);
        PendingIntent readIntent = buildLaunchIntent("chat", null, true);

        Intent copyIntent = new Intent(appContext, ZothActionReceiver.class);
        copyIntent.setAction(ZothActionReceiver.ACTION_COPY_REPLY);
        copyIntent.putExtra(ZothActionReceiver.EXTRA_REPLY_TEXT, fullBody.length() > 4000 ? fullBody.substring(0, 4000) : fullBody);
        copyIntent.putExtra(ZothActionReceiver.EXTRA_NOTIF_ID, notifId);
        PendingIntent copyPending = PendingIntent.getBroadcast(
                appContext,
                400 + (notifId % 32),
                copyIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        NotificationCompat.Builder builder = new NotificationCompat.Builder(appContext, CHANNEL_COMPLETE)
                .setSmallIcon(R.drawable.ic_notif_zoth)
                .setColor(ContextCompat.getColor(appContext, R.color.gold_primary))
                .setContentTitle(safeTitle)
                .setContentText(preview)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(preview))
                .setAutoCancel(true)
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(openIntent)
                .addAction(0, "Copy Reply", copyPending)
                .addAction(0, "Read Aloud", readIntent);

        try {
            NotificationManagerCompat.from(appContext).notify(notifId, builder.build());
        } catch (SecurityException ignored) {
        }
    }

    private PendingIntent buildLaunchIntent(@Nullable String tab, @Nullable String engine, boolean readLast) {
        Intent intent = new Intent(appContext, MainActivity.class);
        intent.setAction(MainActivity.ACTION_SHORTCUT);
        intent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (!TextUtils.isEmpty(tab)) {
            intent.putExtra("tab", tab);
        }
        if (!TextUtils.isEmpty(engine)) {
            intent.putExtra("engine", engine);
        }
        if (readLast) {
            intent.putExtra("read_last", true);
        }
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        int reqCode = (tab != null ? tab.hashCode() : 17)
                ^ (engine != null ? engine.hashCode() : 31)
                ^ (readLast ? 777 : 0);
        return PendingIntent.getActivity(appContext, reqCode, intent, flags);
    }
}
