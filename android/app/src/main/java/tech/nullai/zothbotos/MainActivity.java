package tech.nullai.zothbotos;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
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
import android.text.TextUtils;
import android.view.HapticFeedbackConstants;
import android.view.LayoutInflater;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.PermissionRequest;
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
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;
import androidx.core.view.WindowInsetsControllerCompat;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

public class MainActivity extends AppCompatActivity {

    private static final String PREFS_NAME = "zoth_bot_os_prefs";
    private static final String KEY_SERVER_URL = "server_url";
    private static final String KEY_AUTH_TOKEN = "auth_token";
    private static final String DEFAULT_SERVER_URL = "https://zothos.tailb0828c.ts.net:8190";
    private static final String APP_VERSION_NAME = "1.7.0";
    private static final int APP_VERSION_CODE = 9;
    private static final String USER_AGENT_SUFFIX = " ZothBotOS-Android/" + APP_VERSION_NAME;
    private static final long DOUBLE_BACK_EXIT_WINDOW_MS = 2000L;
    private static final String ACTION_SHORTCUT = "tech.nullai.zothbotos.SHORTCUT";

    private WebView webView;
    private ProgressBar progressBar;
    private LinearLayout offlineOverlay;
    private TextView offlineUrlText;
    private TextView offlineErrorDetail;
    private SharedPreferences prefs;

    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;
    private ConnectivityManager.NetworkCallback vpnCallback;
    private boolean isNetworkCallbackRegistered = false;
    private boolean isVpnCallbackRegistered = false;
    private boolean pageLoadedSuccessfully = false;
    private boolean vpnWasActive = false;

    private ValueCallback<Uri[]> pendingFilePathCallback;
    private Uri pendingCameraUri;
    private File pendingCameraFile;
    private PermissionRequest pendingPermissionRequest;
    private boolean hasLoadError = false;
    private long lastBackPressedMs = 0L;
    private TextToSpeech ttsEngine;
    private boolean ttsReady = false;
    private String pendingTtsText = null;

    private final Runnable autoReconnectRunnable = () -> {
        if (!isFinishing() && !isDestroyed()
                && (hasLoadError || (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE))) {
            loadConfiguredServer();
        }
    };

    private final Runnable vpnReconnectRunnable = () -> {
        if (!isFinishing() && !isDestroyed()
                && (!pageLoadedSuccessfully || hasLoadError
                || (offlineOverlay != null && offlineOverlay.getVisibility() == View.VISIBLE))) {
            loadConfiguredServer();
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

        configureSystemBars();

        prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);

        webView = findViewById(R.id.webView);
        progressBar = findViewById(R.id.progressBar);
        offlineOverlay = findViewById(R.id.offlineOverlay);
        offlineUrlText = findViewById(R.id.offlineUrlText);
        offlineErrorDetail = findViewById(R.id.offlineErrorDetail);

        ImageButton btnRefresh = findViewById(R.id.btnRefresh);
        ImageButton btnSettings = findViewById(R.id.btnSettings);
        Button btnReconnect = findViewById(R.id.btnReconnect);
        Button btnOfflineSettings = findViewById(R.id.btnOfflineSettings);

        btnRefresh.setOnClickListener(v -> reloadOrReconnect());
        btnRefresh.setOnLongClickListener(v -> {
            Toast.makeText(this, "Reconnecting to Zoth Bot OS…", Toast.LENGTH_SHORT).show();
            loadConfiguredServer();
            return true;
        });
        btnSettings.setOnClickListener(v -> showSettingsDialog());
        btnSettings.setOnLongClickListener(v -> {
            showSettingsDialog();
            return true;
        });
        btnReconnect.setOnClickListener(v -> loadConfiguredServer());
        btnOfflineSettings.setOnClickListener(v -> showSettingsDialog());

        configureWebView();
        configureBackNavigation();
        initNetworkCallback();

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            String shareUrl = buildShareTargetUrl(getIntent());
            if (shareUrl != null) {
                loadUrlWithAuth(shareUrl);
            } else {
                loadConfiguredServer();
            }
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String shareUrl = buildShareTargetUrl(intent);
        if (shareUrl != null) {
            loadUrlWithAuth(shareUrl);
        }
    }

    @Nullable
    private String buildShareTargetUrl(@Nullable Intent intent) {
        if (intent == null) {
            return null;
        }
        if (ACTION_SHORTCUT.equals(intent.getAction())) {
            String tab = intent.getStringExtra("tab");
            String engine = intent.getStringExtra("engine");
            Uri.Builder b = Uri.parse(getServerUrl()).buildUpon();
            if (!TextUtils.isEmpty(tab)) {
                b.appendQueryParameter("tab", tab);
            }
            if (!TextUtils.isEmpty(engine)) {
                b.appendQueryParameter("engine", engine);
            }
            return b.build().toString();
        }
        if (!Intent.ACTION_SEND.equals(intent.getAction())) {
            return null;
        }
        String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
        String sharedTitle = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        if (sharedText == null) {
            sharedText = "";
        }
        if (sharedTitle == null) {
            sharedTitle = "";
        }
        return Uri.parse(getServerUrl())
                .buildUpon()
                .appendQueryParameter("share_text", sharedText)
                .appendQueryParameter("share_title", sharedTitle)
                .appendQueryParameter("tab", "chat")
                .build()
                .toString();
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
                runOnUiThread(() -> vpnWasActive = isVpnCurrentlyActive());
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

    private void scheduleAutoReconnect() {
        runOnUiThread(() -> {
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
                // Ignore if already unregistered
            } finally {
                isNetworkCallbackRegistered = false;
            }
        }
        if (vpnCallback != null && isVpnCallbackRegistered) {
            try {
                connectivityManager.unregisterNetworkCallback(vpnCallback);
            } catch (Exception ignored) {
                // Ignore if already unregistered
            } finally {
                isVpnCallbackRegistered = false;
            }
        }
    }

    private void configureSystemBars() {
        applySystemBarTheme(false);
    }

    private void applySystemBarTheme(boolean isLight) {
        int color = Color.parseColor(isLight ? "#FAF9F5" : "#0B0C10");
        getWindow().setStatusBarColor(color);
        getWindow().setNavigationBarColor(color);
        WindowInsetsControllerCompat controller =
                new WindowInsetsControllerCompat(getWindow(), getWindow().getDecorView());
        controller.setAppearanceLightStatusBars(isLight);
        controller.setAppearanceLightNavigationBars(isLight);
    }

    private void speakTextNative(String text) {
        if (TextUtils.isEmpty(text)) {
            return;
        }
        String trimmed = text.trim();
        if (trimmed.length() > 3500) {
            trimmed = trimmed.substring(0, 3500);
        }
        if (ttsEngine == null) {
            pendingTtsText = trimmed;
            ttsEngine = new TextToSpeech(this, status -> {
                if (status == TextToSpeech.SUCCESS) {
                    ttsEngine.setLanguage(Locale.US);
                    ttsReady = true;
                    if (!TextUtils.isEmpty(pendingTtsText)) {
                        String toSpeak = pendingTtsText;
                        pendingTtsText = null;
                        ttsEngine.speak(toSpeak, TextToSpeech.QUEUE_FLUSH, null, "zoth_reply");
                    }
                }
            });
        } else if (ttsReady) {
            ttsEngine.speak(trimmed, TextToSpeech.QUEUE_FLUSH, null, "zoth_reply");
        } else {
            pendingTtsText = trimmed;
        }
    }

    private void stopSpeakingNative() {
        pendingTtsText = null;
        if (ttsEngine != null) {
            try {
                ttsEngine.stop();
            } catch (Exception ignored) {
            }
        }
    }

    private void reloadOrReconnect() {
        if (webView == null) {
            return;
        }
        String currentUrl = webView.getUrl();
        if (offlineOverlay.getVisibility() == View.VISIBLE || hasLoadError || !pageLoadedSuccessfully
                || currentUrl == null || currentUrl.startsWith("about:") || !isNetworkAvailable()) {
            loadConfiguredServer();
        } else {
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
                progressBar.setVisibility(View.VISIBLE);
                progressBar.setProgress(15);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progressBar.setVisibility(View.GONE);
                if (!hasLoadError && (url == null || !url.startsWith("chrome-error://"))) {
                    pageLoadedSuccessfully = true;
                    offlineOverlay.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    hasLoadError = true;
                    view.stopLoading();
                    progressBar.setVisibility(View.GONE);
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
                if (isSameOrLocalHost(target)) {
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
            if (!TextUtils.isEmpty(url)) {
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

    private boolean isSameOrLocalHost(Uri target) {
        String targetHost = target.getHost();
        if (targetHost == null) return true;
        Uri configured = Uri.parse(getServerUrl());
        String configuredHost = configured.getHost();
        if (configuredHost != null && configuredHost.equalsIgnoreCase(targetHost)) {
            return true;
        }
        return targetHost.equalsIgnoreCase("localhost")
                || targetHost.equals("127.0.0.1")
                || targetHost.endsWith(".ts.net")
                || targetHost.startsWith("192.168.")
                || targetHost.startsWith("10.");
    }

    private void openExternalUri(Uri uri) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri));
        } catch (ActivityNotFoundException ignored) {
            Toast.makeText(this, "Cannot open link", Toast.LENGTH_SHORT).show();
        }
    }

    private void configureBackNavigation() {
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (webView != null && webView.canGoBack()) {
                    webView.goBack();
                    return;
                }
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
        });
    }

    private String getServerUrl() {
        String saved = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL);
        if (TextUtils.isEmpty(saved)) {
            return DEFAULT_SERVER_URL;
        }
        return saved.trim();
    }

    private String getAuthToken() {
        String saved = prefs.getString(KEY_AUTH_TOKEN, "");
        return saved != null ? saved.trim() : "";
    }

    private void loadConfiguredServer() {
        loadUrlWithAuth(getServerUrl());
    }

    private void loadUrlWithAuth(String url) {
        if (!isNetworkAvailable()) {
            hasLoadError = true;
            showOfflineOverlay("Device is offline");
            return;
        }
        hasLoadError = false;
        offlineOverlay.setVisibility(View.GONE);
        String token = getAuthToken();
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

    private void showOfflineOverlay(@Nullable String detail) {
        offlineUrlText.setText(getServerUrl());
        if (!TextUtils.isEmpty(detail)) {
            offlineErrorDetail.setText(detail);
            offlineErrorDetail.setVisibility(View.VISIBLE);
        } else {
            offlineErrorDetail.setVisibility(View.GONE);
        }
        offlineOverlay.setVisibility(View.VISIBLE);
        offlineOverlay.bringToFront();
    }

    private void showSettingsDialog() {
        View view = LayoutInflater.from(this).inflate(R.layout.dialog_server_settings, null);
        EditText inputUrl = view.findViewById(R.id.inputServerUrl);
        EditText inputToken = view.findViewById(R.id.inputAuthToken);

        inputUrl.setText(getServerUrl());
        inputToken.setText(getAuthToken());

        AlertDialog dialog = new AlertDialog.Builder(this, R.style.Theme_ZothBotOS_Dialog)
                .setTitle(R.string.settings_title)
                .setView(view)
                .setPositiveButton(R.string.action_save, (d, which) -> {
                    String newUrl = inputUrl.getText().toString().trim();
                    if (newUrl.isEmpty()) {
                        newUrl = DEFAULT_SERVER_URL;
                    } else if (!newUrl.startsWith("http://") && !newUrl.startsWith("https://")) {
                        newUrl = "https://" + newUrl;
                    }
                    String newToken = inputToken.getText().toString().trim();
                    prefs.edit()
                            .putString(KEY_SERVER_URL, newUrl)
                            .putString(KEY_AUTH_TOKEN, newToken)
                            .apply();
                    loadConfiguredServer();
                })
                .setNeutralButton(R.string.action_reset, (d, which) -> {
                    prefs.edit()
                            .putString(KEY_SERVER_URL, DEFAULT_SERVER_URL)
                            .remove(KEY_AUTH_TOKEN)
                            .apply();
                    loadConfiguredServer();
                })
                .setNegativeButton(R.string.action_cancel, null)
                .create();

        dialog.show();
    }

    @Override
    protected void onStart() {
        super.onStart();
        registerNetworkCallback();
    }

    @Override
    protected void onStop() {
        unregisterNetworkCallback();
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
        if (webView != null) {
            webView.onResume();
        }
    }

    @Override
    protected void onPause() {
        if (webView != null) {
            webView.onPause();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        unregisterNetworkCallback();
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
        String safeStatus = status == null ? "" : status.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ");
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "if(window.__zothUpdateProgress){window.__zothUpdateProgress(" + percent + ", '" + safeStatus + "');}",
                        null
                );
            }
        });
    }

    private void downloadAndInstallApk(String rawUrl) {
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
                    // Fallback to regular browser download if settings screen unavailable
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
            String base = getServerUrl();
            while (base.endsWith("/")) {
                base = base.substring(0, base.length() - 1);
            }
            resolvedUrl = base + resolvedUrl;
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
                conn.setInstanceFollowRedirects(true);
                String token = getAuthToken();
                if (!TextUtils.isEmpty(token)) {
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
                try (InputStream in = conn.getInputStream();
                     FileOutputStream out = new FileOutputStream(apkFile)) {
                    byte[] buf = new byte[16384];
                    int read;
                    while ((read = in.read(buf)) != -1) {
                        out.write(buf, 0, read);
                        downloaded += read;
                        if (total > 0) {
                            int pct = (int) Math.min(98, Math.max(8, (downloaded * 100L) / total));
                            if (pct - lastPct >= 5) {
                                lastPct = pct;
                                emitUpdateProgress(pct, "Downloading update (" + pct + "%)…");
                            }
                        }
                    }
                    out.flush();
                }

                emitUpdateProgress(100, "Launching Android package installer…");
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
            return MainActivity.this.getAuthToken();
        }

        @JavascriptInterface
        public String getServerUrl() {
            return MainActivity.this.getServerUrl();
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
            downloadAndInstallApk(apkUrl);
        }

        @JavascriptInterface
        public void haptic(String kind) {
            runOnUiThread(() -> {
                if (webView == null) return;
                int feedback = HapticFeedbackConstants.CLOCK_TICK;
                if ("confirm".equalsIgnoreCase(kind) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    feedback = HapticFeedbackConstants.CONFIRM;
                } else if ("reject".equalsIgnoreCase(kind) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    feedback = HapticFeedbackConstants.REJECT;
                } else if ("tap".equalsIgnoreCase(kind)) {
                    feedback = HapticFeedbackConstants.KEYBOARD_TAP;
                }
                webView.performHapticFeedback(feedback);
            });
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
                if (keepOn) {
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
            runOnUiThread(() -> speakTextNative(text));
        }

        @JavascriptInterface
        public void stopSpeaking() {
            runOnUiThread(MainActivity.this::stopSpeakingNative);
        }
    }
}
