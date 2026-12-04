package io.github.foadsf.holoscope;

import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;

/**
 * Accelerometer samples of the last two seconds. Their mean over a still window is the direction of gravity, which
 * the object-plane model uses to undo the phone's tilt over the specimen (docs/MEASURE.md); the spread says whether
 * the phone was still. Thread-safe.
 */
final class GravityMeter implements SensorEventListener {
    private static final int N = 512;
    private final long[] t = new long[N];
    private final float[][] v = new float[N][3];
    private int head, count;
    private SensorManager sm;

    void start(SensorManager sm) {
        this.sm = sm;
        Sensor a = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        if (a != null) sm.registerListener(this, a, 10_000);  // 100 Hz
    }

    void stop() {
        if (sm != null) sm.unregisterListener(this);
        sm = null;
    }

    boolean available() {
        synchronized (this) {
            return count > 0;
        }
    }

    @Override
    public synchronized void onSensorChanged(SensorEvent e) {
        t[head] = e.timestamp;
        v[head][0] = e.values[0];
        v[head][1] = e.values[1];
        v[head][2] = e.values[2];
        head = (head + 1) % N;
        if (count < N) count++;
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** Mean and standard deviation over the window before the newest sample: {mx, my, mz, sx, sy, sz, n}; null if none. */
    synchronized double[] mean(long windowNs) {
        if (count == 0) return null;
        long newest = t[(head - 1 + N) % N];
        double[] s = new double[3], q = new double[3];
        int n = 0;
        for (int i = 0; i < count; i++) {
            int k = (head - 1 - i + N) % N;
            if (newest - t[k] > windowNs) break;
            for (int j = 0; j < 3; j++) {
                s[j] += v[k][j];
                q[j] += (double) v[k][j] * v[k][j];
            }
            n++;
        }
        double[] r = new double[7];
        for (int j = 0; j < 3; j++) {
            r[j] = s[j] / n;
            r[3 + j] = Math.sqrt(Math.max(0, q[j] / n - r[j] * r[j]));
        }
        r[6] = n;
        return r;
    }

    /** Samples within [t0, t1] as {t, x, y, z} rows, oldest first (for the capture file). */
    synchronized double[][] between(long t0, long t1) {
        java.util.ArrayList<double[]> out = new java.util.ArrayList<>();
        for (int i = count - 1; i >= 0; i--) {
            int k = (head - 1 - i + N) % N;
            if (t[k] >= t0 && t[k] <= t1) out.add(new double[]{t[k], v[k][0], v[k][1], v[k][2]});
        }
        return out.toArray(new double[0][]);
    }
}
