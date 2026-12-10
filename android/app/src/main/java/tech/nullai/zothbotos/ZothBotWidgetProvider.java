package tech.nullai.zothbotos;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;

/**
 * Obsidian & Gold Home Screen Command Bar Widget for Zoth Bot OS.
 * Provides 1-tap launch straight into Voice Dictation, AGY, Hermes, Zoth Bolt, or Fleet System,
 * plus live synced fleet status badge.
 */
public class ZothBotWidgetProvider extends AppWidgetProvider {

    @Override
    public void onUpdate(Context context, AppWidgetManager appWidgetManager, int[] appWidgetIds) {
        for (int widgetId : appWidgetIds) {
            updateWidget(context, appWidgetManager, widgetId);
        }
    }

    public static void refreshAllWidgets(Context context) {
        try {
            AppWidgetManager mgr = AppWidgetManager.getInstance(context);
            ComponentName cn = new ComponentName(context, ZothBotWidgetProvider.class);
            int[] ids = mgr.getAppWidgetIds(cn);
            if (ids != null && ids.length > 0) {
                for (int id : ids) {
                    updateWidget(context, mgr, id);
                }
            }
        } catch (Exception ignored) {
        }
    }

    public static void updateWidget(Context context, AppWidgetManager manager, int widgetId) {
        RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.widget_command_bar);
        AppPreferences prefs = new AppPreferences(context);
        views.setTextViewText(R.id.widgetStatusText, prefs.getWidgetStatusLine());

        views.setOnClickPendingIntent(
                R.id.widgetBrandHeader,
                buildLaunchPendingIntent(context, 101, "chat", null, false));
        views.setOnClickPendingIntent(
                R.id.widgetBtnVoice,
                buildLaunchPendingIntent(context, 102, "chat", null, true));
        views.setOnClickPendingIntent(
                R.id.widgetBtnAgy,
                buildLaunchPendingIntent(context, 103, "chat", "agy", false));
        views.setOnClickPendingIntent(
                R.id.widgetBtnHermes,
                buildLaunchPendingIntent(context, 104, "chat", "hermes", false));
        views.setOnClickPendingIntent(
                R.id.widgetBtnBolt,
                buildLaunchPendingIntent(context, 105, "bolt", null, false));
        views.setOnClickPendingIntent(
                R.id.widgetBtnSystem,
                buildLaunchPendingIntent(context, 106, "system", null, false));

        manager.updateAppWidget(widgetId, views);
    }

    private static PendingIntent buildLaunchPendingIntent(
            Context context,
            int requestCode,
            String tab,
            String engine,
            boolean startVoice) {
        Intent intent = new Intent(context, MainActivity.class);
        intent.setAction(MainActivity.ACTION_SHORTCUT);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (tab != null) {
            intent.putExtra("tab", tab);
        }
        if (engine != null) {
            intent.putExtra("engine", engine);
        }
        if (startVoice) {
            intent.putExtra("voice", true);
        }
        return PendingIntent.getActivity(
                context,
                requestCode,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }
}
