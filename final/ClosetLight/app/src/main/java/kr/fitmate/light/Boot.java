package kr.fitmate.light;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** The phone restarted: start again if it was running (not stopped with 정지). */
public class Boot extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(i.getAction()) && LightService.prefs(c).getBoolean("run", false))
            LightService.start(c);
    }
}
