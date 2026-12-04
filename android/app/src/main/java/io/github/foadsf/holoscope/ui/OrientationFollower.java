package io.github.foadsf.holoscope.ui;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.database.ContentObserver;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;
import android.view.Surface;

import java.util.Locale;

/**
 * Chooses the activity's orientation, in this order:
 * <ol>
 *     <li>the in-app pin, if set (0, 90, 180 or 270°): it always wins;</li>
 *     <li>otherwise, with the system rotation lock on, the system's own rotation (the user's explicit choice; never
 *     overridden by gravity);</li>
 *     <li>otherwise gravity, the way camera apps do: a phone on a desk stand is often too flat for the platform's
 *     listener, which then proposes nothing, while any in-plane gravity above {@link #FLAT_FRACTION} of g decides
 *     here. The orientation changes only once gravity is {@link #HYSTERESIS_DEG} past the 45° boundary for
 *     {@link #STABLE_MS}; while flat the last orientation stays, and it is remembered across launches.</li>
 * </ol>
 * The pin and the last gravity orientation are kept in shared preferences. The activity must handle orientation in
 * configChanges, so a change never restarts it or the camera session. A rotation of 90° means the phone is turned so
 * its right edge is up (the platform's ROTATION_90 on a phone).
 */
public final class OrientationFollower implements SensorEventListener {
    /** In-plane gravity below this fraction of g (about 11° from flat) is ambiguous: keep the last orientation. */
    public static final double FLAT_FRACTION = 0.2;
    public static final double HYSTERESIS_DEG = 20;
    public static final long STABLE_MS = 300;
    /** Pin value meaning "not pinned". */
    public static final int AUTO = -1;
    private static final String PREFS = "ui", KEY = "device_rotation", PIN = "pin_rotation";

    /** What decides the orientation now, for the UI's badge and the logs. */
    public enum Source { PIN, SYSTEM_LOCK, GRAVITY }

    public interface Listener {
        void onOrientationSource(Source source, int pin);
    }

    private final Activity activity;
    private final SharedPreferences prefs;
    private final Handler main = new Handler(Looper.getMainLooper());
    private Listener listener;
    private SensorManager sm;
    private boolean lowPass, registered;
    private final float[] g = new float[3];
    private boolean haveG;
    private int current;        // gravity's device rotation: 0, 90, 180, 270
    private int pin;
    private int candidate = -1;
    private long candidateSince;
    private long lastLogMs;
    private Source source;
    private final ContentObserver lockObserver = new ContentObserver(main) {
        @Override
        public void onChange(boolean selfChange) {
            reevaluate();
        }
    };

    public OrientationFollower(Activity a) {
        activity = a;
        prefs = a.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        current = prefs.getInt(KEY, 0);
        pin = prefs.getInt(PIN, AUTO);
    }

    public void setListener(Listener l) {
        listener = l;
    }

    /** Applies the remembered pin, lock rule or gravity orientation; call in onCreate before the content view. */
    public void restore() {
        reevaluate();
    }

    public void start() {
        activity.getContentResolver().registerContentObserver(
                Settings.System.getUriFor(Settings.System.ACCELEROMETER_ROTATION), false, lockObserver);
        activity.getContentResolver().registerContentObserver(
                Settings.System.getUriFor(Settings.System.USER_ROTATION), false, lockObserver);
        sm = (SensorManager) activity.getSystemService(Context.SENSOR_SERVICE);
        Sensor s = null;
        if (sm != null) {
            s = sm.getDefaultSensor(Sensor.TYPE_GRAVITY);
            lowPass = s == null;
            if (s == null) s = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        }
        haveG = false;
        registered = s != null && sm.registerListener(this, s, SensorManager.SENSOR_DELAY_UI);
        reevaluate();
    }

    public void stop() {
        activity.getContentResolver().unregisterContentObserver(lockObserver);
        if (sm != null && registered) sm.unregisterListener(this);
        registered = false;
        sm = null;
        candidate = -1;
    }

    public int pin() {
        return pin;
    }

    /** One tap of the pin control: Auto → 0 → 90 → 180 → 270 → Auto. Returns the new pin. */
    public int cyclePin() {
        pin = nextPin(pin);
        prefs.edit().putInt(PIN, pin).apply();
        Log.i("holoscope.ui", "orient pin=" + pin);
        reevaluate();
        return pin;
    }

    static int nextPin(int p) {
        return p == AUTO ? 0 : p >= 270 ? AUTO : p + 90;
    }

    private boolean systemLockOn() {
        return Settings.System.getInt(activity.getContentResolver(), Settings.System.ACCELEROMETER_ROTATION, 1) == 0;
    }

    /** Applies the rule in force now. */
    private void reevaluate() {
        Source s;
        int req;
        if (pin != AUTO) {
            s = Source.PIN;
            req = screenOrientation(pin, naturalLandscape());
        } else if (systemLockOn()) {
            s = Source.SYSTEM_LOCK;
            req = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;  // the system shows its locked user_rotation
        } else if (registered) {
            s = Source.GRAVITY;
            req = screenOrientation(current, naturalLandscape());
        } else {
            s = Source.SYSTEM_LOCK;  // no gravity sensor: the platform decides
            req = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;
        }
        if (s != source) Log.i("holoscope.ui", "orient source=" + s + " pin=" + pin + " gravity_rot=" + current);
        source = s;
        if (activity.getRequestedOrientation() != req) activity.setRequestedOrientation(req);
        if (listener != null) listener.onOrientationSource(s, pin);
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
            // gravity_rot is what gravity alone would choose; display_rot is what the screen shows now (the pin or
            // the system lock may differ from gravity).
            Log.i("holoscope.ui", String.format(Locale.US,
                    "orient g=%.2f,%.2f,%.2f angle=%.1f gravity_rot=%d display_rot=%d source=%s",
                    g[0], g[1], g[2], angleDeg(g[0], g[1]), current, displayDeg(), source));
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
        Log.i("holoscope.ui", "orient gravity_rot=" + current);
        if (source == Source.GRAVITY) reevaluate();
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** Direction of "up" in the screen plane, degrees: 0 = natural up, 90 = the device's right edge up. */
    static double angleDeg(double gx, double gy) {
        return (Math.toDegrees(Math.atan2(gx, gy)) + 360) % 360;
    }

    /**
     * The device rotation (0, 90, 180, 270) for gravity (gx, gy, gz) in device coordinates, given the one in use.
     * Pure; unit-tested.
     */
    static int decide(double gx, double gy, double gz, int current) {
        double n = Math.sqrt(gx * gx + gy * gy + gz * gz), plane = Math.hypot(gx, gy);
        if (!(n > 0) || plane < FLAT_FRACTION * n) return current;
        double a = angleDeg(gx, gy);
        double d = Math.abs(((a - current) % 360 + 540) % 360 - 180);  // 0..180 from the current orientation
        if (d <= 45 + HYSTERESIS_DEG) return current;
        return (int) (Math.round(a / 90.0) % 4) * 90;
    }

    /**
     * Requested orientation for a device rotation. On a phone (natural portrait), turned so its right edge is up is
     * the platform's ROTATION_90, i.e. SCREEN_ORIENTATION_LANDSCAPE.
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

    private int displayDeg() {
        //noinspection deprecation
        return activity.getWindowManager().getDefaultDisplay().getRotation() * 90;
    }

    private boolean naturalLandscape() {
        //noinspection deprecation
        int rot = activity.getWindowManager().getDefaultDisplay().getRotation();
        boolean land = activity.getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE;
        boolean turned = rot == Surface.ROTATION_90 || rot == Surface.ROTATION_270;
        return land != turned;
    }
}
