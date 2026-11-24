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
import android.net.Uri;
import android.os.Bundle;
import android.text.TextUtils;
import android.view.LayoutInflater;
import android.view.View;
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
import androidx.annotation.Nullable;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.core.view.WindowInsetsControllerCompat;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

public class MainActivity extends AppCompatActivity {

    private static final String PREFS_NAME = "zoth_bot_os_prefs";
    private static final String KEY_SERVER_URL = "server_url";
    private static final String KEY_AUTH_TOKEN = "auth_token";
    private static final String DEFAULT_SERVER_URL = "https://zothos.tailb0828c.ts.net:8190";

    private WebView webView;
    private SwipeRefreshLayout swipeRefresh;
    private ProgressBar progressBar;
    private LinearLayout offlineOverlay;
    private TextView offlineUrlText;
    private TextView offlineErrorDetail;
    private SharedPreferences prefs;

    private ValueCallback<Uri[]> pendingFilePathCallback;
    private PermissionRequest pendingPermissionRequest;
    private boolean hasLoadError = false;

    private final ActivityResultLauncher<String> audioPermissionLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.RequestPermission(),
                    isGranted -> {
                        if (pendingPermissionRequest == null) {
                            return;
                        }
                        PermissionRequest req = pendingPermissionRequest;
                        pendingPermissionRequest = null;
                        if (isGranted) {
                            req.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                        } else {
                            req.deny();
                            Toast.makeText(
                                    this,
                                    "Microphone permission is required for voice input",
                                    Toast.LENGTH_SHORT
                            ).show();
                        }
                    });

    private final ActivityResultLauncher<Intent> fileUploadLauncher =
            registerForActivityResult(
                    new ActivityResultContracts.StartActivityForResult(),
                    result -> {
                        if (pendingFilePathCallback == null) {
                            return;
                        }
                        Uri[] results = null;
                        if (result.getResultCode() == Activity.RESULT_OK && result.getData() != null) {
                            Intent data = result.getData();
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
                        pendingFilePathCallback.onReceiveValue(results);
                        pendingFilePathCallback = null;
                    });

    @Override
    protected void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        configureSystemBars();

        prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);

        webView = findViewById(R.id.webView);
        swipeRefresh = findViewById(R.id.swipeRefresh);
        progressBar = findViewById(R.id.progressBar);
        offlineOverlay = findViewById(R.id.offlineOverlay);
        offlineUrlText = findViewById(R.id.offlineUrlText);
        offlineErrorDetail = findViewById(R.id.offlineErrorDetail);

        ImageButton btnSettings = findViewById(R.id.btnSettings);
        Button btnReconnect = findViewById(R.id.btnReconnect);
        Button btnOfflineSettings = findViewById(R.id.btnOfflineSettings);

        btnSettings.setOnClickListener(v -> showSettingsDialog());
        btnSettings.setOnLongClickListener(v -> {
            showSettingsDialog();
            return true;
        });
        btnReconnect.setOnClickListener(v -> loadConfiguredServer());
        btnOfflineSettings.setOnClickListener(v -> showSettingsDialog());

        configureSwipeRefresh();
        configureWebView();
        configureBackNavigation();

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            loadConfiguredServer();
        }
    }

    private void configureSystemBars() {
        getWindow().setStatusBarColor(Color.parseColor("#0B0C10"));
        getWindow().setNavigationBarColor(Color.parseColor("#0B0C10"));
        WindowInsetsControllerCompat controller =
                new WindowInsetsControllerCompat(getWindow(), getWindow().getDecorView());
        controller.setAppearanceLightStatusBars(false);
        controller.setAppearanceLightNavigationBars(false);
    }

    private void configureSwipeRefresh() {
        swipeRefresh.setProgressBackgroundColorSchemeColor(Color.parseColor("#14161D"));
        swipeRefresh.setColorSchemeColors(
                Color.parseColor("#D4AF37"),
                Color.parseColor("#F3D066"));
        swipeRefresh.setOnChildScrollUpCallback((parent, child) ->
                webView != null && webView.getScrollY() > 0);
        swipeRefresh.setOnRefreshListener(() -> {
            if (offlineOverlay.getVisibility() == View.VISIBLE) {
                loadConfiguredServer();
            } else {
                webView.reload();
            }
        });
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
        settings.setUserAgentString(settings.getUserAgentString() + " ZothBotOS-Android/1.1.0");

        CookieManager cookieManager = CookieManager.getInstance();
        cookieManager.setAcceptCookie(true);
        cookieManager.setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new ZothNativeBridge(), "ZothNative");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                hasLoadError = false;
                progressBar.setVisibility(View.VISIBLE);
                progressBar.setProgress(15);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                swipeRefresh.setRefreshing(false);
                progressBar.setVisibility(View.GONE);
                if (!hasLoadError) {
                    offlineOverlay.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    hasLoadError = true;
                    swipeRefresh.setRefreshing(false);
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
                        swipeRefresh.setRefreshing(false);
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
                pendingFilePathCallback = filePathCallback;

                Intent contentIntent = new Intent(Intent.ACTION_GET_CONTENT);
                contentIntent.addCategory(Intent.CATEGORY_OPENABLE);
                contentIntent.setType("*/*");

                if (fileChooserParams != null) {
                    if (fileChooserParams.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                        contentIntent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                    }
                    String[] mimeTypes = resolveMimeTypes(fileChooserParams.getAcceptTypes());
                    if (mimeTypes.length == 1) {
                        contentIntent.setType(mimeTypes[0]);
                    } else if (mimeTypes.length > 1) {
                        contentIntent.setType("*/*");
                        contentIntent.putExtra(Intent.EXTRA_MIME_TYPES, mimeTypes);
                    }
                }

                Intent chooser = Intent.createChooser(contentIntent, "Select file, photo, or video");
                try {
                    fileUploadLauncher.launch(chooser);
                    return true;
                } catch (ActivityNotFoundException e) {
                    pendingFilePathCallback = null;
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
                    boolean wantsAudio = false;
                    String[] resources = request.getResources();
                    if (resources != null) {
                        for (String res : resources) {
                            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)) {
                                wantsAudio = true;
                                break;
                            }
                        }
                    }
                    if (!wantsAudio) {
                        request.deny();
                        return;
                    }
                    if (ContextCompat.checkSelfPermission(MainActivity.this, Manifest.permission.RECORD_AUDIO)
                            == PackageManager.PERMISSION_GRANTED) {
                        request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                    } else {
                        if (pendingPermissionRequest != null) {
                            pendingPermissionRequest.deny();
                        }
                        pendingPermissionRequest = request;
                        audioPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO);
                    }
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
                    String ext = trimmed.substring(1).toLowerCase();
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
                } else {
                    setEnabled(false);
                    getOnBackPressedDispatcher().onBackPressed();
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
        String url = getServerUrl();
        if (!isNetworkAvailable()) {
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
        ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm == null) return true;
        Network active = cm.getActiveNetwork();
        if (active == null) return false;
        NetworkCapabilities caps = cm.getNetworkCapabilities(active);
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
    protected void onSaveInstanceState(Bundle outState) {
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
        if (pendingFilePathCallback != null) {
            pendingFilePathCallback.onReceiveValue(null);
            pendingFilePathCallback = null;
        }
        if (pendingPermissionRequest != null) {
            pendingPermissionRequest.deny();
            pendingPermissionRequest = null;
        }
        if (webView != null) {
            webView.destroy();
        }
        super.onDestroy();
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
    }
}
