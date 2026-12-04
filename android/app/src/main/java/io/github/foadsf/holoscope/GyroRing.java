package io.github.foadsf.holoscope;

import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;

/**
 * The last two seconds of gyroscope samples (on the camera's clock when the camera reports REALTIME timestamps), so a
 * frame can carry |ω| at its mid-exposure and the UI can tell the user the phone is still. Thread-safe.
 */
final class GyroRing implements SensorEventListener {
    private static final int N = 1024;
    private final long[] t = new long[N];
    private final float[] w = new float[N];
    private int head, count;
    private SensorManager sm;

    void start(SensorManager sm) {
        this.sm = sm;
        Sensor g = sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE);
        if (g != null) sm.registerListener(this, g, 2500);  // 400 Hz requested; the platform may cap it
    }

    void stop() {
        if (sm != null) sm.unregisterListener(this);
        sm = null;
    }

    @Override
    public synchronized void onSensorChanged(SensorEvent e) {
        float x = e.values[0], y = e.values[1], z = e.values[2];
        t[head] = e.timestamp;
        w[head] = (float) Math.sqrt(x * x + y * y + z * z);
        head = (head + 1) % N;
        if (count < N) count++;
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** |ω| (rad/s) of the sample nearest tNs, NaN when none is within 20 ms. */
    synchronized float normAt(long tNs) {
        float best = Float.NaN;
        long bestDt = 20_000_000L;
        for (int i = 0; i < count; i++) {
            int k = (head - 1 - i + N) % N;
            long dt = Math.abs(t[k] - tNs);
            if (dt < bestDt) {
                bestDt = dt;
                best = w[k];
            }
        }
        return best;
    }

    /** Peak |ω| over the last windowNs before the newest sample (NaN without samples). */
    synchronized float recentPeak(long windowNs) {
        if (count == 0) return Float.NaN;
        long newest = t[(head - 1 + N) % N];
        float m = 0;
        for (int i = 0; i < count; i++) {
            int k = (head - 1 - i + N) % N;
            if (newest - t[k] > windowNs) break;
            m = Math.max(m, w[k]);
        }
        return m;
    }
}
