package tech.nullai.zothbotos;

import android.Manifest;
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

/**
 * Manages native Android notification channels for background agent completions
 * and ongoing streaming status while the user switches apps.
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

    public void showLiveStreamingNotification(@NonNull String engine, @Nullable String label) {
        if (!canPostNotifications()) {
            return;
        }
        String cleanEngine = TextUtils.isEmpty(engine) ? "AGENT" : engine.toUpperCase();
        String body = TextUtils.isEmpty(label)
                ? cleanEngine + " is generating a response…"
                : label.trim();

        PendingIntent openIntent = buildLaunchIntent("chat", engine.toLowerCase());
        NotificationCompat.Builder builder = new NotificationCompat.Builder(appContext, CHANNEL_LIVE)
                .setSmallIcon(R.drawable.ic_notif_zoth)
                .setColor(ContextCompat.getColor(appContext, R.color.gold_primary))
                .setContentTitle("Zoth Bot OS · " + cleanEngine + " Active")
                .setContentText(body)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setSilent(true)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .setContentIntent(openIntent);

        try {
            NotificationManagerCompat.from(appContext).notify(NOTIF_ID_LIVE, builder.build());
        } catch (SecurityException ignored) {
        }
    }

    public void cancelLiveStreamingNotification() {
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
        String safeBody = TextUtils.isEmpty(body) ? "Tap to view your agent response." : body.trim();
        if (safeBody.length() > 420) {
            safeBody = safeBody.substring(0, 417) + "…";
        }

        PendingIntent openIntent = buildLaunchIntent(TextUtils.isEmpty(tab) ? "chat" : tab, null);
        NotificationCompat.Builder builder = new NotificationCompat.Builder(appContext, CHANNEL_COMPLETE)
                .setSmallIcon(R.drawable.ic_notif_zoth)
                .setColor(ContextCompat.getColor(appContext, R.color.gold_primary))
                .setContentTitle(safeTitle)
                .setContentText(safeBody)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(safeBody))
                .setAutoCancel(true)
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(openIntent);

        int notifId = NOTIF_ID_COMPLETE_BASE + (++completeSeq % 16);
        try {
            NotificationManagerCompat.from(appContext).notify(notifId, builder.build());
        } catch (SecurityException ignored) {
        }
    }

    private PendingIntent buildLaunchIntent(@Nullable String tab, @Nullable String engine) {
        Intent intent = new Intent(appContext, MainActivity.class);
        intent.setAction(MainActivity.ACTION_SHORTCUT);
        intent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (!TextUtils.isEmpty(tab)) {
            intent.putExtra("tab", tab);
        }
        if (!TextUtils.isEmpty(engine)) {
            intent.putExtra("engine", engine);
        }
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        int reqCode = (tab != null ? tab.hashCode() : 17) ^ (engine != null ? engine.hashCode() : 31);
        return PendingIntent.getActivity(appContext, reqCode, intent, flags);
    }
}
