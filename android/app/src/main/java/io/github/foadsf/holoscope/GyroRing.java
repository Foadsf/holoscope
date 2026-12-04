package io.github.foadsf.holoscope;

import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;

/**
 * The last seconds of gyroscope samples (on the camera's clock when the camera reports REALTIME timestamps), so a
 * frame can carry |omega| at its mid-exposure, the capture engine can compute each frame's motion blur
 * (ShakeModel), and the UI can show how still the phone is. Thread-safe.
 */
final class GyroRing implements SensorEventListener {
    private static final int N = 4096;  // about 8 s at 500 Hz
    private final long[] t = new long[N];
    private final float[] w = new float[N], x = new float[N], y = new float[N], z = new float[N];
    private int head, count;
    private SensorManager sm;

    void start(SensorManager sm) {
        this.sm = sm;
        Sensor g = sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE);
        if (g != null) sm.registerListener(this, g, SensorManager.SENSOR_DELAY_FASTEST);
    }

    void stop() {
        if (sm != null) sm.unregisterListener(this);
        sm = null;
    }

    @Override
    public synchronized void onSensorChanged(SensorEvent e) {
        float a = e.values[0], b = e.values[1], c = e.values[2];
        t[head] = e.timestamp;
        x[head] = a;
        y[head] = b;
        z[head] = c;
        w[head] = (float) Math.sqrt(a * a + b * b + c * c);
        head = (head + 1) % N;
        if (count < N) count++;
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** |omega| (rad/s) of the sample nearest tNs, NaN when none is within 20 ms. */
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

    /** Peak |omega| over the last windowNs before the newest sample (NaN without samples). */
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

    /** Newest sample time (ns), or Long.MIN_VALUE without samples. */
    synchronized long newest() {
        return count == 0 ? Long.MIN_VALUE : t[(head - 1 + N) % N];
    }

    /** Samples with t in [t0 - margin, t1 + margin], oldest first: {t[], x[], y[], z[]} as a Samples. */
    synchronized Samples window(long t0, long t1, long marginNs) {
        int n = 0;
        for (int i = 0; i < count; i++) {
            int k = (head - count + i + N) % N;
            if (t[k] >= t0 - marginNs && t[k] <= t1 + marginNs) n++;
        }
        Samples s = new Samples(n);
        int j = 0;
        for (int i = 0; i < count; i++) {
            int k = (head - count + i + N) % N;
            if (t[k] >= t0 - marginNs && t[k] <= t1 + marginNs) {
                s.t[j] = t[k];
                s.x[j] = x[k];
                s.y[j] = y[k];
                s.z[j] = z[k];
                j++;
            }
        }
        return s;
    }

    static final class Samples {
        final long[] t;
        final float[] x, y, z;
        final int n;

        Samples(int n) {
            this.n = n;
            t = new long[n];
            x = new float[n];
            y = new float[n];
            z = new float[n];
        }
    }
}
