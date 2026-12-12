package kr.fitmate.light;

import android.app.Activity;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Pi address + key, start/stop. Started once, it also comes back after the phone restarts (Boot). */
public class MainActivity extends Activity {
    private final Handler h = new Handler(Looper.getMainLooper());
    private TextView state;
    private final Runnable tick = new Runnable() {
        public void run() {
            state.setText("상태: " + LightService.status);
            h.postDelayed(this, 500);
        }
    };

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        LinearLayout v = new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        v.setPadding(pad, pad * 2, pad, pad);

        TextView about = new TextView(this);
        about.setText("문이 열려 있는 동안 후레쉬를 켭니다(10분 넘게 열려 있으면 끔).\n"
                + "파이 주소: 같은 와이파이면 fitmate-pi.local 또는 파이 IP, USB(adb reverse tcp:8091 tcp:8091)면 127.0.0.1");
        EditText host = new EditText(this), key = new EditText(this);
        host.setHint("파이 주소");
        host.setSingleLine();
        host.setText(LightService.prefs(this).getString("host", "fitmate-pi.local"));
        key.setHint("pi_stream 키");
        key.setSingleLine();
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setText(LightService.prefs(this).getString("key", ""));
        Button start = new Button(this), stop = new Button(this);
        start.setText("시작");
        stop.setText("정지");
        state = new TextView(this);
        state.setPadding(0, pad, 0, 0);
        for (android.view.View x : new android.view.View[]{about, host, key, start, stop, state}) v.addView(x);
        setContentView(v);

        if (Build.VERSION.SDK_INT >= 33) requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        start.setOnClickListener(x -> {
            LightService.prefs(this).edit()
                    .putString("host", host.getText().toString().trim())
                    .putString("key", key.getText().toString().trim())
                    .putBoolean("run", true).apply();
            LightService.start(this);
        });
        stop.setOnClickListener(x -> {
            LightService.prefs(this).edit().putBoolean("run", false).apply();
            stopService(new Intent(this, LightService.class));
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        h.post(tick);
    }

    @Override
    protected void onPause() {
        h.removeCallbacks(tick);
        super.onPause();
    }
}
