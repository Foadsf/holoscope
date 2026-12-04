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
 * (a light sensor whose name says rear or ALC, e.g. "bio_alc"), else the default light sensor. Logged, not gated.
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
                boolean light = s.getType() == Sensor.TYPE_LIGHT || ty.contains("light") || nm.contains("alc");
                if (light && (nm.contains("alc") || nm.contains("rear"))) {
                    pick = s;
                    break;
                }
            }
            if (pick == null) pick = sm.getDefaultSensor(Sensor.TYPE_LIGHT);
        }
        Ambient a = new Ambient(sm, pick);
        if (sm != null && pick != null) sm.registerListener(a, pick, SensorManager.SENSOR_DELAY_FASTEST);
        return a;
    }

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
            if (sensor == null) return j.put("sensor", JSONObject.NULL).put("note", "no light sensor");
            j.put("sensor", sensor.getName()).put("type", sensor.getStringType()).put("samples", n);
            if (n > 0) j.put("mean", sum / n).put("min", min).put("max", max);
        } catch (Exception ignored) {
        }
        return j;
    }
}
