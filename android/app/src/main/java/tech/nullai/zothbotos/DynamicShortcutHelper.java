package tech.nullai.zothbotos;

import android.content.Context;
import android.content.Intent;
import android.content.pm.ShortcutInfo;
import android.content.pm.ShortcutManager;
import android.graphics.drawable.Icon;
import android.text.TextUtils;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * Syncs top active Project Bots into Android launcher dynamic shortcuts (API 26+)
 * so long-pressing the Zoth Bot OS app icon lets users jump directly into a bot's deck.
 */
public final class DynamicShortcutHelper {

    private static final int MAX_DYNAMIC_BOT_SHORTCUTS = 2;

    private DynamicShortcutHelper() {
    }

    public static void syncProjectBotShortcuts(@NonNull Context context, @Nullable String botsJson) {
        if (TextUtils.isEmpty(botsJson)) {
            return;
        }
        try {
            ShortcutManager manager = context.getSystemService(ShortcutManager.class);
            if (manager == null) {
                return;
            }
            JSONArray arr = new JSONArray(botsJson);
            List<ShortcutInfo> shortcuts = new ArrayList<>();
            int maxAllowed = Math.min(MAX_DYNAMIC_BOT_SHORTCUTS, Math.max(0, manager.getMaxShortcutCountPerActivity() - 4));
            if (maxAllowed <= 0) {
                maxAllowed = MAX_DYNAMIC_BOT_SHORTCUTS;
            }

            for (int i = 0; i < arr.length() && shortcuts.size() < maxAllowed; i++) {
                JSONObject item = arr.optJSONObject(i);
                if (item == null) continue;
                String id = item.optString("id", "").trim();
                String name = item.optString("name", "").trim();
                String engine = item.optString("default_engine", "hermes").trim();
                if (id.isEmpty() || name.isEmpty()) continue;

                String shortLabel = name.length() > 12 ? name.substring(0, 11) + "…" : name;
                String longLabel = "Bot: " + (name.length() > 22 ? name.substring(0, 21) + "…" : name);

                Intent intent = new Intent(context, MainActivity.class);
                intent.setAction(MainActivity.ACTION_SHORTCUT);
                intent.putExtra("tab", "chat");
                intent.putExtra("bot", id);
                if (!engine.isEmpty()) {
                    intent.putExtra("engine", engine);
                }

                ShortcutInfo info = new ShortcutInfo.Builder(context, "bot_" + AppPreferences.sanitizeFilename(id, "proj"))
                        .setShortLabel(shortLabel)
                        .setLongLabel(longLabel)
                        .setIcon(Icon.createWithResource(context, R.mipmap.ic_launcher))
                        .setIntent(intent)
                        .build();
                shortcuts.add(info);
            }

            manager.setDynamicShortcuts(shortcuts);
        } catch (Exception ignored) {
        }
    }
}
