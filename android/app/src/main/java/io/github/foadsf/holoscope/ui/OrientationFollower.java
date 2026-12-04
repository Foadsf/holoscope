package io.github.foadsf.holoscope.ui;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.SystemClock;
import android.util.Log;
import android.view.Surface;

import java.util.Locale;

/**
 * Turns the activity to match how the phone is held, from gravity, whatever the system rotation lock says, the way
 * camera apps do. A phone on a desk stand is often tilted too far towards flat for the platform's own orientation
 * listener, which then proposes nothing and leaves the UI sideways; here any in-plane gravity above
 * {@link #FLAT_FRACTION} of g decides. Hysteresis: the orientation changes only once gravity is {@link #HYSTERESIS_DEG}
 * past the 45° boundary and stays there for {@link #STABLE_MS}. While the phone lies flat the last orientation stays,
 * and it is remembered across launches. The activity must handle orientation in configChanges so nothing restarts.
 */
public final class OrientationFollower implements SensorEventListener {
    /** In-plane gravity below this fraction of g (about 11° from flat) is ambiguous: keep the last orientation. */
    public static final double FLAT_FRACTION = 0.2;
    public static final double HYSTERESIS_DEG = 20;
    public static final long STABLE_MS = 300;
    private static final String PREFS = "ui", KEY = "device_rotation";

    private final Activity activity;
    private final SharedPreferences prefs;
    private SensorManager sm;
    private boolean lowPass;
    private final float[] g = new float[3];
    private boolean haveG;
    private int current;        // device rotation now applied: 0, 90, 180, 270
    private int candidate = -1;
    private long candidateSince;
    private long lastLogMs;

    public OrientationFollower(Activity a) {
        activity = a;
        prefs = a.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        current = prefs.getInt(KEY, 0);
    }

    /** Applies the remembered orientation; call in onCreate before the content view. */
    public void restore() {
        apply(current);
    }

    public void start() {
        sm = (SensorManager) activity.getSystemService(Context.SENSOR_SERVICE);
        if (sm == null) return;
        Sensor s = sm.getDefaultSensor(Sensor.TYPE_GRAVITY);
        lowPass = s == null;
        if (s == null) s = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        if (s == null) return;  // no sensor: the platform's own rule stays in charge
        haveG = false;
        sm.registerListener(this, s, SensorManager.SENSOR_DELAY_UI);
    }

    public void stop() {
        if (sm != null) sm.unregisterListener(this);
        sm = null;
        candidate = -1;
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        if (lowPass && haveG) {
            for (int i = 0; i < 3; i++) g[i] += 0.2f * (e.values[i] - g[i]);
        } else {
            System.arraycopy(e.values, 0, g, 0, 3);
            haveG = true;
        }
        int next = decide(g[0], g[1], g[2], current);
        long now = SystemClock.uptimeMillis();
        if (now - lastLogMs > 1000) {
            lastLogMs = now;
            Log.i("holoscope.ui", String.format(Locale.US, "orient g=%.2f,%.2f,%.2f angle=%.1f rot=%d",
                    g[0], g[1], g[2], angleDeg(g[0], g[1]), current));
        }
        if (next == current) {
            candidate = -1;
            return;
        }
        if (next != candidate) {
            candidate = next;
            candidateSince = now;
            return;
        }
        if (now - candidateSince < STABLE_MS) return;
        current = next;
        candidate = -1;
        prefs.edit().putInt(KEY, current).apply();
        Log.i("holoscope.ui", "orient change rot=" + current);
        apply(current);
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** Direction of "up" in the screen plane, degrees: 0 = natural up, 90 = the device's right edge up. */
    static double angleDeg(double gx, double gy) {
        return (Math.toDegrees(Math.atan2(gx, gy)) + 360) % 360;
    }

    /**
     * The device rotation (0, 90, 180, 270; 90 = turned so that its right edge is up) for gravity (gx, gy, gz) in
     * device coordinates, given the one in use. Pure; unit-tested.
     */
    static int decide(double gx, double gy, double gz, int current) {
        double n = Math.sqrt(gx * gx + gy * gy + gz * gz), plane = Math.hypot(gx, gy);
        if (!(n > 0) || plane < FLAT_FRACTION * n) return current;
        double a = angleDeg(gx, gy);
        double d = Math.abs(((a - current) % 360 + 540) % 360 - 180);  // 0..180 from the current orientation
        if (d <= 45 + HYSTERESIS_DEG) return current;
        return (int) (Math.round(a / 90.0) % 4) * 90;
    }

    private void apply(int deviceRotation) {
        activity.setRequestedOrientation(screenOrientation(deviceRotation, naturalLandscape()));
    }

    /**
     * Requested orientation for a device rotation. On a phone (natural portrait), turning it so its right edge is up
     * is the platform's ROTATION_90, i.e. SCREEN_ORIENTATION_LANDSCAPE.
     */
    static int screenOrientation(int deviceRotation, boolean naturalLandscape) {
        int r = naturalLandscape ? (deviceRotation + 90) % 360 : deviceRotation;
        switch (r) {
            case 90: return ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE;
            case 180: return ActivityInfo.SCREEN_ORIENTATION_REVERSE_PORTRAIT;
            case 270: return ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE;
            default: return ActivityInfo.SCREEN_ORIENTATION_PORTRAIT;
        }
    }

    private boolean naturalLandscape() {
        //noinspection deprecation
        int rot = activity.getWindowManager().getDefaultDisplay().getRotation();
        boolean land = activity.getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE;
        boolean turned = rot == Surface.ROTATION_90 || rot == Surface.ROTATION_270;
        return land != turned;
    }
}
