package tech.nullai.zothbotos;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.KeyguardManager;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.provider.Settings;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.text.TextUtils;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.LayoutInflater;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.SwitchCompat;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;
import androidx.core.view.WindowInsetsControllerCompat;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

public class MainActivity extends AppCompatActivity {

    public static final String ACTION_SHORTCUT = "tech.nullai.zothbotos.SHORTCUT";

    private static final String APP_VERSION_NAME = BuildConfig.VERSION_NAME;
    private static final int APP_VERSION_CODE = BuildConfig.VERSION_CODE;
    private static final String USER_AGENT_SUFFIX = " ZothBotOS-Android/" + APP_VERSION_NAME;
    private static final String TAILSCALE_PACKAGE = "com.tailscale.ipn";
    private static final long DOUBLE_BACK_EXIT_WINDOW_MS = 2000L;
    private static final long APP_LOCK_GRACE_MS = 60_000L;

    private static final int STATUS_LOADING = 0;
    private static final int STATUS_ONLINE = 1;
    private static final int STATUS_OFFLINE = 2;

    private AppPreferences appPrefs;
    private VoiceController voiceController;
    private NotificationHelper notificationHelper;

    private SwipeRefreshLayout swipeRefresh;
    private WebView webView;
    private ProgressBar progressBar;
    private View nativeControlsCluster;
    private ImageButton btnRefresh;
    private ImageButton btnSettings;
    private View nativeStatusDot;
    private View offlineOverlay;
    private TextView offlineVpnStatus;
    private TextView offlineUrlText;
    private TextView offlineErrorDetail;
    private TextView offlineCountdownText;
    private Button btnOpenTailscale;
    private EditText offlineDraftInput;
    private TextView offlineDraftCountText;
    private View offlineSnapshotCard;
    private TextView offlineSnapshotMeta;
    private TextView offlineSnapshotBody;
    private boolean volumeUpLongPressHandled = false;
    private Uri pendingDirectCameraUri;
    private File pendingDirectCameraFile;

    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;
    private ConnectivityManager.NetworkCallback vpnCallback;
    private boolean isNetworkCallbackRegistered = false;
    private boolean isVpnCallbackRegistered = false;
    private boolean pageLoadedSuccessfully = false;
    private boolean vpnWasActive = false;
    private boolean isInForeground = false;
    private boolean jsAllowsPullToRefresh = false;
    private boolean isLightTheme = false;

    private ValueCallback<Uri[]> pendingFilePathCallback;
    private Uri pendingCameraUri;
    private File pendingCameraFile;
    private PermissionRequest pendingPermissionRequest;
    private boolean hasLoadError = false;
    private long lastBackPressedMs = 0L;

    private TextToSpeech ttsEngine;
    private boolean ttsReady = false;
    private String pendingTtsText = null;
    private String pendingTtsUtteranceId = "zoth_reply";
    private AudioManager audioManager;
    private AudioFocusRequest ttsAudioFocusRequest;

    private String pendingSharePayloadJson = null;
    private int offlineRetryAttempt = 0;
    private int offlineCountdownSec = 0;
    private boolean isUnlockedForSession = false;
    private long lastBackgroundMs = 0L;
    private boolean isStreamJobActive = false;
    private String activeStreamEngine = "agent";
    private String activeStreamLabel = "";
    private String activeStreamJobId = "";
    private boolean localStopReceiverRegistered = false;

    private final BroadcastReceiver localStopRunReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            isStreamJobActive = false;
            activeStreamJobId = "";
            if (webView != null) {
                runOnUiThread(() -> webView.evaluateJavascript(
                        "if(window.__zothStopActiveRun){window.__zothStopActiveRun();}",
                        null
                ));
            }
        }
    };

    private final Runnable autoReconnectRunnable = () -> {
        if (!isFinishing() && !isDestroyed()
                && (hasLoadError || (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE))) {
            offlineRetryAttempt = 0;
            loadConfiguredServer();
        }
    };

    private final Runnable vpnReconnectRunnable = () -> {
        if (!isFinishing() && !isDestroyed()
                && (!pageLoadedSuccessfully || hasLoadError
                || (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE))) {
            offlineRetryAttempt = 0;
            loadConfiguredServer();
        }
    };

    private final Runnable offlineCountdownTickRunnable = new Runnable() {
        @Override
        public void run() {
            if (isFinishing() || isDestroyed() || offlineOverlay == null || offlineOverlay.getVisibility() != View.VISIBLE) {
                return;
            }
            if (offlineCountdownSec <= 1) {
                if (offlineCountdownText != null) {
                    offlineCountdownText.setText("Reconnecting now…");
                }
                loadConfiguredServer();
                return;
            }
            offlineCountdownSec--;
            if (offlineCountdownText != null) {
                offlineCountdownText.setText("Auto-retry in " + offlineCountdownSec + "s…");
                offlineCountdownText.setVisibility(View.VISIBLE);
            }
            if (webView != null) {
                webView.postDelayed(this, 1000L);
            }
        }
    };

    private final ActivityResultLauncher<String[]> mediaPermissionsLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.RequestMultiplePermissions(),
                    results -> {
                        if (pendingPermissionRequest == null) {
                            return;
                        }
                        PermissionRequest req = pendingPermissionRequest;
                        pendingPermissionRequest = null;

                        List<String> grantedResources = new ArrayList<>();
                        String[] requested = req.getResources();
                        if (requested != null) {
                            for (String res : requested) {
                                if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)
                                        && Boolean.TRUE.equals(results.get(Manifest.permission.RECORD_AUDIO))) {
                                    grantedResources.add(res);
                                } else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(res)
                                        && Boolean.TRUE.equals(results.get(Manifest.permission.CAMERA))) {
                                    grantedResources.add(res);
                                }
                            }
                        }

                        if (!grantedResources.isEmpty()) {
                            req.grant(grantedResources.toArray(new String[0]));
                        } else {
                            req.deny();
                            Toast.makeText(
                                    this,
                                    "Microphone or camera permission is required",
                                    Toast.LENGTH_SHORT
                            ).show();
                        }
                    });

    private final ActivityResultLauncher<String> voicePermissionLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.RequestPermission(),
                    granted -> {
                        if (Boolean.TRUE.equals(granted)) {
                            if (voiceController != null) {
                                voiceController.startListening();
                            }
                        } else {
                            emitVoiceState(false, "Microphone permission denied");
                            Toast.makeText(this, "Microphone permission is required for voice dictation", Toast.LENGTH_SHORT).show();
                        }
                    });

    private final ActivityResultLauncher<String> notificationPermissionLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.RequestPermission(),
                    granted -> {
                        if (Boolean.TRUE.equals(granted)) {
                            Toast.makeText(this, "Background agent alerts enabled", Toast.LENGTH_SHORT).show();
                        } else {
                            Toast.makeText(this, "Notification permission not granted", Toast.LENGTH_SHORT).show();
                        }
                    });

    private final ActivityResultLauncher<Intent> voiceFallbackLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.StartActivityForResult(),
                    result -> {
                        if (voiceController != null) {
                            voiceController.handleFallbackResult(
                                    result.getResultCode() == Activity.RESULT_OK ? result.getData() : null);
                        }
                    });

    private final ActivityResultLauncher<Intent> deviceLockLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.StartActivityForResult(),
                    result -> {
                        if (result.getResultCode() == Activity.RESULT_OK) {
                            isUnlockedForSession = true;
                        } else {
                            finish();
                        }
                    });

    private final ActivityResultLauncher<Intent> directCameraLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.StartActivityForResult(),
                    result -> {
                        Uri photoUri = pendingDirectCameraUri;
                        File photoFile = pendingDirectCameraFile;
                        pendingDirectCameraUri = null;
                        pendingDirectCameraFile = null;
                        if (result.getResultCode() == Activity.RESULT_OK
                                && photoUri != null
                                && photoFile != null
                                && photoFile.exists()
                                && photoFile.length() > 0) {
                            List<Uri> list = new ArrayList<>();
                            list.add(photoUri);
                            Toast.makeText(this, "Uploading photo to Chat…", Toast.LENGTH_SHORT).show();
                            ShareMediaUploader.uploadSharedMediaAsync(
                                    this,
                                    appPrefs.getServerUrl(),
                                    appPrefs.getAuthToken(),
                                    list,
                                    "",
                                    "",
                                    (payloadJson, err) -> runOnUiThread(() -> {
                                        if (err != null) {
                                            Toast.makeText(MainActivity.this, "Photo upload failed: " + err, Toast.LENGTH_LONG).show();
                                        } else {
                                            deliverSharePayloadToWeb(payloadJson);
                                        }
                                    })
                            );
                        }
                    });

    private final ActivityResultLauncher<String> cameraPermissionLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.RequestPermission(),
                    granted -> {
                        if (Boolean.TRUE.equals(granted)) {
                            launchDirectCameraSnap();
                        } else {
                            Toast.makeText(this, "Camera permission is required to snap a photo", Toast.LENGTH_SHORT).show();
                        }
                    });

    private final ActivityResultLauncher<Intent> fileUploadLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.StartActivityForResult(),
                    result -> {
                        if (pendingFilePathCallback == null) {
                            clearPendingCameraState();
                            return;
                        }
                        Uri[] results = null;
                        if (result.getResultCode() == Activity.RESULT_OK) {
                            Intent data = result.getData();
                            if (data != null) {
                                ClipData clipData = data.getClipData();
                                if (clipData != null && clipData.getItemCount() > 0) {
                                    results = new Uri[clipData.getItemCount()];
                                    for (int i = 0; i < clipData.getItemCount(); i++) {
                                        results[i] = clipData.getItemAt(i).getUri();
                                    }
                                } else if (data.getData() != null) {
                                    results = new Uri[]{data.getData()};
                                } else {
                                    results = WebChromeClient.FileChooserParams.parseResult(
                                            result.getResultCode(), data);
                                }
                            }
                            if (results == null
                                    && pendingCameraUri != null
                                    && pendingCameraFile != null
                                    && pendingCameraFile.exists()
                                    && pendingCameraFile.length() > 0) {
                                results = new Uri[]{pendingCameraUri};
                            }
                        }
                        pendingFilePathCallback.onReceiveValue(results);
                        pendingFilePathCallback = null;
                        clearPendingCameraState();
                    });

    @Override
    protected void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        appPrefs = new AppPreferences(this);
        notificationHelper = new NotificationHelper(this);
        connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);

        voiceController = new VoiceController(this, new VoiceController.Callback() {
            @Override
            public void onVoiceStateChanged(boolean listening, @Nullable String statusMessage) {
                emitVoiceState(listening, statusMessage);
            }

            @Override
            public void onVoiceTranscript(@NonNull String transcript, boolean isFinal) {
                emitVoiceTranscript(transcript, isFinal);
            }

            @Override
            public void onVoiceRmsChanged(float normalizedLevel) {
                emitVoiceRms(normalizedLevel);
            }

            @Override
            public void onRequestIntentFallback(@NonNull Intent recognizerIntent) {
                runOnUiThread(() -> {
                    try {
                        voiceFallbackLauncher.launch(recognizerIntent);
                    } catch (Exception ex) {
                        emitVoiceState(false, "Voice dialog unavailable");
                    }
                });
            }
        });

        swipeRefresh = findViewById(R.id.swipeRefresh);
        webView = findViewById(R.id.webView);
        progressBar = findViewById(R.id.progressBar);
        nativeControlsCluster = findViewById(R.id.nativeControlsCluster);
        btnRefresh = findViewById(R.id.btnRefresh);
        btnSettings = findViewById(R.id.btnSettings);
        nativeStatusDot = findViewById(R.id.nativeStatusDot);
        offlineOverlay = findViewById(R.id.offlineOverlay);
        offlineVpnStatus = findViewById(R.id.offlineVpnStatus);
        offlineUrlText = findViewById(R.id.offlineUrlText);
        offlineErrorDetail = findViewById(R.id.offlineErrorDetail);
        offlineCountdownText = findViewById(R.id.offlineCountdownText);
        btnOpenTailscale = findViewById(R.id.btnOpenTailscale);
        offlineDraftInput = findViewById(R.id.offlineDraftInput);
        offlineDraftCountText = findViewById(R.id.offlineDraftCountText);
        offlineSnapshotCard = findViewById(R.id.offlineSnapshotCard);
        offlineSnapshotMeta = findViewById(R.id.offlineSnapshotMeta);
        offlineSnapshotBody = findViewById(R.id.offlineSnapshotBody);
        Button btnCopyOfflineSnapshot = findViewById(R.id.btnCopyOfflineSnapshot);
        Button btnQueueOfflineDraft = findViewById(R.id.btnQueueOfflineDraft);
        Button btnReconnect = findViewById(R.id.btnReconnect);
        Button btnOfflineSettings = findViewById(R.id.btnOfflineSettings);

        configureSystemBars();
        configureSwipeRefresh();
        applyFloatingChromeVisibility();
        updateConnectionDot(STATUS_LOADING);

        btnRefresh.setOnClickListener(v -> {
            performHaptic("tap");
            reloadOrReconnect();
        });
        btnRefresh.setOnLongClickListener(v -> {
            performHaptic("confirm");
            Toast.makeText(this, "Reconnecting to Zoth Bot OS…", Toast.LENGTH_SHORT).show();
            offlineRetryAttempt = 0;
            loadConfiguredServer();
            return true;
        });
        btnSettings.setOnClickListener(v -> {
            performHaptic("tap");
            showSettingsDialog();
        });
        btnSettings.setOnLongClickListener(v -> {
            performHaptic("confirm");
            showSettingsDialog();
            return true;
        });
        btnReconnect.setOnClickListener(v -> {
            performHaptic("tap");
            offlineRetryAttempt = 0;
            loadConfiguredServer();
        });
        btnOpenTailscale.setOnClickListener(v -> openTailscaleApp());
        btnOfflineSettings.setOnClickListener(v -> showSettingsDialog());
        btnQueueOfflineDraft.setOnClickListener(v -> {
            if (offlineDraftInput == null) return;
            String draft = offlineDraftInput.getText().toString().trim();
            if (draft.isEmpty()) {
                Toast.makeText(this, "Enter a prompt to queue", Toast.LENGTH_SHORT).show();
                return;
            }
            int count = appPrefs.enqueueOfflineDraft(draft);
            offlineDraftInput.setText("");
            performHaptic("confirm");
            refreshOfflineDraftCountBadge();
            Toast.makeText(this, "Queued (" + count + ") — will load on reconnect", Toast.LENGTH_SHORT).show();
        });
        if (btnCopyOfflineSnapshot != null) {
            btnCopyOfflineSnapshot.setOnClickListener(v -> {
                String meta = appPrefs.getOfflineSnapshotMeta();
                String body = appPrefs.getOfflineSnapshotBody();
                if (body.isEmpty()) return;
                String full = meta.isEmpty() ? body : (meta + "\n\n" + body);
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm != null) {
                    cm.setPrimaryClip(ClipData.newPlainText("Zoth Offline Briefing", full));
                    performHaptic("confirm");
                    Toast.makeText(this, "Offline briefing copied", Toast.LENGTH_SHORT).show();
                }
            });
        }

        configureWebView();
        configureBackNavigation();
        initNetworkCallback();
        cleanupOldCachedApks();

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            handleLaunchOrShareIntent(getIntent(), true);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleLaunchOrShareIntent(intent, !pageLoadedSuccessfully);
    }

    private void handleLaunchOrShareIntent(@Nullable Intent intent, boolean isColdLaunch) {
        if (intent == null) {
            if (isColdLaunch) {
                loadConfiguredServer();
            }
            return;
        }

        String action = intent.getAction();
        if (ACTION_SHORTCUT.equals(action)) {
            String tab = intent.getStringExtra("tab");
            String engine = intent.getStringExtra("engine");
            String botId = intent.getStringExtra("bot");
            boolean voice = intent.getBooleanExtra("voice", false)
                    || "true".equalsIgnoreCase(intent.getStringExtra("voice"));
            boolean readLast = intent.getBooleanExtra("read_last", false);

            if (!isColdLaunch && pageLoadedSuccessfully && webView != null) {
                deliverShortcutToWeb(tab, engine, voice, botId);
                if (readLast) {
                    webView.postDelayed(() -> {
                        if (webView != null) {
                            webView.evaluateJavascript(
                                    "if(window.__zothReadLastReply){window.__zothReadLastReply();}",
                                    null
                            );
                        }
                    }, 220L);
                }
                return;
            }
            Uri.Builder b = Uri.parse(appPrefs.getServerUrl()).buildUpon();
            if (!TextUtils.isEmpty(tab)) {
                b.appendQueryParameter("tab", tab);
            }
            if (!TextUtils.isEmpty(engine)) {
                b.appendQueryParameter("engine", engine);
            }
            if (!TextUtils.isEmpty(botId)) {
                b.appendQueryParameter("bot", botId);
            }
            if (voice) {
                b.appendQueryParameter("voice", "1");
            }
            if (readLast) {
                b.appendQueryParameter("read_last", "1");
            }
            loadUrlWithAuth(b.build().toString());
            return;
        }

        if (Intent.ACTION_PROCESS_TEXT.equals(action)) {
            CharSequence selected = intent.getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT);
            String prompt = AppPreferences.formatProcessTextPrompt(selected != null ? selected.toString() : "");
            if (!prompt.isEmpty()) {
                if (!isColdLaunch && pageLoadedSuccessfully && webView != null) {
                    try {
                        JSONObject payload = new JSONObject();
                        payload.put("title", "");
                        payload.put("text", prompt);
                        payload.put("files", new org.json.JSONArray());
                        deliverSharePayloadToWeb(payload.toString());
                        return;
                    } catch (Exception ignored) {
                    }
                }
                Uri.Builder b = Uri.parse(appPrefs.getServerUrl()).buildUpon()
                        .appendQueryParameter("share_text", prompt)
                        .appendQueryParameter("tab", "chat");
                loadUrlWithAuth(b.build().toString());
                return;
            }
        }

        if (Intent.ACTION_SEND.equals(action) || Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
            String sharedTitle = intent.getStringExtra(Intent.EXTRA_SUBJECT);
            List<Uri> sharedUris = ShareMediaUploader.extractSharedUris(intent);

            if (!sharedUris.isEmpty()) {
                Toast.makeText(
                        this,
                        "Attaching " + sharedUris.size() + " shared file(s) to Zoth Bot OS…",
                        Toast.LENGTH_SHORT
                ).show();
                ShareMediaUploader.uploadSharedMediaAsync(
                        this,
                        appPrefs.getServerUrl(),
                        appPrefs.getAuthToken(),
                        sharedUris,
                        sharedTitle,
                        sharedText,
                        (payloadJson, err) -> runOnUiThread(() -> {
                            if (err != null) {
                                Toast.makeText(MainActivity.this, "Share upload failed: " + err, Toast.LENGTH_LONG).show();
                            }
                            if (pageLoadedSuccessfully && webView != null) {
                                deliverSharePayloadToWeb(payloadJson);
                            } else {
                                pendingSharePayloadJson = payloadJson;
                            }
                        })
                );
                if (isColdLaunch) {
                    loadUrlWithAuth(Uri.parse(appPrefs.getServerUrl()).buildUpon()
                            .appendQueryParameter("tab", "chat")
                            .build().toString());
                }
                return;
            }

            // Text-only share
            if (!isColdLaunch && pageLoadedSuccessfully && webView != null) {
                try {
                    JSONObject payload = new JSONObject();
                    payload.put("title", sharedTitle != null ? sharedTitle : "");
                    payload.put("text", sharedText != null ? sharedText : "");
                    payload.put("files", new org.json.JSONArray());
                    deliverSharePayloadToWeb(payload.toString());
                    return;
                } catch (Exception ignored) {
                }
            }

            Uri.Builder b = Uri.parse(appPrefs.getServerUrl()).buildUpon()
                    .appendQueryParameter("share_text", sharedText != null ? sharedText : "")
                    .appendQueryParameter("share_title", sharedTitle != null ? sharedTitle : "")
                    .appendQueryParameter("tab", "chat");
            loadUrlWithAuth(b.build().toString());
            return;
        }

        if (isColdLaunch) {
            loadConfiguredServer();
        }
    }

    private void deliverShortcutToWeb(@Nullable String tab, @Nullable String engine, boolean startVoice, @Nullable String botId) {
        if (webView == null) return;
        String safeTab = AppPreferences.escapeJsString(tab);
        String safeEngine = AppPreferences.escapeJsString(engine);
        String safeBot = AppPreferences.escapeJsString(botId);
        String js = "if(window.__zothReceiveShortcut){window.__zothReceiveShortcut('"
                + safeTab + "','" + safeEngine + "'," + startVoice + ",'" + safeBot + "');}";
        webView.evaluateJavascript(js, null);
    }

    private void deliverSharePayloadToWeb(@NonNull String payloadJson) {
        if (webView == null) {
            pendingSharePayloadJson = payloadJson;
            return;
        }
        String escaped = AppPreferences.escapeJsString(payloadJson);
        webView.evaluateJavascript(
                "if(window.__zothReceiveShare){window.__zothReceiveShare(JSON.parse(\"" + escaped + "\"));}",
                null
        );
    }

    private void configureSwipeRefresh() {
        if (swipeRefresh == null) return;
        swipeRefresh.setColorSchemeResources(R.color.gold_primary, R.color.gold_bright);
        swipeRefresh.setProgressBackgroundColorSchemeResource(R.color.obsidian_surface);
        swipeRefresh.setOnChildScrollUpCallback((parent, child) -> {
            if (!appPrefs.isPullToRefreshEnabled() || !jsAllowsPullToRefresh) {
                return true;
            }
            return webView != null && webView.getScrollY() > 0;
        });
        swipeRefresh.setOnRefreshListener(() -> {
            performHaptic("tap");
            if (webView != null && pageLoadedSuccessfully && !hasLoadError) {
                webView.evaluateJavascript(
                        "(function(){if(window.__zothPullRefresh){window.__zothPullRefresh();return '1';}return '0';})()",
                        val -> {
                            if (val != null && val.contains("1")) {
                                swipeRefresh.postDelayed(() -> swipeRefresh.setRefreshing(false), 750);
                            } else {
                                reloadOrReconnect();
                            }
                        });
            } else {
                reloadOrReconnect();
            }
        });
    }

    private void initNetworkCallback() {
        networkCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(@NonNull Network network) {
                scheduleAutoReconnect();
            }

            @Override
            public void onCapabilitiesChanged(@NonNull Network network, @NonNull NetworkCapabilities caps) {
                if (caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) {
                    scheduleAutoReconnect();
                }
            }
        };

        // Dedicated Tailscale / VPN callback: only interrupt & reload when VPN transitions OFF -> ON
        // (never cancel a healthy initial load when VPN was already active at launch).
        vpnCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(@NonNull Network network) {
                runOnUiThread(() -> {
                    boolean transitionedOn = !vpnWasActive;
                    vpnWasActive = true;
                    updateOfflineNetworkBanner();
                    if (webView == null) {
                        return;
                    }
                    boolean needsRecovery = hasLoadError
                            || (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE);
                    if (needsRecovery || (transitionedOn && !pageLoadedSuccessfully)) {
                        webView.stopLoading();
                        webView.removeCallbacks(vpnReconnectRunnable);
                        webView.postDelayed(vpnReconnectRunnable, 350);
                    }
                });
            }

            @Override
            public void onLost(@NonNull Network network) {
                runOnUiThread(() -> {
                    vpnWasActive = isVpnCurrentlyActive();
                    updateOfflineNetworkBanner();
                });
            }
        };
    }

    private boolean isVpnCurrentlyActive() {
        if (connectivityManager == null) {
            return false;
        }
        try {
            Network[] all = connectivityManager.getAllNetworks();
            if (all != null) {
                for (Network net : all) {
                    NetworkCapabilities caps = connectivityManager.getNetworkCapabilities(net);
                    if (caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                        return true;
                    }
                }
            }
        } catch (Exception ignored) {
            return false;
        }
        return false;
    }

    @NonNull
    private String getTransportLabel() {
        if (connectivityManager == null) return "Unknown";
        try {
            Network active = connectivityManager.getActiveNetwork();
            if (active == null) return "Offline";
            NetworkCapabilities caps = connectivityManager.getNetworkCapabilities(active);
            if (caps == null) return "Offline";
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return "Wi-Fi";
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) return "Cellular";
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) return "Ethernet";
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return "VPN";
            return "Online";
        } catch (Exception ignored) {
            return "Unknown";
        }
    }

    private boolean isTailscaleInstalled() {
        try {
            return getPackageManager().getLaunchIntentForPackage(TAILSCALE_PACKAGE) != null;
        } catch (Exception ignored) {
            return false;
        }
    }

    private boolean openTailscaleApp() {
        try {
            Intent launch = getPackageManager().getLaunchIntentForPackage(TAILSCALE_PACKAGE);
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(launch);
                return true;
            }
            Toast.makeText(this, "Tailscale app not installed", Toast.LENGTH_SHORT).show();
        } catch (Exception ex) {
            Toast.makeText(this, "Unable to open Tailscale", Toast.LENGTH_SHORT).show();
        }
        return false;
    }

    private void scheduleAutoReconnect() {
        runOnUiThread(() -> {
            updateOfflineNetworkBanner();
            if (webView == null) {
                return;
            }
            if (hasLoadError || (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE)) {
                webView.removeCallbacks(autoReconnectRunnable);
                webView.postDelayed(autoReconnectRunnable, 600);
            }
        });
    }

    private void registerNetworkCallback() {
        if (connectivityManager == null) {
            return;
        }
        if (networkCallback != null && !isNetworkCallbackRegistered) {
            try {
                connectivityManager.registerDefaultNetworkCallback(networkCallback);
                isNetworkCallbackRegistered = true;
            } catch (Exception ignored) {
                isNetworkCallbackRegistered = false;
            }
        }
        if (vpnCallback != null && !isVpnCallbackRegistered) {
            try {
                vpnWasActive = isVpnCurrentlyActive();
                NetworkRequest vpnReq = new NetworkRequest.Builder()
                        .addTransportType(NetworkCapabilities.TRANSPORT_VPN)
                        .removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
                        .build();
                connectivityManager.registerNetworkCallback(vpnReq, vpnCallback);
                isVpnCallbackRegistered = true;
            } catch (Exception ignored) {
                isVpnCallbackRegistered = false;
            }
        }
    }

    private void unregisterNetworkCallback() {
        if (connectivityManager == null) {
            return;
        }
        if (networkCallback != null && isNetworkCallbackRegistered) {
            try {
                connectivityManager.unregisterNetworkCallback(networkCallback);
            } catch (Exception ignored) {
            } finally {
                isNetworkCallbackRegistered = false;
            }
        }
        if (vpnCallback != null && isVpnCallbackRegistered) {
            try {
                connectivityManager.unregisterNetworkCallback(vpnCallback);
            } catch (Exception ignored) {
            } finally {
                isVpnCallbackRegistered = false;
            }
        }
    }

    private void configureSystemBars() {
        applySystemBarTheme(false);
    }

    private void applySystemBarTheme(boolean isLight) {
        isLightTheme = isLight;
        int barColor = Color.parseColor(isLight ? "#FAF9F5" : "#0B0C10");
        getWindow().setStatusBarColor(barColor);
        getWindow().setNavigationBarColor(barColor);
        WindowInsetsControllerCompat controller =
                new WindowInsetsControllerCompat(getWindow(), getWindow().getDecorView());
        controller.setAppearanceLightStatusBars(isLight);
        controller.setAppearanceLightNavigationBars(isLight);

        // Theme-aware floating native controls (Obsidian Dark vs Ivory Light)
        int fabBg = isLight ? R.drawable.bg_fab_gear_light : R.drawable.bg_fab_gear;
        int iconTint = ContextCompat.getColor(this, isLight ? R.color.gold_light_theme : R.color.gold_primary);
        if (btnRefresh != null) {
            btnRefresh.setBackgroundResource(fabBg);
            btnRefresh.setColorFilter(iconTint);
        }
        if (btnSettings != null) {
            btnSettings.setBackgroundResource(fabBg);
            btnSettings.setColorFilter(iconTint);
        }
        if (swipeRefresh != null) {
            swipeRefresh.setProgressBackgroundColorSchemeResource(
                    isLight ? R.color.ivory_bg : R.color.obsidian_surface);
        }
    }

    private void applyFloatingChromeVisibility() {
        boolean hidden = appPrefs.isHideFloatingChromeEnabled();
        if (nativeControlsCluster != null) {
            nativeControlsCluster.setVisibility(hidden ? View.GONE : View.VISIBLE);
        }
        if (webView != null && pageLoadedSuccessfully) {
            webView.evaluateJavascript(
                    "if(window.__zothChromeHidden){window.__zothChromeHidden(" + hidden + ");}",
                    null
            );
        }
    }

    private void updateConnectionDot(int state) {
        if (nativeStatusDot == null) return;
        int colorRes;
        switch (state) {
            case STATUS_ONLINE:
                colorRes = R.color.status_green;
                break;
            case STATUS_OFFLINE:
                colorRes = R.color.error_red;
                break;
            default:
                colorRes = R.color.gold_bright;
                break;
        }
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        bg.setColor(ContextCompat.getColor(this, colorRes));
        bg.setStroke(
                Math.max(2, (int) (1.5f * getResources().getDisplayMetrics().density)),
                ContextCompat.getColor(this, isLightTheme ? R.color.ivory_bg : R.color.obsidian_bg)
        );
        nativeStatusDot.setBackground(bg);
    }

    private void performHaptic(String kind) {
        if (!appPrefs.isHapticsEnabled() || webView == null) {
            return;
        }
        int feedback = HapticFeedbackConstants.CLOCK_TICK;
        if ("confirm".equalsIgnoreCase(kind) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            feedback = HapticFeedbackConstants.CONFIRM;
        } else if ("reject".equalsIgnoreCase(kind) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            feedback = HapticFeedbackConstants.REJECT;
        } else if ("tap".equalsIgnoreCase(kind)) {
            feedback = HapticFeedbackConstants.KEYBOARD_TAP;
        }
        webView.performHapticFeedback(feedback);
    }

    private void emitVoiceState(boolean listening, @Nullable String message) {
        String safeMsg = AppPreferences.escapeJsString(message);
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "if(window.__zothVoiceState){window.__zothVoiceState(" + listening + ", '" + safeMsg + "');}",
                        null
                );
            }
        });
    }

    private void emitVoiceTranscript(@NonNull String transcript, boolean isFinal) {
        String safe = AppPreferences.escapeJsString(transcript);
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "if(window.__zothVoiceResult){window.__zothVoiceResult('" + safe + "', " + isFinal + ");}",
                        null
                );
            }
        });
    }

    private void emitVoiceRms(float normalizedLevel) {
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "if(window.__zothVoiceRms){window.__zothVoiceRms(" + normalizedLevel + ");}",
                        null
                );
            }
        });
    }

    private void launchDirectCameraSnap() {
        if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            Toast.makeText(this, "No camera detected on this device", Toast.LENGTH_SHORT).show();
            return;
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA);
            return;
        }
        Intent takePictureIntent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        if (takePictureIntent.resolveActivity(getPackageManager()) == null) {
            Toast.makeText(this, "No camera app available", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            File cameraDir = new File(getCacheDir(), "camera");
            if (!cameraDir.exists() && !cameraDir.mkdirs()) {
                return;
            }
            String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
            File photoFile = File.createTempFile("ZOTH_SNAP_" + stamp + "_", ".jpg", cameraDir);
            Uri photoUri = FileProvider.getUriForFile(
                    this, getPackageName() + ".fileprovider", photoFile);
            pendingDirectCameraFile = photoFile;
            pendingDirectCameraUri = photoUri;
            takePictureIntent.putExtra(MediaStore.EXTRA_OUTPUT, photoUri);
            takePictureIntent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            directCameraLauncher.launch(takePictureIntent);
        } catch (Exception ex) {
            pendingDirectCameraFile = null;
            pendingDirectCameraUri = null;
            Toast.makeText(this, "Unable to open camera: " + ex.getMessage(), Toast.LENGTH_SHORT).show();
        }
    }

    private void emitTtsState(boolean speaking, @Nullable String utteranceId) {
        String safeId = AppPreferences.escapeJsString(utteranceId);
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "if(window.__zothTtsState){window.__zothTtsState(" + speaking + ", '" + safeId + "');}",
                        null
                );
            }
        });
    }

    private void startNativeVoice() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            voicePermissionLauncher.launch(Manifest.permission.RECORD_AUDIO);
            return;
        }
        if (voiceController != null) {
            performHaptic("tap");
            voiceController.startListening();
        }
    }

    private void stopNativeVoice() {
        if (voiceController != null) {
            voiceController.stopListening();
        }
    }

    private void requestTtsAudioFocus() {
        if (audioManager == null) return;
        try {
            if (ttsAudioFocusRequest == null) {
                AudioAttributes attrs = new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build();
                ttsAudioFocusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                        .setAudioAttributes(attrs)
                        .setAcceptsDelayedFocusGain(false)
                        .setOnAudioFocusChangeListener(change -> {
                            if (change == AudioManager.AUDIOFOCUS_LOSS || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
                                stopSpeakingNative();
                            }
                        })
                        .build();
            }
            audioManager.requestAudioFocus(ttsAudioFocusRequest);
        } catch (Exception ignored) {
        }
    }

    private void abandonTtsAudioFocus() {
        if (audioManager == null || ttsAudioFocusRequest == null) return;
        try {
            audioManager.abandonAudioFocusRequest(ttsAudioFocusRequest);
        } catch (Exception ignored) {
        }
    }

    private void speakTextNative(@Nullable String text, @Nullable String utteranceId) {
        if (TextUtils.isEmpty(text)) {
            return;
        }
        String trimmed = text.trim();
        if (trimmed.length() > 3500) {
            trimmed = trimmed.substring(0, 3500);
        }
        final String resolvedId = TextUtils.isEmpty(utteranceId) ? "zoth_reply" : utteranceId.trim();

        if (ttsEngine == null) {
            pendingTtsText = trimmed;
            pendingTtsUtteranceId = resolvedId;
            ttsEngine = new TextToSpeech(this, status -> {
                if (status == TextToSpeech.SUCCESS) {
                    ttsEngine.setLanguage(Locale.US);
                    ttsEngine.setSpeechRate(appPrefs.getTtsRate());
                    ttsEngine.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                        @Override
                        public void onStart(String id) {
                            emitTtsState(true, id);
                        }

                        @Override
                        public void onDone(String id) {
                            abandonTtsAudioFocus();
                            emitTtsState(false, id);
                        }

                        @Override
                        @Deprecated
                        public void onError(String id) {
                            abandonTtsAudioFocus();
                            emitTtsState(false, id);
                        }

                        @Override
                        public void onError(String id, int errorCode) {
                            abandonTtsAudioFocus();
                            emitTtsState(false, id);
                        }
                    });
                    ttsReady = true;
                    if (!TextUtils.isEmpty(pendingTtsText)) {
                        String toSpeak = pendingTtsText;
                        String toId = pendingTtsUtteranceId;
                        pendingTtsText = null;
                        requestTtsAudioFocus();
                        ttsEngine.speak(toSpeak, TextToSpeech.QUEUE_FLUSH, null, toId);
                    }
                } else {
                    abandonTtsAudioFocus();
                    emitTtsState(false, resolvedId);
                }
            });
        } else if (ttsReady) {
            requestTtsAudioFocus();
            ttsEngine.setSpeechRate(appPrefs.getTtsRate());
            ttsEngine.speak(trimmed, TextToSpeech.QUEUE_FLUSH, null, resolvedId);
        } else {
            pendingTtsText = trimmed;
            pendingTtsUtteranceId = resolvedId;
        }
    }

    private void stopSpeakingNative() {
        pendingTtsText = null;
        abandonTtsAudioFocus();
        if (ttsEngine != null) {
            try {
                ttsEngine.stop();
            } catch (Exception ignored) {
            }
        }
        emitTtsState(false, pendingTtsUtteranceId);
    }

    private void reloadOrReconnect() {
        if (webView == null) {
            return;
        }
        cancelOfflineCountdown();
        String currentUrl = webView.getUrl();
        if (offlineOverlay.getVisibility() == View.VISIBLE || hasLoadError || !pageLoadedSuccessfully
                || currentUrl == null || currentUrl.startsWith("about:") || !isNetworkAvailable()) {
            loadConfiguredServer();
        } else {
            updateConnectionDot(STATUS_LOADING);
            progressBar.setVisibility(View.VISIBLE);
            progressBar.setProgress(20);
            webView.reload();
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void configureWebView() {
        webView.setBackgroundColor(Color.parseColor("#0B0C10"));

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setTextZoom(appPrefs.getTextZoom());
        settings.setUserAgentString(settings.getUserAgentString() + USER_AGENT_SUFFIX);

        CookieManager cookieManager = CookieManager.getInstance();
        cookieManager.setAcceptCookie(true);
        cookieManager.setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new ZothNativeBridge(), "ZothNative");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                if (url != null && url.startsWith("chrome-error://")) {
                    return;
                }
                hasLoadError = false;
                updateConnectionDot(STATUS_LOADING);
                progressBar.setVisibility(View.VISIBLE);
                progressBar.setProgress(15);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progressBar.setVisibility(View.GONE);
                if (swipeRefresh != null) {
                    swipeRefresh.setRefreshing(false);
                }
                if (!hasLoadError && (url == null || !url.startsWith("chrome-error://"))) {
                    pageLoadedSuccessfully = true;
                    offlineRetryAttempt = 0;
                    cancelOfflineCountdown();
                    offlineOverlay.setVisibility(View.GONE);
                    appPrefs.markConnectedNow();
                    updateConnectionDot(STATUS_ONLINE);
                    applyFloatingChromeVisibility();

                    if (pendingSharePayloadJson != null) {
                        String payload = pendingSharePayloadJson;
                        pendingSharePayloadJson = null;
                        view.postDelayed(() -> deliverSharePayloadToWeb(payload), 350L);
                    }

                    // Flush any prompts queued while offline right into Chat
                    String queuedDrafts = appPrefs.consumeOfflineDraftsJson();
                    if (!"[]".equals(queuedDrafts)) {
                        String escapedDrafts = AppPreferences.escapeJsString(queuedDrafts);
                        view.postDelayed(() -> {
                            if (webView != null) {
                                webView.evaluateJavascript(
                                        "if(window.__zothFlushOfflineDrafts){window.__zothFlushOfflineDrafts(JSON.parse(\""
                                                + escapedDrafts + "\"));}",
                                        null
                                );
                            }
                        }, 450L);
                    }
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                // Recover gracefully if Android kills the WebView renderer under memory pressure
                pageLoadedSuccessfully = false;
                hasLoadError = true;
                runOnUiThread(() -> {
                    Toast.makeText(MainActivity.this, "Recovering Zoth Bot OS deck…", Toast.LENGTH_SHORT).show();
                    if (swipeRefresh != null && webView != null) {
                        swipeRefresh.removeView(webView);
                        try {
                            webView.destroy();
                        } catch (Exception ignored) {
                        }
                        webView = new WebView(MainActivity.this);
                        webView.setLayoutParams(new SwipeRefreshLayout.LayoutParams(
                                SwipeRefreshLayout.LayoutParams.MATCH_PARENT,
                                SwipeRefreshLayout.LayoutParams.MATCH_PARENT));
                        swipeRefresh.addView(webView);
                        configureWebView();
                        loadConfiguredServer();
                    }
                });
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    hasLoadError = true;
                    view.stopLoading();
                    progressBar.setVisibility(View.GONE);
                    if (swipeRefresh != null) {
                        swipeRefresh.setRefreshing(false);
                    }
                    String detail = error != null && error.getDescription() != null
                            ? error.getDescription().toString()
                            : "Network error";
                    showOfflineOverlay(detail);
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame() && errorResponse != null) {
                    int code = errorResponse.getStatusCode();
                    if (code == 502 || code == 503 || code == 504) {
                        hasLoadError = true;
                        progressBar.setVisibility(View.GONE);
                        if (swipeRefresh != null) {
                            swipeRefresh.setRefreshing(false);
                        }
                        showOfflineOverlay("HTTP " + code + " — Server unavailable");
                    }
                }
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (request == null || request.getUrl() == null) {
                    return false;
                }
                Uri target = request.getUrl();
                String scheme = target.getScheme();
                if (scheme == null) {
                    return false;
                }
                if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) {
                    openExternalUri(target);
                    return true;
                }
                if (AppPreferences.isSameOrigin(target, appPrefs.getServerUrl())) {
                    return false;
                }
                openExternalUri(target);
                return true;
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                if (newProgress >= 100) {
                    progressBar.setVisibility(View.GONE);
                } else {
                    progressBar.setVisibility(View.VISIBLE);
                    progressBar.setProgress(newProgress);
                }
            }

            @Override
            public boolean onShowFileChooser(
                    WebView webView,
                    ValueCallback<Uri[]> filePathCallback,
                    FileChooserParams fileChooserParams) {

                if (pendingFilePathCallback != null) {
                    pendingFilePathCallback.onReceiveValue(null);
                    pendingFilePathCallback = null;
                }
                clearPendingCameraState();
                pendingFilePathCallback = filePathCallback;

                Intent contentIntent = new Intent(Intent.ACTION_GET_CONTENT);
                contentIntent.addCategory(Intent.CATEGORY_OPENABLE);
                contentIntent.setType("*/*");

                String[] mimeTypes = new String[0];
                if (fileChooserParams != null) {
                    if (fileChooserParams.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                        contentIntent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                    }
                    mimeTypes = resolveMimeTypes(fileChooserParams.getAcceptTypes());
                    if (mimeTypes.length == 1) {
                        contentIntent.setType(mimeTypes[0]);
                    } else if (mimeTypes.length > 1) {
                        contentIntent.setType("*/*");
                        contentIntent.putExtra(Intent.EXTRA_MIME_TYPES, mimeTypes);
                    }
                }

                Intent chooser = Intent.createChooser(contentIntent, "Select file, photo, or camera");
                if (shouldOfferCamera(mimeTypes)
                        && getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
                    Intent cameraIntent = createCameraCaptureIntent();
                    if (cameraIntent != null) {
                        chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[]{cameraIntent});
                    }
                }

                try {
                    fileUploadLauncher.launch(chooser);
                    return true;
                } catch (ActivityNotFoundException e) {
                    pendingFilePathCallback = null;
                    clearPendingCameraState();
                    Toast.makeText(MainActivity.this, "No file picker available", Toast.LENGTH_SHORT).show();
                    return false;
                }
            }

            @Override
            public void onPermissionRequest(PermissionRequest request) {
                if (request == null) {
                    return;
                }
                runOnUiThread(() -> {
                    String[] resources = request.getResources();
                    if (resources == null || resources.length == 0) {
                        request.deny();
                        return;
                    }

                    List<String> neededPerms = new ArrayList<>();
                    List<String> alreadyGrantedResources = new ArrayList<>();
                    for (String res : resources) {
                        if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)) {
                            if (ContextCompat.checkSelfPermission(MainActivity.this, Manifest.permission.RECORD_AUDIO)
                                    == PackageManager.PERMISSION_GRANTED) {
                                alreadyGrantedResources.add(res);
                            } else {
                                neededPerms.add(Manifest.permission.RECORD_AUDIO);
                            }
                        } else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(res)) {
                            if (ContextCompat.checkSelfPermission(MainActivity.this, Manifest.permission.CAMERA)
                                    == PackageManager.PERMISSION_GRANTED) {
                                alreadyGrantedResources.add(res);
                            } else {
                                neededPerms.add(Manifest.permission.CAMERA);
                            }
                        }
                    }

                    if (neededPerms.isEmpty()) {
                        if (!alreadyGrantedResources.isEmpty()) {
                            request.grant(alreadyGrantedResources.toArray(new String[0]));
                        } else {
                            request.deny();
                        }
                        return;
                    }

                    if (pendingPermissionRequest != null) {
                        pendingPermissionRequest.deny();
                    }
                    pendingPermissionRequest = request;
                    mediaPermissionsLauncher.launch(neededPerms.toArray(new String[0]));
                });
            }

            @Override
            public void onPermissionRequestCanceled(PermissionRequest request) {
                runOnUiThread(() -> {
                    if (pendingPermissionRequest != null && pendingPermissionRequest == request) {
                        pendingPermissionRequest = null;
                    }
                });
            }
        });

        webView.setDownloadListener((url, userAgent, contentDisposition, mimetype, contentLength) -> {
            if (TextUtils.isEmpty(url)) {
                return;
            }
            if (url.startsWith("http://") || url.startsWith("https://")) {
                boolean queued = ZothDownloadHelper.enqueueHttpDownload(
                        this, url, contentDisposition, mimetype, appPrefs.getAuthToken(), appPrefs.getServerUrl());
                if (queued) {
                    Toast.makeText(this, "Downloading to Downloads/ZothBotOS…", Toast.LENGTH_SHORT).show();
                    return;
                }
            }
            if (!url.startsWith("blob:")) {
                openExternalUri(Uri.parse(url));
            }
        });
    }

    private boolean shouldOfferCamera(String[] mimeTypes) {
        if (mimeTypes == null || mimeTypes.length == 0) {
            return true;
        }
        for (String mime : mimeTypes) {
            if (mime == null) continue;
            if ("*/*".equals(mime) || mime.startsWith("image/")) {
                return true;
            }
        }
        return false;
    }

    @Nullable
    private Intent createCameraCaptureIntent() {
        Intent takePictureIntent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        if (takePictureIntent.resolveActivity(getPackageManager()) == null) {
            return null;
        }
        try {
            File cameraDir = new File(getCacheDir(), "camera");
            if (!cameraDir.exists() && !cameraDir.mkdirs()) {
                return null;
            }
            String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
            File photoFile = File.createTempFile("ZOTH_" + stamp + "_", ".jpg", cameraDir);
            Uri photoUri = FileProvider.getUriForFile(
                    this,
                    getPackageName() + ".fileprovider",
                    photoFile);
            pendingCameraFile = photoFile;
            pendingCameraUri = photoUri;
            takePictureIntent.putExtra(MediaStore.EXTRA_OUTPUT, photoUri);
            takePictureIntent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            return takePictureIntent;
        } catch (IOException | IllegalArgumentException e) {
            clearPendingCameraState();
            return null;
        }
    }

    private void clearPendingCameraState() {
        pendingCameraUri = null;
        pendingCameraFile = null;
    }

    private String[] resolveMimeTypes(@Nullable String[] acceptTypes) {
        if (acceptTypes == null || acceptTypes.length == 0) {
            return new String[0];
        }
        List<String> valid = new ArrayList<>();
        MimeTypeMap map = MimeTypeMap.getSingleton();
        for (String raw : acceptTypes) {
            if (raw == null) continue;
            for (String token : raw.split(",")) {
                String trimmed = token.trim();
                if (trimmed.isEmpty()) continue;
                if (trimmed.contains("/")) {
                    valid.add(trimmed);
                } else if (trimmed.startsWith(".")) {
                    String ext = trimmed.substring(1).toLowerCase(Locale.US);
                    String mime = map.getMimeTypeFromExtension(ext);
                    if (mime != null) {
                        valid.add(mime);
                    }
                }
            }
        }
        return valid.toArray(new String[0]);
    }

    private void openExternalUri(Uri uri) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri));
        } catch (ActivityNotFoundException ignored) {
            Toast.makeText(this, "Cannot open link", Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP
                && appPrefs != null
                && appPrefs.isVolumeKeyVoiceEnabled()
                && pageLoadedSuccessfully
                && webView != null
                && (offlineOverlay == null || offlineOverlay.getVisibility() != View.VISIBLE)) {
            if (event.getRepeatCount() == 0) {
                volumeUpLongPressHandled = false;
                event.startTracking();
            }
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public boolean onKeyLongPress(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP
                && appPrefs != null
                && appPrefs.isVolumeKeyVoiceEnabled()
                && pageLoadedSuccessfully
                && webView != null) {
            volumeUpLongPressHandled = true;
            performHaptic("confirm");
            webView.evaluateJavascript(
                    "if(window.__zothKeyboardAction){window.__zothKeyboardAction('voice-loop');}",
                    null
            );
            return true;
        }
        return super.onKeyLongPress(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP
                && appPrefs != null
                && appPrefs.isVolumeKeyVoiceEnabled()
                && pageLoadedSuccessfully
                && (offlineOverlay == null || offlineOverlay.getVisibility() != View.VISIBLE)) {
            if (!volumeUpLongPressHandled && audioManager != null) {
                audioManager.adjustStreamVolume(
                        AudioManager.STREAM_MUSIC,
                        AudioManager.ADJUST_RAISE,
                        AudioManager.FLAG_SHOW_UI
                );
            }
            volumeUpLongPressHandled = false;
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event != null && event.getAction() == KeyEvent.ACTION_DOWN && pageLoadedSuccessfully && webView != null) {
            int keyCode = event.getKeyCode();
            if (keyCode == KeyEvent.KEYCODE_F5) {
                reloadOrReconnect();
                return true;
            }
            if (event.isCtrlPressed()) {
                String action = null;
                switch (keyCode) {
                    case KeyEvent.KEYCODE_K:
                    case KeyEvent.KEYCODE_SLASH:
                        action = "slash-palette";
                        break;
                    case KeyEvent.KEYCODE_1:
                        action = "tab:chat";
                        break;
                    case KeyEvent.KEYCODE_2:
                        action = "tab:hud";
                        break;
                    case KeyEvent.KEYCODE_3:
                        action = "tab:bots";
                        break;
                    case KeyEvent.KEYCODE_4:
                        action = "tab:bolt";
                        break;
                    case KeyEvent.KEYCODE_5:
                        action = "tab:convos";
                        break;
                    case KeyEvent.KEYCODE_6:
                        action = "tab:social";
                        break;
                    case KeyEvent.KEYCODE_7:
                        action = "tab:cove";
                        break;
                    case KeyEvent.KEYCODE_8:
                        action = "tab:system";
                        break;
                    case KeyEvent.KEYCODE_N:
                        action = "new-thread";
                        break;
                    case KeyEvent.KEYCODE_B:
                        action = "toggle-deck";
                        break;
                    case KeyEvent.KEYCODE_R:
                        reloadOrReconnect();
                        return true;
                    case KeyEvent.KEYCODE_M:
                        if (event.isShiftPressed()) action = "toggle-voice";
                        break;
                    case KeyEvent.KEYCODE_E:
                        if (event.isShiftPressed()) action = "cycle-engine";
                        break;
                    default:
                        break;
                }
                if (action != null) {
                    String safe = AppPreferences.escapeJsString(action);
                    webView.evaluateJavascript(
                            "if(window.__zothKeyboardAction){window.__zothKeyboardAction('" + safe + "');}",
                            null
                    );
                    return true;
                }
            }
        }
        return super.dispatchKeyEvent(event);
    }

    private void configureBackNavigation() {
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE) {
                    handleDoubleBackExit();
                    return;
                }
                if (webView != null && pageLoadedSuccessfully) {
                    webView.evaluateJavascript(
                            "(function(){try{return (typeof window.__zothHandleAndroidBack==='function' && window.__zothHandleAndroidBack()) ? '1' : '0';}catch(e){return '0';}})()",
                            result -> {
                                if (result != null && result.contains("1")) {
                                    performHaptic("tick");
                                    return;
                                }
                                if (webView.canGoBack()) {
                                    webView.goBack();
                                } else {
                                    handleDoubleBackExit();
                                }
                            }
                    );
                    return;
                }
                handleDoubleBackExit();
            }
        });
    }

    private void handleDoubleBackExit() {
        long now = System.currentTimeMillis();
        if (now - lastBackPressedMs < DOUBLE_BACK_EXIT_WINDOW_MS) {
            finish();
        } else {
            lastBackPressedMs = now;
            Toast.makeText(
                    MainActivity.this,
                    R.string.toast_back_again,
                    Toast.LENGTH_SHORT
            ).show();
        }
    }

    private void loadConfiguredServer() {
        loadUrlWithAuth(appPrefs.getServerUrl());
    }

    private void loadUrlWithAuth(String url) {
        if (!isNetworkAvailable()) {
            hasLoadError = true;
            showOfflineOverlay("Device is offline");
            return;
        }
        hasLoadError = false;
        cancelOfflineCountdown();
        offlineOverlay.setVisibility(View.GONE);
        updateConnectionDot(STATUS_LOADING);
        String token = appPrefs.getAuthToken();
        if (!TextUtils.isEmpty(token)) {
            Map<String, String> headers = new HashMap<>();
            headers.put("Authorization", "Bearer " + token);
            headers.put("X-Zoth-Token", token);
            webView.loadUrl(url, headers);
        } else {
            webView.loadUrl(url);
        }
    }

    private boolean isNetworkAvailable() {
        if (connectivityManager == null) return true;
        Network active = connectivityManager.getActiveNetwork();
        if (active == null) return false;
        NetworkCapabilities caps = connectivityManager.getNetworkCapabilities(active);
        return caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
    }

    private void updateOfflineNetworkBanner() {
        if (offlineVpnStatus == null) return;
        boolean vpnOn = isVpnCurrentlyActive();
        String transport = getTransportLabel();
        offlineVpnStatus.setText("Tailscale VPN: " + (vpnOn ? "ACTIVE" : "OFF") + "  ·  " + transport);
        offlineVpnStatus.setTextColor(ContextCompat.getColor(
                this, vpnOn ? R.color.status_green : R.color.gold_bright));
        if (btnOpenTailscale != null) {
            boolean showTs = isTailscaleInstalled() && !vpnOn;
            btnOpenTailscale.setVisibility(showTs ? View.VISIBLE : View.GONE);
        }
    }

    private void cancelOfflineCountdown() {
        if (webView != null) {
            webView.removeCallbacks(offlineCountdownTickRunnable);
        }
        if (offlineCountdownText != null) {
            offlineCountdownText.setVisibility(View.GONE);
        }
    }

    private void refreshOfflineDraftCountBadge() {
        if (offlineDraftCountText == null) return;
        int n = appPrefs.getOfflineDrafts().size();
        if (n > 0) {
            offlineDraftCountText.setText(n + " queued");
            offlineDraftCountText.setVisibility(View.VISIBLE);
        } else {
            offlineDraftCountText.setVisibility(View.GONE);
        }
    }

    private void refreshOfflineSnapshotCard() {
        if (offlineSnapshotCard == null || offlineSnapshotBody == null) return;
        String body = appPrefs.getOfflineSnapshotBody();
        String meta = appPrefs.getOfflineSnapshotMeta();
        if (!TextUtils.isEmpty(body)) {
            if (offlineSnapshotMeta != null) {
                offlineSnapshotMeta.setText(meta);
                offlineSnapshotMeta.setVisibility(TextUtils.isEmpty(meta) ? View.GONE : View.VISIBLE);
            }
            offlineSnapshotBody.setText(body);
            offlineSnapshotCard.setVisibility(View.VISIBLE);
        } else {
            offlineSnapshotCard.setVisibility(View.GONE);
        }
    }

    private void showOfflineOverlay(@Nullable String detail) {
        updateConnectionDot(STATUS_OFFLINE);
        appPrefs.setLastError(detail);
        offlineUrlText.setText(appPrefs.getServerUrl());
        updateOfflineNetworkBanner();
        refreshOfflineDraftCountBadge();
        refreshOfflineSnapshotCard();

        if (!TextUtils.isEmpty(detail)) {
            offlineErrorDetail.setText(detail);
            offlineErrorDetail.setVisibility(View.VISIBLE);
        } else {
            offlineErrorDetail.setVisibility(View.GONE);
        }
        offlineOverlay.setVisibility(View.VISIBLE);
        offlineOverlay.bringToFront();

        // Schedule bounded auto-retry countdown (5s -> 10s -> 20s) when network is present
        cancelOfflineCountdown();
        if (isNetworkAvailable() && offlineRetryAttempt < 3 && webView != null) {
            int[] delays = {5, 10, 20};
            offlineCountdownSec = delays[Math.min(offlineRetryAttempt, delays.length - 1)];
            offlineRetryAttempt++;
            if (offlineCountdownText != null) {
                offlineCountdownText.setText("Auto-retry in " + offlineCountdownSec + "s…");
                offlineCountdownText.setVisibility(View.VISIBLE);
            }
            webView.postDelayed(offlineCountdownTickRunnable, 1000L);
        }
    }

    @NonNull
    private String getWebViewVersionLabel() {
        try {
            PackageInfo pkg = WebView.getCurrentWebViewPackage();
            if (pkg != null && pkg.versionName != null) {
                return pkg.versionName;
            }
        } catch (Exception ignored) {
        }
        return "System";
    }

    private void showSettingsDialog() {
        View view = LayoutInflater.from(this).inflate(R.layout.dialog_server_settings, null);
        TextView diagSummary = view.findViewById(R.id.settingsDiagSummary);
        TextView pingResult = view.findViewById(R.id.settingsPingResult);
        Button btnTest = view.findViewById(R.id.btnTestConnection);
        Button btnTailscale = view.findViewById(R.id.btnSettingsTailscale);
        EditText inputUrl = view.findViewById(R.id.inputServerUrl);
        LinearLayout savedServersContainer = view.findViewById(R.id.savedServersContainer);
        Button btnPresetTailnet = view.findViewById(R.id.btnPresetTailnet);
        Button btnPresetLocal = view.findViewById(R.id.btnPresetLocal);
        EditText inputToken = view.findViewById(R.id.inputAuthToken);
        Button btnPasteToken = view.findViewById(R.id.btnPasteToken);
        SwitchCompat switchHaptics = view.findViewById(R.id.switchHaptics);
        SwitchCompat switchKeepScreen = view.findViewById(R.id.switchKeepScreen);
        SwitchCompat switchBgAlerts = view.findViewById(R.id.switchBgAlerts);
        SwitchCompat switchAutoRead = view.findViewById(R.id.switchAutoRead);
        SwitchCompat switchPullRefresh = view.findViewById(R.id.switchPullRefresh);
        SwitchCompat switchAppLock = view.findViewById(R.id.switchAppLock);
        SwitchCompat switchHideChrome = view.findViewById(R.id.switchHideChrome);
        SwitchCompat switchVolumeVoice = view.findViewById(R.id.switchVolumeVoice);
        TextView labelTtsRate = view.findViewById(R.id.labelTtsRate);
        SeekBar seekTtsRate = view.findViewById(R.id.seekTtsRate);
        TextView labelTextZoom = view.findViewById(R.id.labelTextZoom);
        SeekBar seekTextZoom = view.findViewById(R.id.seekTextZoom);
        Button btnClearCache = view.findViewById(R.id.btnClearCache);
        Button btnCheckOta = view.findViewById(R.id.btnCheckOta);
        Button btnCopyDiag = view.findViewById(R.id.btnCopyDiag);

        // Populate saved server history chips
        if (savedServersContainer != null) {
            savedServersContainer.removeAllViews();
            float density = getResources().getDisplayMetrics().density;
            List<String> saved = appPrefs.getSavedServers();
            for (String srv : saved) {
                Button chip = new Button(this);
                String label = srv.replace("https://", "").replace("http://", "");
                if (label.length() > 26) label = label.substring(0, 25) + "…";
                chip.setText(label);
                chip.setAllCaps(false);
                chip.setTextSize(11f);
                chip.setTextColor(ContextCompat.getColor(
                        this, srv.equals(appPrefs.getServerUrl()) ? R.color.gold_bright : R.color.text_secondary));
                chip.setBackgroundResource(R.drawable.bg_btn_outline);
                int padH = (int) (10 * density);
                int padV = (int) (4 * density);
                chip.setPadding(padH, padV, padH, padV);
                chip.setMinHeight(0);
                chip.setMinimumHeight((int) (30 * density));
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.WRAP_CONTENT, (int) (30 * density));
                lp.setMarginEnd((int) (6 * density));
                chip.setLayoutParams(lp);
                chip.setOnClickListener(v -> inputUrl.setText(srv));
                savedServersContainer.addView(chip);
            }
        }

        String diagText = "Shell v" + APP_VERSION_NAME + " (code " + APP_VERSION_CODE + ")"
                + " · Android " + Build.VERSION.RELEASE
                + "\nWebView " + getWebViewVersionLabel()
                + " · VPN: " + (isVpnCurrentlyActive() ? "ON" : "OFF")
                + " (" + getTransportLabel() + ")";
        diagSummary.setText(diagText);

        inputUrl.setText(appPrefs.getServerUrl());
        inputToken.setText(appPrefs.getAuthToken());

        switchHaptics.setChecked(appPrefs.isHapticsEnabled());
        switchKeepScreen.setChecked(appPrefs.isKeepScreenOnEnabled());
        switchBgAlerts.setChecked(appPrefs.isBgNotificationsEnabled());
        switchAutoRead.setChecked(appPrefs.isAutoReadRepliesEnabled());
        switchPullRefresh.setChecked(appPrefs.isPullToRefreshEnabled());
        switchAppLock.setChecked(appPrefs.isAppLockEnabled());
        if (switchHideChrome != null) {
            switchHideChrome.setChecked(appPrefs.isHideFloatingChromeEnabled());
        }
        if (switchVolumeVoice != null) {
            switchVolumeVoice.setChecked(appPrefs.isVolumeKeyVoiceEnabled());
        }

        float currentRate = appPrefs.getTtsRate();
        int initialProgress = Math.max(0, Math.min(14, Math.round((currentRate - 0.6f) * 10f)));
        seekTtsRate.setProgress(initialProgress);
        labelTtsRate.setText(String.format(Locale.US, "%.1fx", 0.6f + initialProgress * 0.1f));
        seekTtsRate.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                float rate = 0.6f + progress * 0.1f;
                labelTtsRate.setText(String.format(Locale.US, "%.1fx", rate));
            }

            @Override
            public void onStartTrackingTouch(SeekBar seekBar) {
            }

            @Override
            public void onStopTrackingTouch(SeekBar seekBar) {
            }
        });

        int currentZoom = appPrefs.getTextZoom();
        int initialZoomProgress = Math.max(0, Math.min(9, (currentZoom - 85) / 5));
        if (seekTextZoom != null && labelTextZoom != null) {
            seekTextZoom.setProgress(initialZoomProgress);
            labelTextZoom.setText(String.format(Locale.US, "%d%%", 85 + initialZoomProgress * 5));
            seekTextZoom.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
                @Override
                public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                    labelTextZoom.setText(String.format(Locale.US, "%d%%", 85 + progress * 5));
                }

                @Override
                public void onStartTrackingTouch(SeekBar seekBar) {
                }

                @Override
                public void onStopTrackingTouch(SeekBar seekBar) {
                }
            });
        }

        btnPresetTailnet.setOnClickListener(v -> inputUrl.setText(AppPreferences.DEFAULT_SERVER_URL));
        btnPresetLocal.setOnClickListener(v -> inputUrl.setText(AppPreferences.LOCAL_ADB_URL));
        btnPasteToken.setOnClickListener(v -> {
            String clip = readClipboardText();
            if (!TextUtils.isEmpty(clip)) {
                inputToken.setText(clip.trim());
                Toast.makeText(this, "Pasted token from clipboard", Toast.LENGTH_SHORT).show();
            } else {
                Toast.makeText(this, "Clipboard is empty", Toast.LENGTH_SHORT).show();
            }
        });

        btnTailscale.setVisibility(isTailscaleInstalled() ? View.VISIBLE : View.GONE);
        btnTailscale.setOnClickListener(v -> openTailscaleApp());

        btnTest.setOnClickListener(v -> {
            String candidate = AppPreferences.normalizeServerUrl(inputUrl.getText().toString());
            String tok = inputToken.getText().toString().trim();
            pingResult.setVisibility(View.VISIBLE);
            pingResult.setTextColor(ContextCompat.getColor(this, R.color.gold_bright));
            pingResult.setText("Probing " + candidate + "/health …");
            btnTest.setEnabled(false);
            probeServerHealthAsync(candidate, tok, (ok, summary) -> runOnUiThread(() -> {
                btnTest.setEnabled(true);
                pingResult.setTextColor(ContextCompat.getColor(
                        this, ok ? R.color.status_green : R.color.error_red));
                pingResult.setText(summary);
            }));
        });

        switchBgAlerts.setOnCheckedChangeListener((btn, checked) -> {
            if (checked && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                    && !notificationHelper.canPostNotifications()) {
                notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS);
            }
        });

        AlertDialog dialog = new AlertDialog.Builder(this, R.style.Theme_ZothBotOS_Dialog)
                .setTitle(R.string.settings_title)
                .setView(view)
                .setPositiveButton(R.string.action_save, (d, which) -> {
                    String previousUrl = appPrefs.getServerUrl();
                    String previousToken = appPrefs.getAuthToken();
                    String newUrl = AppPreferences.normalizeServerUrl(inputUrl.getText().toString());
                    String newToken = inputToken.getText().toString().trim();

                    appPrefs.setServerUrl(newUrl);
                    appPrefs.setAuthToken(newToken);
                    appPrefs.setHapticsEnabled(switchHaptics.isChecked());
                    appPrefs.setKeepScreenOnEnabled(switchKeepScreen.isChecked());
                    appPrefs.setBgNotificationsEnabled(switchBgAlerts.isChecked());
                    appPrefs.setAutoReadRepliesEnabled(switchAutoRead.isChecked());
                    appPrefs.setPullToRefreshEnabled(switchPullRefresh.isChecked());
                    appPrefs.setAppLockEnabled(switchAppLock.isChecked());
                    if (switchHideChrome != null) {
                        appPrefs.setHideFloatingChromeEnabled(switchHideChrome.isChecked());
                        applyFloatingChromeVisibility();
                    }
                    if (switchVolumeVoice != null) {
                        appPrefs.setVolumeKeyVoiceEnabled(switchVolumeVoice.isChecked());
                    }
                    appPrefs.setTtsRate(0.6f + seekTtsRate.getProgress() * 0.1f);
                    if (seekTextZoom != null) {
                        int zoomPct = 85 + seekTextZoom.getProgress() * 5;
                        appPrefs.setTextZoom(zoomPct);
                        if (webView != null) {
                            webView.getSettings().setTextZoom(zoomPct);
                        }
                    }

                    if (!newUrl.equals(previousUrl) || !newToken.equals(previousToken)
                            || offlineOverlay.getVisibility() == View.VISIBLE) {
                        offlineRetryAttempt = 0;
                        loadConfiguredServer();
                    } else if (webView != null) {
                        String prefsJson = AppPreferences.escapeJsString(appPrefs.toJsonString());
                        webView.evaluateJavascript(
                                "if(window.__zothNativePrefsUpdated){window.__zothNativePrefsUpdated(JSON.parse(\""
                                        + prefsJson + "\"));}",
                                null
                        );
                        Toast.makeText(this, "Native preferences saved", Toast.LENGTH_SHORT).show();
                    }
                })
                .setNeutralButton(R.string.action_reset, (d, which) -> {
                    appPrefs.resetServerDefaults();
                    offlineRetryAttempt = 0;
                    loadConfiguredServer();
                })
                .setNegativeButton(R.string.action_cancel, null)
                .create();

        btnClearCache.setOnClickListener(v -> {
            if (webView != null) {
                webView.clearCache(true);
            }
            Toast.makeText(this, "WebView cache cleared — reloading…", Toast.LENGTH_SHORT).show();
            dialog.dismiss();
            reloadOrReconnect();
        });

        btnCheckOta.setOnClickListener(v -> {
            dialog.dismiss();
            if (webView != null && pageLoadedSuccessfully) {
                deliverShortcutToWeb("system", null, false, null);
                webView.evaluateJavascript(
                        "if(window.__zothCheckOtaFromNative){window.__zothCheckOtaFromNative();}",
                        null
                );
            } else {
                loadUrlWithAuth(Uri.parse(appPrefs.getServerUrl()).buildUpon()
                        .appendQueryParameter("tab", "system").build().toString());
            }
        });

        if (btnCopyDiag != null) {
            btnCopyDiag.setOnClickListener(v -> {
                String report = AppPreferences.formatDiagnosticsReport(
                        APP_VERSION_NAME,
                        APP_VERSION_CODE,
                        Build.VERSION.RELEASE,
                        Build.VERSION.SDK_INT,
                        getWebViewVersionLabel(),
                        appPrefs.getServerUrl(),
                        isVpnCurrentlyActive(),
                        getTransportLabel(),
                        appPrefs.getLastError()
                );
                copyToClipboard(report);
                Toast.makeText(this, "Diagnostics copied to clipboard", Toast.LENGTH_SHORT).show();
            });
        }

        dialog.show();
    }

    private interface HealthProbeCallback {
        void onResult(boolean ok, @NonNull String summary);
    }

    private void probeServerHealthAsync(
            @NonNull String serverBase,
            @Nullable String authToken,
            @NonNull HealthProbeCallback callback) {
        new Thread(() -> {
            long startMs = System.currentTimeMillis();
            HttpURLConnection conn = null;
            try {
                URL url = new URL(serverBase + "/health");
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(6000);
                conn.setReadTimeout(6000);
                if (!TextUtils.isEmpty(authToken)) {
                    conn.setRequestProperty("Authorization", "Bearer " + authToken);
                    conn.setRequestProperty("X-Zoth-Token", authToken);
                }
                int code = conn.getResponseCode();
                long rtt = System.currentTimeMillis() - startMs;
                InputStream in = (code >= 200 && code < 300) ? conn.getInputStream() : conn.getErrorStream();
                StringBuilder sb = new StringBuilder();
                if (in != null) {
                    try (BufferedReader br = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
                        String line;
                        while ((line = br.readLine()) != null) sb.append(line);
                    }
                }
                if (code >= 200 && code < 300) {
                    String ver = "";
                    try {
                        JSONObject json = new JSONObject(sb.toString());
                        ver = json.optString("version", "");
                    } catch (Exception ignored) {
                    }
                    String suffix = ver.isEmpty() ? "" : " · Host v" + ver;
                    callback.onResult(true, "✓ HTTP " + code + suffix + " · " + rtt + " ms");
                } else {
                    callback.onResult(false, "✗ HTTP " + code + " (" + rtt + " ms)");
                }
            } catch (Exception ex) {
                long rtt = System.currentTimeMillis() - startMs;
                callback.onResult(false, "✗ Unreachable (" + rtt + " ms): " + ex.getMessage());
            } finally {
                if (conn != null) conn.disconnect();
            }
        }, "zoth-health-probe").start();
    }

    private void copyToClipboard(@Nullable String text) {
        if (text == null) return;
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null) {
            cm.setPrimaryClip(ClipData.newPlainText("Zoth Bot OS", text));
        }
    }

    @NonNull
    private String readClipboardText() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null && cm.hasPrimaryClip() && cm.getPrimaryClip() != null
                && cm.getPrimaryClip().getItemCount() > 0) {
            CharSequence seq = cm.getPrimaryClip().getItemAt(0).coerceToText(this);
            if (seq != null) {
                return seq.toString();
            }
        }
        return "";
    }

    private void cleanupOldCachedApks() {
        new Thread(() -> {
            try {
                File updatesDir = new File(getCacheDir(), "updates");
                if (updatesDir.isDirectory()) {
                    File[] files = updatesDir.listFiles();
                    if (files != null) {
                        long cutoff = System.currentTimeMillis() - 600_000L; // keep fresh 10min files
                        for (File f : files) {
                            if (f.isFile() && f.lastModified() < cutoff) {
                                //noinspection ResultOfMethodCallIgnored
                                f.delete();
                            }
                        }
                    }
                }
            } catch (Exception ignored) {
            }
        }, "zoth-apk-cleanup").start();
    }

    private void maybePromptDeviceLock() {
        if (!appPrefs.isAppLockEnabled()) {
            return;
        }
        long elapsed = lastBackgroundMs > 0 ? (System.currentTimeMillis() - lastBackgroundMs) : Long.MAX_VALUE;
        if (isUnlockedForSession && elapsed < APP_LOCK_GRACE_MS) {
            return;
        }
        KeyguardManager km = (KeyguardManager) getSystemService(Context.KEYGUARD_SERVICE);
        if (km == null || !km.isDeviceSecure()) {
            return;
        }
        @SuppressWarnings("deprecation")
        Intent confirm = km.createConfirmDeviceCredentialIntent(
                "Unlock Zoth Bot OS",
                "Verify device PIN or biometric to access your Command Deck"
        );
        if (confirm != null) {
            isUnlockedForSession = false;
            deviceLockLauncher.launch(confirm);
        }
    }

    @Override
    protected void onStart() {
        super.onStart();
        registerNetworkCallback();
        if (!localStopReceiverRegistered) {
            try {
                IntentFilter filter = new IntentFilter(ZothActionReceiver.ACTION_LOCAL_STOP_RUN);
                ContextCompat.registerReceiver(this, localStopRunReceiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED);
                localStopReceiverRegistered = true;
            } catch (Exception ignored) {
                localStopReceiverRegistered = false;
            }
        }
    }

    @Override
    protected void onStop() {
        unregisterNetworkCallback();
        if (localStopReceiverRegistered) {
            try {
                unregisterReceiver(localStopRunReceiver);
            } catch (Exception ignored) {
            } finally {
                localStopReceiverRegistered = false;
            }
        }
        cancelOfflineCountdown();
        lastBackgroundMs = System.currentTimeMillis();
        if (webView != null) {
            webView.removeCallbacks(autoReconnectRunnable);
        }
        super.onStop();
    }

    @Override
    protected void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) {
            webView.saveState(outState);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        isInForeground = true;
        notificationHelper.cancelLiveStreamingNotification();
        maybePromptDeviceLock();
        if (webView != null) {
            webView.onResume();
        }
    }

    @Override
    protected void onPause() {
        isInForeground = false;
        if (isStreamJobActive && appPrefs.isBgNotificationsEnabled() && notificationHelper.canPostNotifications()) {
            ZothKeepAliveService.start(this, activeStreamEngine, activeStreamLabel, activeStreamJobId);
        }
        if (webView != null) {
            webView.onPause();
        }
        super.onPause();
    }

    @Override
    public void onTrimMemory(int level) {
        super.onTrimMemory(level);
        if (level >= TRIM_MEMORY_UI_HIDDEN && webView != null) {
            try {
                webView.clearCache(false);
            } catch (Exception ignored) {
            }
        }
    }

    @Override
    protected void onDestroy() {
        abandonTtsAudioFocus();
        unregisterNetworkCallback();
        cancelOfflineCountdown();
        if (voiceController != null) {
            voiceController.destroy();
            voiceController = null;
        }
        if (pendingFilePathCallback != null) {
            pendingFilePathCallback.onReceiveValue(null);
            pendingFilePathCallback = null;
        }
        clearPendingCameraState();
        if (pendingPermissionRequest != null) {
            pendingPermissionRequest.deny();
            pendingPermissionRequest = null;
        }
        if (webView != null) {
            webView.removeCallbacks(autoReconnectRunnable);
            webView.removeCallbacks(vpnReconnectRunnable);
            webView.destroy();
        }
        if (ttsEngine != null) {
            try {
                ttsEngine.stop();
                ttsEngine.shutdown();
            } catch (Exception ignored) {
            }
            ttsEngine = null;
        }
        super.onDestroy();
    }

    private void emitUpdateProgress(int percent, String status) {
        String safeStatus = AppPreferences.escapeJsString(status);
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "if(window.__zothUpdateProgress){window.__zothUpdateProgress(" + percent + ", '" + safeStatus + "');}",
                        null
                );
            }
        });
    }

    private void downloadAndInstallApk(String rawUrl, @Nullable String expectedShaPrefix) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !getPackageManager().canRequestPackageInstalls()) {
            runOnUiThread(() -> {
                Toast.makeText(
                        this,
                        "Allow 'Install unknown apps' for Zoth Bot OS, then tap Update again.",
                        Toast.LENGTH_LONG
                ).show();
                try {
                    Intent permIntent = new Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + getPackageName())
                    );
                    startActivity(permIntent);
                } catch (Exception ignored) {
                }
            });
            emitUpdateProgress(-1, "Enable 'Install unknown apps' for Zoth Bot OS, then tap Update again.");
            return;
        }

        String resolvedUrl = rawUrl != null ? rawUrl.trim() : "";
        if (resolvedUrl.isEmpty()) {
            emitUpdateProgress(-1, "Missing APK update URL.");
            return;
        }
        if (resolvedUrl.startsWith("/")) {
            resolvedUrl = appPrefs.getServerUrl() + resolvedUrl;
        }
        Uri updateUri = Uri.parse(resolvedUrl);
        if (!AppPreferences.isTrustedTailnetUpdateOrigin(updateUri, appPrefs.getServerUrl())) {
            emitUpdateProgress(-1, "Blocked untrusted APK update origin.");
            return;
        }

        final String finalUrl = resolvedUrl;
        emitUpdateProgress(5, "Connecting to Zoth Bot OS host…");
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                File updatesDir = new File(getCacheDir(), "updates");
                if (!updatesDir.exists() && !updatesDir.mkdirs()) {
                    throw new IOException("Unable to create cache/updates directory");
                }
                File apkFile = new File(updatesDir, "zoth-bot-os-update.apk");

                URL url = new URL(finalUrl);
                conn = (HttpURLConnection) url.openConnection();
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(30000);
                conn.setInstanceFollowRedirects(false);
                String token = appPrefs.getAuthToken();
                if (!TextUtils.isEmpty(token) && AppPreferences.isSameOrigin(updateUri, appPrefs.getServerUrl())) {
                    conn.setRequestProperty("Authorization", "Bearer " + token);
                    conn.setRequestProperty("X-Zoth-Token", token);
                }
                int code = conn.getResponseCode();
                if (code < 200 || code >= 300) {
                    throw new IOException("APK download failed (HTTP " + code + ")");
                }

                long total = conn.getContentLengthLong();
                long downloaded = 0L;
                int lastPct = 5;
                MessageDigest digest = MessageDigest.getInstance("SHA-256");

                try (InputStream in = conn.getInputStream();
                     FileOutputStream out = new FileOutputStream(apkFile)) {
                    byte[] buf = new byte[16384];
                    int read;
                    while ((read = in.read(buf)) != -1) {
                        out.write(buf, 0, read);
                        digest.update(buf, 0, read);
                        downloaded += read;
                        if (total > 0) {
                            int pct = (int) Math.min(96, Math.max(8, (downloaded * 100L) / total));
                            if (pct - lastPct >= 5) {
                                lastPct = pct;
                                emitUpdateProgress(pct, "Downloading update (" + pct + "%)…");
                            }
                        }
                    }
                    out.flush();
                }

                StringBuilder hex = new StringBuilder();
                for (byte b : digest.digest()) {
                    hex.append(String.format(Locale.US, "%02x", b));
                }
                if (!AppPreferences.isValidApkDownload(downloaded, expectedShaPrefix, hex.toString())) {
                    //noinspection ResultOfMethodCallIgnored
                    apkFile.delete();
                    throw new IOException("APK integrity verification failed");
                }

                emitUpdateProgress(100, "Verified SHA-256 — launching installer…");
                Uri apkUri = FileProvider.getUriForFile(
                        MainActivity.this,
                        getPackageName() + ".fileprovider",
                        apkFile
                );
                runOnUiThread(() -> {
                    try {
                        Intent installIntent = new Intent(Intent.ACTION_VIEW);
                        installIntent.setDataAndType(apkUri, "application/vnd.android.package-archive");
                        installIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                        startActivity(installIntent);
                    } catch (Exception ex) {
                        Toast.makeText(MainActivity.this, "Install launch failed: " + ex.getMessage(), Toast.LENGTH_LONG).show();
                        emitUpdateProgress(-1, "Installer launch failed: " + ex.getMessage());
                    }
                });
            } catch (Exception ex) {
                emitUpdateProgress(-1, "Update download failed: " + ex.getMessage());
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }, "zoth-apk-updater").start();
    }

    public class ZothNativeBridge {
        @JavascriptInterface
        public String getAuthToken() {
            return appPrefs.getAuthToken();
        }

        @JavascriptInterface
        public String getServerUrl() {
            return appPrefs.getServerUrl();
        }

        @JavascriptInterface
        public void openSettings() {
            runOnUiThread(MainActivity.this::showSettingsDialog);
        }

        @JavascriptInterface
        public void reloadPage() {
            runOnUiThread(MainActivity.this::reloadOrReconnect);
        }

        @JavascriptInterface
        public String getAppVersion() {
            return APP_VERSION_NAME;
        }

        @JavascriptInterface
        public int getAppVersionCode() {
            return APP_VERSION_CODE;
        }

        @JavascriptInterface
        public boolean canInstallPackages() {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                return getPackageManager().canRequestPackageInstalls();
            }
            return true;
        }

        @JavascriptInterface
        public void installApkUpdate(String apkUrl) {
            downloadAndInstallApk(apkUrl, null);
        }

        @JavascriptInterface
        public void installApkUpdateVerified(String apkUrl, String expectedShaPrefix) {
            downloadAndInstallApk(apkUrl, expectedShaPrefix);
        }

        @JavascriptInterface
        public void haptic(String kind) {
            runOnUiThread(() -> performHaptic(kind));
        }

        @JavascriptInterface
        public void shareText(String title, String text) {
            if (TextUtils.isEmpty(text)) return;
            runOnUiThread(() -> {
                Intent share = new Intent(Intent.ACTION_SEND);
                share.setType("text/plain");
                if (!TextUtils.isEmpty(title)) {
                    share.putExtra(Intent.EXTRA_SUBJECT, title);
                }
                share.putExtra(Intent.EXTRA_TEXT, text);
                try {
                    startActivity(Intent.createChooser(share, "Share from Zoth Bot OS"));
                } catch (Exception ignored) {
                }
            });
        }

        @JavascriptInterface
        public void setKeepScreenOn(boolean keepOn) {
            runOnUiThread(() -> {
                if (keepOn && appPrefs.isKeepScreenOnEnabled()) {
                    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                } else {
                    getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                }
            });
        }

        @JavascriptInterface
        public void setSystemBarTheme(boolean isLight) {
            runOnUiThread(() -> applySystemBarTheme(isLight));
        }

        @JavascriptInterface
        public void speak(String text) {
            runOnUiThread(() -> speakTextNative(text, "zoth_reply"));
        }

        @JavascriptInterface
        public void speakWithId(String text, String utteranceId) {
            runOnUiThread(() -> speakTextNative(text, utteranceId));
        }

        @JavascriptInterface
        public void stopSpeaking() {
            runOnUiThread(MainActivity.this::stopSpeakingNative);
        }

        // --- v1.8.0 Native Bridge Additions ---

        @JavascriptInterface
        public boolean hasNativeVoice() {
            return voiceController != null && voiceController.isNativeVoiceAvailable();
        }

        @JavascriptInterface
        public void startVoiceInput() {
            runOnUiThread(MainActivity.this::startNativeVoice);
        }

        @JavascriptInterface
        public void stopVoiceInput() {
            runOnUiThread(MainActivity.this::stopNativeVoice);
        }

        @JavascriptInterface
        public boolean copyToClipboard(String text) {
            try {
                copyToClipboardInternal(text);
                return true;
            } catch (Exception ignored) {
                return false;
            }
        }

        private void copyToClipboardInternal(String text) {
            runOnUiThread(() -> MainActivity.this.copyToClipboard(text));
        }

        @JavascriptInterface
        public String getClipboardText() {
            return readClipboardText();
        }

        @JavascriptInterface
        public String saveTextFile(String filename, String content, String mimeType) {
            ZothDownloadHelper.SaveResult res = ZothDownloadHelper.saveTextFile(
                    MainActivity.this, filename, content, mimeType);
            JSONObject obj = new JSONObject();
            try {
                obj.put("ok", res.ok);
                obj.put("filename", res.filename);
                obj.put("path", res.displayPath != null ? res.displayPath : "");
                obj.put("error", res.error != null ? res.error : "");
            } catch (Exception ignored) {
            }
            if (res.ok) {
                runOnUiThread(() -> Toast.makeText(
                        MainActivity.this,
                        "Saved " + res.displayPath,
                        Toast.LENGTH_SHORT
                ).show());
            }
            return obj.toString();
        }

        @JavascriptInterface
        public void notifyAgentComplete(String title, String body, String tab) {
            if (!appPrefs.isBgNotificationsEnabled() || isInForeground) {
                return;
            }
            notificationHelper.showAgentCompleteNotification(title, body, tab);
        }

        @JavascriptInterface
        public void setActiveJobNotification(boolean active, String engine, String label) {
            setActiveJobNotificationWithId(active, engine, label, "");
        }

        @JavascriptInterface
        public void setActiveJobNotificationWithId(boolean active, String engine, String label, String jobId) {
            isStreamJobActive = active;
            activeStreamEngine = engine != null ? engine : "agent";
            activeStreamLabel = label != null ? label : "";
            activeStreamJobId = jobId != null ? jobId : "";
            if (!appPrefs.isBgNotificationsEnabled()) {
                return;
            }
            if (active && !isInForeground) {
                ZothKeepAliveService.start(MainActivity.this, activeStreamEngine, activeStreamLabel, activeStreamJobId);
            } else if (!active) {
                notificationHelper.cancelLiveStreamingNotification();
            }
        }

        @JavascriptInterface
        public void requestNotificationPermission() {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                    && !notificationHelper.canPostNotifications()) {
                runOnUiThread(() -> notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS));
            }
        }

        @JavascriptInterface
        public void setPullToRefreshEnabled(boolean enabled) {
            jsAllowsPullToRefresh = enabled;
        }

        @JavascriptInterface
        public boolean openTailscaleApp() {
            final boolean installed = isTailscaleInstalled();
            if (installed) {
                runOnUiThread(MainActivity.this::openTailscaleApp);
            }
            return installed;
        }

        @JavascriptInterface
        public String getNativePreferencesJson() {
            return appPrefs.toJsonString();
        }

        @JavascriptInterface
        public boolean setNativePreference(String key, String value) {
            return appPrefs.setPreferenceByKey(key, value);
        }

        @JavascriptInterface
        public void capturePhotoAndAttach() {
            runOnUiThread(MainActivity.this::launchDirectCameraSnap);
        }

        @JavascriptInterface
        public void syncBotShortcuts(String botsJson) {
            DynamicShortcutHelper.syncProjectBotShortcuts(MainActivity.this, botsJson);
        }

        @JavascriptInterface
        public void updateWidgetStatus(String statusLine) {
            appPrefs.setWidgetStatusLine(statusLine);
            ZothBotWidgetProvider.refreshAllWidgets(MainActivity.this);
        }

        @JavascriptInterface
        public void cacheOfflineSnapshot(String meta, String body) {
            appPrefs.saveOfflineSnapshot(meta, body);
        }

        @JavascriptInterface
        public String getNativeCapabilitiesJson() {
            JSONObject obj = new JSONObject();
            try {
                obj.put("version", APP_VERSION_NAME);
                obj.put("version_code", APP_VERSION_CODE);
                obj.put("android_release", Build.VERSION.RELEASE);
                obj.put("android_sdk", Build.VERSION.SDK_INT);
                obj.put("webview_version", getWebViewVersionLabel());
                obj.put("vpn_active", isVpnCurrentlyActive());
                obj.put("transport", getTransportLabel());
                obj.put("tailscale_installed", isTailscaleInstalled());
                obj.put("native_voice", voiceController != null && voiceController.isNativeVoiceAvailable());
                obj.put("notifications_permitted", notificationHelper.canPostNotifications());
                obj.put("can_install_apk", canInstallPackages());
                obj.put("share_media_upload", true);
                obj.put("camera_snap", getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY));
                obj.put("offline_draft_queue", true);
                obj.put("offline_reader", true);
                obj.put("volume_voice_hotkey", appPrefs.isVolumeKeyVoiceEnabled());
                obj.put("dynamic_bot_shortcuts", true);
                obj.put("foreground_keep_alive", true);
                obj.put("notif_actions", true);
                obj.put("process_text", true);
                obj.put("audio_focus", true);
                obj.put("text_zoom", true);
                obj.put("hands_free_voice", voiceController != null && voiceController.isNativeVoiceAvailable());
                obj.put("home_widget", true);
                obj.put("quick_tile", true);
                obj.put("keyboard_shortcuts", true);
                obj.put("native_downloads", true);
            } catch (Exception ignored) {
            }
            return obj.toString();
        }
    }
}
