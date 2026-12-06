package io.github.foadsf.holoscope;

/**
 * Motion blur of a frame from the gyroscope: the rotation over the exposure window, integrated to an image path in
 * pixels, and its RMS radius about its mean (the "predicted blur", docs/gates/CAPTURE.md). Pure, unit-tested; the
 * host twin is python/holoscope/shake.py.
 *
 * Axes (Android device frame: x right, y up, z out of the screen; the back camera looks along -z): a rotation
 * theta_x moves the image by +f theta_x along the sensor's columns and theta_y by -f theta_y along its rows for a
 * sensor mounted at 90 degrees (the usual back camera); other mountings rotate that by (orientation - 90). The
 * host measures the clock offset and checks the mapping against image motion (G-SHAKE-1).
 */
final class ShakeModel {
    private ShakeModel() {
    }

    /** Result of {@link #path}: RMS radius (px), extent (max distance from the start, px), end displacement. */
    static final class Blur {
        double rmsPx, extentPx, du, dv;
        int samples;
    }

    /**
     * Image path over [t0, t1] from gyro samples (t ascending, ns; rad/s), linear between samples, integrated with
     * the trapezoid rule at the samples inside the window plus both window ends. fPx: focal length in pixels.
     * Returns null when the samples do not cover the window (gap > maxGapNs at either end or inside).
     */
    static Blur path(long[] t, float[] wx, float[] wy, int n, long t0, long t1, double fPx, int sensorOrientation,
                     long maxGapNs) {
        if (n < 2 || t1 <= t0 || t[0] > t0 || t[n - 1] < t1) return null;
        // first sample after t0: a sample at t0 itself is the window's start (t[0] <= t0 here, so i >= 1)
        int i = Math.max(1, lowerBound(t, n, t0));
        if (i >= n) return null;
        // integration points: t0, the samples strictly inside, t1
        int m = 2;
        for (int k = i; k < n && t[k] < t1; k++) m++;
        long[] tt = new long[m];
        double[] ax = new double[m], ay = new double[m];
        tt[0] = t0;
        ax[0] = interp(t, wx, i, t0);
        ay[0] = interp(t, wy, i, t0);
        int j = 1;
        for (int k = i; k < n && t[k] < t1; k++, j++) {
            tt[j] = t[k];
            ax[j] = wx[k];
            ay[j] = wy[k];
        }
        int e = lowerBound(t, n, t1);
        tt[j] = t1;
        ax[j] = interp(t, wx, Math.max(1, e), t1);
        ay[j] = interp(t, wy, Math.max(1, e), t1);
        for (int k = 1; k < m; k++) if (tt[k] - tt[k - 1] > maxGapNs) return null;
        if (t[i] - t[i - 1] > maxGapNs || (e < n && e > 0 && t[e] - t[e - 1] > maxGapNs)) return null;
        double c = Math.cos(Math.toRadians(sensorOrientation - 90)), s = Math.sin(Math.toRadians(sensorOrientation - 90));
        double[] u = new double[m], v = new double[m];
        double thx = 0, thy = 0;
        for (int k = 0; k < m; k++) {
            if (k > 0) {
                double dt = (tt[k] - tt[k - 1]) * 1e-9;
                thx += 0.5 * (ax[k] + ax[k - 1]) * dt;
                thy += 0.5 * (ay[k] + ay[k - 1]) * dt;
            }
            double du = fPx * thx, dv = -fPx * thy;
            u[k] = c * du - s * dv;
            v[k] = s * du + c * dv;
        }
        // time-weighted mean and RMS radius of the path (each segment weighted by its duration)
        double tw = 0, mu = 0, mv = 0;
        for (int k = 1; k < m; k++) {
            double w = tt[k] - tt[k - 1];
            mu += w * 0.5 * (u[k] + u[k - 1]);
            mv += w * 0.5 * (v[k] + v[k - 1]);
            tw += w;
        }
        mu /= tw;
        mv /= tw;
        double r2 = 0, ext = 0;
        for (int k = 1; k < m; k++) {
            double w = tt[k] - tt[k - 1];
            // exact mean of |p - mean|^2 along the straight segment: (|a|^2 + a.b + |b|^2) / 3
            double au = u[k - 1] - mu, av = v[k - 1] - mv, bu = u[k] - mu, bv = v[k] - mv;
            r2 += w * (au * au + av * av + au * bu + av * bv + bu * bu + bv * bv) / 3.0;
            ext = Math.max(ext, Math.hypot(u[k] - u[0], v[k] - v[0]));
        }
        Blur out = new Blur();
        out.rmsPx = Math.sqrt(r2 / tw);
        out.extentPx = ext;
        out.du = u[m - 1] - u[0];
        out.dv = v[m - 1] - v[0];
        out.samples = m;
        return out;
    }

    private static int lowerBound(long[] t, int n, long x) {
        int lo = 0, hi = n;
        while (lo < hi) {
            int mid = (lo + hi) >>> 1;
            if (t[mid] < x) lo = mid + 1;
            else hi = mid;
        }
        return lo;
    }

    /** Value at x between samples i-1 and i (clamped). */
    private static double interp(long[] t, float[] w, int i, long x) {
        if (i <= 0) return w[0];
        if (i >= t.length) return w[t.length - 1];
        long a = t[i - 1], b = t[i];
        if (b == a) return w[i];
        double f = Math.max(0, Math.min(1, (x - a) / (double) (b - a)));
        return w[i - 1] + f * (w[i] - w[i - 1]);
    }
}
