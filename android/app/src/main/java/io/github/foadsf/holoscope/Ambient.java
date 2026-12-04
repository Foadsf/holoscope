package io.github.foadsf.holoscope;

import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;

import org.json.JSONObject;

import java.util.List;

/**
 * The ambient light level over a capture run, for its report: the rear ambient light sensor when the device lists one
 * (a light sensor whose name says rear or ALC, e.g. "bio_alc"). The project covers the back of the phone only, so the
 * default light sensor (on the front) is never used: without a rear one the report says so. On the test phone the rear
 * sensor is listed but refuses an app's registration (it needs com.samsung.permission.HRM_EXT), so the report shows
 * registered false and no samples. Logged, not gated.
 */
final class Ambient implements SensorEventListener {
    private final SensorManager sm;
    private final Sensor sensor;
    private double sum, min = Double.MAX_VALUE, max = -Double.MAX_VALUE;
    private int n;

    private Ambient(SensorManager sm, Sensor s) {
        this.sm = sm;
        this.sensor = s;
    }

    /** Starts logging; never null (a device without a light sensor reports that). */
    static Ambient start(Context ctx) {
        SensorManager sm = ctx == null ? null : (SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE);
        Sensor pick = null;
        if (sm != null) {
            List<Sensor> all = sm.getSensorList(Sensor.TYPE_ALL);
            for (Sensor s : all) {
                String nm = s.getName() == null ? "" : s.getName().toLowerCase(java.util.Locale.ROOT);
                String ty = s.getStringType() == null ? "" : s.getStringType().toLowerCase(java.util.Locale.ROOT);
                boolean light = s.getType() == Sensor.TYPE_LIGHT || ty.contains("light") || ty.contains("alc")
                        || nm.contains("light") || nm.contains("alc");
                if (light && (nm.contains("alc") || ty.contains("alc") || nm.contains("rear"))) {
                    pick = s;
                    break;
                }
            }
        }
        Ambient a = new Ambient(sm, pick);
        if (sm != null && pick != null) {
            try {
                a.registered = sm.registerListener(a, pick, SensorManager.SENSOR_DELAY_FASTEST);
            } catch (SecurityException e) {  // a vendor sensor behind a permission the app cannot hold
                a.refused = e.getMessage();
            }
        }
        return a;
    }

    private boolean registered;
    private String refused;

    @Override
    public synchronized void onSensorChanged(SensorEvent e) {
        double v = e.values[0];
        sum += v;
        n++;
        min = Math.min(min, v);
        max = Math.max(max, v);
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** Stops logging and returns {sensor, type, samples, mean, min, max} (values in the sensor's unit, lux). */
    synchronized JSONObject stop() {
        if (sm != null) sm.unregisterListener(this);
        JSONObject j = new JSONObject();
        try {
            if (sensor == null) return j.put("sensor", JSONObject.NULL).put("note", "no rear ambient light sensor listed to the app");
            j.put("sensor", sensor.getName()).put("type", sensor.getStringType()).put("samples", n)
                    .put("registered", registered);
            if (refused != null) j.put("note", "registration refused: " + refused);
            if (n > 0) j.put("mean", sum / n).put("min", min).put("max", max);
        } catch (Exception ignored) {
        }
        return j;
    }
}
