package io.github.foadsf.holoscope;

/**
 * Focus-peak search: the focus distance where a contrast measure peaks, from samples taken while the lens steps
 * through a range. Pure logic, unit-tested; G-SCALE-2 relies on it (an object that merely looks sharp can lie
 * anywhere within the depth of field; the fitted peak locates it to a fraction of that).
 */
final class FocusSearch {
    private FocusSearch() {
    }

    /** Diopter steps from far to near across [lo, hi], including both ends (n ≥ 2). */
    static float[] steps(float lo, float hi, int n) {
        n = Math.max(2, n);
        float[] s = new float[n];
        for (int i = 0; i < n; i++) s[i] = lo + (hi - lo) * i / (n - 1);
        return s;
    }

    /**
     * Peak of score(d) by a parabola through the best sample and its neighbours (in diopters; the samples need not be
     * evenly spaced). Returns the best sample itself at either end of the range, and NaN when there is no usable
     * signal (fewer than three samples, or a flat curve: max/min below 1.05).
     */
    static double peak(float[] d, double[] score) {
        int n = Math.min(d.length, score.length);
        if (n < 3) return Double.NaN;
        int best = 0;
        double mn = Double.POSITIVE_INFINITY;
        for (int i = 0; i < n; i++) {
            if (score[i] > score[best]) best = i;
            mn = Math.min(mn, score[i]);
        }
        if (!(score[best] > 0) || score[best] < 1.05 * mn) return Double.NaN;
        if (best == 0 || best == n - 1) return d[best];
        double x0 = d[best - 1], x1 = d[best], x2 = d[best + 1];
        double y0 = score[best - 1], y1 = score[best], y2 = score[best + 1];
        double den = (x0 - x1) * (x0 - x2) * (x1 - x2);
        if (den == 0) return x1;
        double a = (x2 * (y1 - y0) + x1 * (y0 - y2) + x0 * (y2 - y1)) / den;
        double b = (x2 * x2 * (y0 - y1) + x1 * x1 * (y2 - y0) + x0 * x0 * (y1 - y2)) / den;
        if (a >= 0) return x1;
        double v = -b / (2 * a);
        return Math.max(Math.min(x0, x2), Math.min(Math.max(x0, x2), v));
    }
}
