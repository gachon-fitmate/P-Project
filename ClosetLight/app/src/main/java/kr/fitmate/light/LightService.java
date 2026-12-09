package kr.fitmate.light;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import org.json.JSONObject;

import java.util.concurrent.TimeUnit;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;

/** Keeps ws://<pi>:8091/live?only=door open (pi/pi_stream.py) and has the flashlight on while the door is open.
 *  Off when the link drops (dials again in 3 s) and after MAX_ON with the door still open (it gets hot). */
public class LightService extends Service {
    static final long MAX_ON = 10 * 60_000;  // ms
    static volatile String status = "꺼짐";

    private final Handler h = new Handler(Looper.getMainLooper());
    private final OkHttpClient http = new OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build();
    private final Runnable reconnect = this::connect, tooLong = () -> torch(false, "10분 넘게 열려 있어 끔");
    private WebSocket ws;
    private boolean on, stopped;
    private String cam;
    private PowerManager.WakeLock wake;
    private WifiManager.WifiLock wifi;

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("light", MODE_PRIVATE);
    }

    static String url(Context c) {
        SharedPreferences p = prefs(c);
        String key = p.getString("key", "");
        if (key.isEmpty()) return null;
        return "ws://" + p.getString("host", "fitmate-pi.local") + ":8091/live?only=door&key=" + Uri.encode(key);
    }

    static void start(Context c) {
        c.startForegroundService(new Intent(c, LightService.class));
    }

    @Override
    public void onCreate() {
        super.onCreate();
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("light", "옷장 조명", NotificationManager.IMPORTANCE_LOW));
        if (Build.VERSION.SDK_INT >= 34)
            startForeground(1, note("연결 중"), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else
            startForeground(1, note("연결 중"));
        wake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "light:ws");
        wake.acquire();
        wifi = ((WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE))
                .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "light:ws");
        wifi.acquire();
        CameraManager cm = getSystemService(CameraManager.class);
        try {
            for (String id : cm.getCameraIdList()) {
                CameraCharacteristics k = cm.getCameraCharacteristics(id);
                if (!Boolean.TRUE.equals(k.get(CameraCharacteristics.FLASH_INFO_AVAILABLE))) continue;
                Integer f = k.get(CameraCharacteristics.LENS_FACING);
                if (cam == null || (f != null && f == CameraCharacteristics.LENS_FACING_BACK)) cam = id;
            }
        } catch (Exception e) {
            say("카메라 목록 오류: " + e.getMessage());
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        h.removeCallbacks(reconnect);
        if (ws != null) ws.cancel();
        connect();
        return START_STICKY;
    }

    private void connect() {
        String u = url(this);
        if (u == null) {
            say("키를 넣고 시작을 누르세요");
            stopSelf();
            return;
        }
        if (cam == null) say("후레쉬가 있는 카메라가 없음");
        else say("연결 중: " + prefs(this).getString("host", ""));
        ws = http.newWebSocket(new Request.Builder().url(u).build(), new WebSocketListener() {
            @Override
            public void onOpen(WebSocket s, Response r) {
                h.post(() -> say(on ? "연결됨, 켜짐" : "연결됨, 문 닫힘"));
            }

            @Override
            public void onMessage(WebSocket s, String text) {
                try {
                    JSONObject j = new JSONObject(text);
                    if (j.has("door")) {
                        boolean open = "open".equals(j.getString("door"));
                        h.post(() -> door(s, open));
                    }
                } catch (Exception ignored) {
                }
            }

            @Override
            public void onClosing(WebSocket s, int code, String reason) {
                s.close(1000, null);
            }

            @Override
            public void onClosed(WebSocket s, int code, String reason) {
                h.post(() -> dropped(s, "끊김(" + code + " " + reason + ")"));
            }

            @Override
            public void onFailure(WebSocket s, Throwable t, Response r) {
                h.post(() -> dropped(s, "연결 안 됨: " + t.getMessage()));
            }
        });
    }

    private void door(WebSocket s, boolean open) {
        if (s != ws) return;
        h.removeCallbacks(tooLong);
        if (open) h.postDelayed(tooLong, MAX_ON);
        torch(open, open ? "문 열림, 켜짐" : "문 닫힘, 꺼짐");
    }

    private void dropped(WebSocket s, String why) {
        if (s != ws || stopped) return;
        h.removeCallbacks(tooLong);
        torch(false, why + ", 3초 뒤 다시");
        h.removeCallbacks(reconnect);
        h.postDelayed(reconnect, 3000);
    }

    private void torch(boolean v, String why) {
        if (v != on && cam != null) {
            try {
                getSystemService(CameraManager.class).setTorchMode(cam, v);
                on = v;
            } catch (Exception e) {
                why = "후레쉬 오류: " + e.getMessage();
            }
        }
        say(why);
    }

    private void say(String s) {
        status = s;
        getSystemService(NotificationManager.class).notify(1, note(s));
    }

    private Notification note(String s) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, "light")
                .setSmallIcon(android.R.drawable.ic_menu_view)
                .setContentTitle("옷장 조명")
                .setContentText(s)
                .setContentIntent(open)
                .setOngoing(true)
                .build();
    }

    @Override
    public void onDestroy() {
        stopped = true;
        h.removeCallbacksAndMessages(null);
        if (ws != null) ws.cancel();
        try {
            if (on) getSystemService(CameraManager.class).setTorchMode(cam, false);
        } catch (Exception ignored) {
        }
        status = "꺼짐";  // not say(): no notification once stopped
        if (wake.isHeld()) wake.release();
        if (wifi.isHeld()) wifi.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
