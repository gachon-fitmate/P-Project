package kr.fitmate.mirror;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;

import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * 옷장 사이트(ClosetVoice)를 화면 가득 여는 얇은 앱. 거울, 부르는 말 인식, 대화는 모두 사이트가 한다.
 * 앱이 하는 일: 화면 켜 두기, 카메라·마이크 허락, 서버 인증서 기억, 기본 목소리(WebView 에는 speechSynthesis 가 없다), 끊기면 다시 열기.
 */
public class MainActivity extends Activity {
    private static final String BLANK = "about:blank";
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable open = this::open;
    private SharedPreferences prefs;
    private FrameLayout root;
    private WebView web;
    private TextView notice;
    private TextToSpeech voice;
    private AlertDialog dialog;
    private boolean visible, failed;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("mirror", MODE_PRIVATE);
        String built = getString(R.string.closet_address);
        if (!built.equals(prefs.getString("built", ""))) // 다른 서버용으로 업데이트됐다: 예전 주소와 인증서는 잊는다
            prefs.edit().putString("built", built).remove("url").remove("cert").apply();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        notice = new TextView(this);
        notice.setTextColor(Color.WHITE);
        notice.setTextSize(20);
        notice.setGravity(android.view.Gravity.CENTER);
        notice.setBackgroundColor(Color.BLACK);
        notice.setPadding(60, 60, 60, 60);
        notice.setOnClickListener(x -> askAddress());
        setContentView(root);
        wakeVoice(null);
        build();
    }

    /** 목소리 엔진에 붙고, first 가 있으면 바로 읽는다. 엔진 앱이 업데이트되면 끊긴 채로 남으므로 읽기에 실패하면 다시 부른다 */
    private void wakeVoice(String first) {
        if (voice != null) voice.shutdown();
        voice = new TextToSpeech(this, status -> main.post(() -> {
            if (status == TextToSpeech.SUCCESS) voice.setLanguage(Locale.KOREAN);
            if (first != null && !say(first)) spoken();
        }));
        voice.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) { }
            @Override public void onDone(String id) { spoken(); }
            @Override public void onError(String id) { spoken(); }
        });
    }

    private boolean say(String text) {
        return voice.speak(text, TextToSpeech.QUEUE_FLUSH, null, "say") == TextToSpeech.SUCCESS;
    }

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void build() {
        if (web != null) {
            root.removeAllViews();
            web.destroy();
        }
        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false); // 만지지 않아도 듣고 말한다
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " FitmateMirror/1"); // 사이트가 이것을 보고 거울로 시작한다
        web.addJavascriptInterface(new Speaker(), "FitmateApp");
        web.setWebViewClient(new Client());
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                List<String> allowed = new ArrayList<>();
                if (ours(request.getOrigin())) {
                    for (String one : request.getResources()) {
                        if (one.equals(PermissionRequest.RESOURCE_VIDEO_CAPTURE) && has(Manifest.permission.CAMERA)
                                || one.equals(PermissionRequest.RESOURCE_AUDIO_CAPTURE) && has(Manifest.permission.RECORD_AUDIO))
                            allowed.add(one);
                    }
                }
                if (allowed.isEmpty()) request.deny();
                else request.grant(allowed.toArray(new String[0]));
            }
        });
        ViewGroup.LayoutParams full = new ViewGroup.LayoutParams(-1, -1);
        root.addView(web, full);
        root.addView(notice, full);
    }

    private boolean has(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    private Uri address() {
        return Uri.parse(prefs.getString("url", getString(R.string.closet_address))); // 직접 넣은 주소가 먼저
    }

    /** 우리 서버가 맞는가. 카메라·마이크와 인증서 예외는 여기에만 허락한다 */
    private boolean ours(Uri uri) {
        Uri a = address();
        return uri != null && "https".equals(uri.getScheme()) && a.getHost() != null
                && a.getHost().equalsIgnoreCase(uri.getHost()) && a.getPort() == uri.getPort();
    }

    private void open() {
        main.removeCallbacks(open);
        if (!visible) return;
        if (address().getHost() == null) {
            askAddress();
            return;
        }
        failed = false;
        web.loadUrl(address().toString());
    }

    private void fail(String why) {
        failed = true;
        notice.setText(why + "\n\n5초마다 다시 연결합니다.\n주소를 바꾸려면 화면을 누르세요.");
        notice.setVisibility(View.VISIBLE);
        main.removeCallbacks(open);
        main.postDelayed(open, 5000);
    }

    /** 실제 옷장을 여는 앱인가(새 옷장을 만드는 앱이 아니라). 든 key 가 없거나 틀리면 key 를 묻는다 */
    private boolean needsKey() {
        String built = getString(R.string.closet_address);
        return !built.isEmpty() && Uri.parse(built).getQueryParameter("join") == null;
    }

    /** 주소 없이 만든 앱이거나, 원래 옷장을 여는 태블릿이면 사이트 주소(?key= 포함)를 붙여 넣는다 */
    private void askAddress() {
        if (dialog != null && dialog.isShowing()) return;
        main.removeCallbacks(open);
        EditText box = new EditText(this);
        box.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        box.setHint(needsKey() ? "key" : "https://…:8000/?key=…");
        dialog = new AlertDialog.Builder(this)
                .setTitle(needsKey() ? "옷장 key" : "옷장 사이트 주소")
                .setMessage(needsKey() ? "사이트 주소에서 ?key= 뒤의 글자를 넣어 주세요. 한 번만 넣으면 됩니다." : "서버 PC 가 알려 준 주소를 key 까지 그대로 붙여 넣어 주세요.")
                .setView(box)
                .setCancelable(false)
                .setPositiveButton("열기", (d, w) -> {
                    Uri uri = Uri.parse(box.getText().toString().trim());
                    if (uri.toString().isEmpty() && !getString(R.string.closet_address).isEmpty()) {
                        prefs.edit().remove("url").remove("cert").apply(); // 앱에 든 주소로 되돌린다
                        open();
                    } else if ("https".equals(uri.getScheme()) && uri.getHost() != null) {
                        prefs.edit().putString("url", uri.toString()).remove("cert").apply();
                        open();
                    } else if (needsKey() && uri.getScheme() == null) {
                        String url = Uri.parse(getString(R.string.closet_address)).buildUpon().clearQuery().appendQueryParameter("key", uri.toString()).toString();
                        prefs.edit().putString("url", url).apply();
                        open();
                    } else {
                        fail("https:// 로 시작하는 주소를 넣어 주세요.");
                    }
                })
                .setNegativeButton("취소", (d, w) -> {
                    if (address().getHost() != null) open();
                    else fail("옷장 사이트 주소가 없습니다.");
                })
                .show();
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            return !ours(request.getUrl()); // 다른 사이트로는 가지 않는다
        }

        @Override
        public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            // 집 안 서버라 공인 인증서가 없다. 처음 본 인증서를 기억하고, 바뀌면 사용자에게 묻는다
            String seen = fingerprint(error.getCertificate());
            if (!ours(Uri.parse(error.getUrl())) || seen == null || error.hasError(SslError.SSL_INVALID)) {
                handler.cancel();
                return;
            }
            // 앱에 든 주소는 앱에 든 지문과 비교한다. 직접 넣은 주소만 처음 본 것을 믿는다
            String built = getString(R.string.closet_cert);
            String known = prefs.getString("cert", prefs.contains("url") || built.isEmpty() ? null : built);
            if (known == null || known.equals(seen)) {
                prefs.edit().putString("cert", seen).apply();
                handler.proceed();
                return;
            }
            handler.cancel();
            main.removeCallbacks(open);
            if (dialog != null && dialog.isShowing()) return;
            dialog = new AlertDialog.Builder(MainActivity.this)
                    .setTitle("서버 인증서가 바뀌었습니다")
                    .setMessage("서버를 다시 설치했거나 인증서를 새로 만들었다면 계속해도 됩니다. 그런 적이 없으면 다른 기기가 서버인 척하는 것일 수 있으니 중지해 주세요.")
                    .setCancelable(false)
                    .setPositiveButton("계속", (d, w) -> {
                        prefs.edit().putString("cert", seen).apply();
                        open();
                    })
                    .setNegativeButton("중지", (d, w) -> {
                        failed = true;
                        main.removeCallbacks(open);
                        notice.setText("연결을 멈췄습니다. 화면을 눌러 주소를 확인하세요.");
                        notice.setVisibility(View.VISIBLE);
                    })
                    .show();
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame() && (dialog == null || !dialog.isShowing())) fail("옷장 서버에 연결하지 못했습니다.");
        }

        @Override
        public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
            if (request.isForMainFrame()) {
                boolean ask = response.getStatusCode() == 403 && needsKey();
                fail(ask ? "옷장 key 가 필요합니다." : response.getStatusCode() == 403 ? "주소의 key 가 맞지 않습니다. 서버의 key 를 바꿨다면 앱을 새로 설치해야 합니다." : "옷장 서버 오류 " + response.getStatusCode());
                if (ask) askAddress();
            }
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (failed || BLANK.equals(url)) return;
            notice.setVisibility(View.GONE);
            CookieManager.getInstance().flush();
        }

        @Override
        public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            build();
            fail("화면을 다시 엽니다.");
            return true;
        }
    }

    private static String fingerprint(SslCertificate certificate) {
        try {
            byte[] der = SslCertificate.saveState(certificate).getByteArray("x509-certificate");
            StringBuilder text = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(der)) text.append(String.format("%02x", b));
            return text.toString();
        } catch (Exception e) {
            return null;
        }
    }

    /** 사이트의 useVoice.js 가 부른다. 다 읽으면 window.fitmateSpoken() 으로 알린다 */
    private class Speaker {
        @JavascriptInterface
        public void speak(String text) {
            main.post(() -> {
                if (!say(text)) wakeVoice(text);
            });
        }

        @JavascriptInterface
        public void hush() {
            main.post(() -> voice.stop());
        }
    }

    private void spoken() {
        main.post(() -> web.evaluateJavascript("window.fitmateSpoken?.()", null));
    }

    @Override
    protected void onStart() {
        super.onStart();
        visible = true;
        List<String> need = new ArrayList<>();
        for (String one : new String[]{Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO}) if (!has(one)) need.add(one);
        if (need.isEmpty() || prefs.getBoolean("asked", false)) {
            open();
        } else {
            prefs.edit().putBoolean("asked", true).apply();
            requestPermissions(need.toArray(new String[0]), 1);
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        open();
    }

    /** 다른 앱으로 가거나 화면이 꺼지면 사이트를 닫아 카메라와 마이크를 놓는다 */
    @Override
    protected void onStop() {
        visible = false;
        main.removeCallbacks(open);
        voice.stop();
        web.loadUrl(BLANK);
        CookieManager.getInstance().flush(); // 어느 옷장인지는 쿠키에만 있다. 갑자기 꺼져도 남게
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        voice.shutdown();
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (!focus) return;
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController bars = getWindow().getInsetsController();
            bars.hide(WindowInsets.Type.systemBars());
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        } else {
            root.setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        }
    }
}
