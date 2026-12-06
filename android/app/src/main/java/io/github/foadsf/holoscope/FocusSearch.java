package io.github.foadsf.holoscope;

/**
 * Focus-peak search: the focus distance where a contrast measure peaks, from samples taken while the lens steps
 * through a range. Pure logic, unit-tested; G-SCALE-2 relies on it (an object that merely looks sharp can lie
 * anywhere within the depth of field; the fitted peak locates it to a fraction of that).
 */
final class FocusSearch {
    private FocusSearch() {
    }

    /** G-SCALE-0 (d): a sample's reported focus must be this close to its step, diopters (half the check's step). */
    static final double SAMPLE_TOL = 0.03;
    /** A step with no settled frame by then is dropped, milliseconds. */
    static final long STEP_TIMEOUT_MS = 1000;
    /** A frame's own result must arrive at least this many results after the step's request. */
    static final long MIN_RESULTS_AFTER = 2;

    /**
     * Whether a scored frame counts for a step: its own capture result (matched by sensor timestamp) arrived at least
     * MIN_RESULTS_AFTER results after the step was requested, reports the lens STATIONARY (or no lens state at all),
     * and reports a focus within SAMPLE_TOL of the step. lensState is CaptureResult.LENS_STATE or null.
     */
    static boolean settled(long resultSeq, long requestSeq, Integer lensState, Float reportedD, float stepD) {
        if (resultSeq < requestSeq + MIN_RESULTS_AFTER) return false;
        if (lensState != null && lensState != 0 /* CaptureResult.LENS_STATE_STATIONARY */) return false;
        return reportedD != null && Math.abs((double) reportedD - stepD) <= SAMPLE_TOL + 1e-6;  // float rounding
    }

    /** The full search's coarse pass: this many steps over the lens's own range [0, minFocusD]. */
    static final int COARSE_STEPS = 9;
    /** The fine pass: this many steps across ±FINE_HALF_RANGE_D around the best coarse step, inside the lens's range. */
    static final int FINE_STEPS = 9;
    static final double FINE_HALF_RANGE_D = 0.75;
    /** The quick search from the last good focus: this many steps across ±LOCAL_HALF_RANGE_D around it. */
    static final int LOCAL_STEPS = 5;
    static final double LOCAL_HALF_RANGE_D = 0.4;
    /** Settled frames scored per step: one; the wait is for the lens to settle, not a fixed number of frames. */
    static final int SAMPLES_PER_STEP = 1;

    /** The quick search's [lo, hi] around the last good focus, kept inside [0, minFocusD]. */
    static float[] localRange(double lastGoodD, double minFocusD) {
        double lo = Math.max(0, lastGoodD - LOCAL_HALF_RANGE_D), hi = Math.min(minFocusD, lastGoodD + LOCAL_HALF_RANGE_D);
        return new float[]{(float) lo, (float) hi};
    }
    /** The fine pass's [lo, hi] around the coarse peak, kept inside [0, minFocusD]. */
    static float[] fineRange(double coarsePeak, double minFocusD) {
        double lo = Math.max(0, coarsePeak - FINE_HALF_RANGE_D), hi = Math.min(minFocusD, coarsePeak + FINE_HALF_RANGE_D);
        return new float[]{(float) lo, (float) hi};
    }

    /** The step with the highest score (the coarse pass's best step), or NaN without samples. */
    static double bestStep(float[] d, double[] score) {
        int n = Math.min(d.length, score.length), best = 0;
        if (n == 0) return Double.NaN;
        for (int i = 1; i < n; i++) if (score[i] > score[best]) best = i;
        return d[best];
    }

    /**
     * Whether a pass's best sample is its first or last kept step at an end of the lens's range: the pass [lo, hi]
     * reaches 0 or minFocusD on that side. Such a pass has no peak (peak() is NaN); this says why.
     */
    static boolean atRangeEnd(float[] d, double[] score, float lo, float hi, double minFocusD) {
        int n = Math.min(d.length, score.length), best = 0;
        if (n == 0) return false;
        for (int i = 1; i < n; i++) if (score[i] > score[best]) best = i;
        return (best == 0 && lo <= 0) || (best == n - 1 && hi >= minFocusD);
    }

    /**
     * VCM pre-wind (#113 part 4): before a park or a stack's first slice, the lens settles this far below its target,
     * so it lands coming from far focus, the same side as every sweep step (sweeps run far to near).
     */
    static final float PREWIND_D = 0.5f;

    /** Where to settle first so the lens reaches target from far focus; never past infinity (0 D). */
    static float prewindD(float target) {
        return Math.max(0f, target - PREWIND_D);
    }

    /** A target at infinity has nothing below it. */
    static boolean needsPrewind(float target) {
        return target > 0f;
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
     * evenly spaced). NaN when there is no peak: fewer than three samples, a flat curve (max/min below 1.05), or the
     * best sample at either end of the sweep (G-SCALE-0 (d): an end of the sweep is not a peak).
     */
    static double peak(float[] d, double[] score) {
        return peak(d, score, FLAT_RATIO);
    }

    /** A curve whose best score is below this many times its lowest is flat: no peak (a full pass). */
    static final double FLAT_RATIO = 1.05;
    /**
     * The quick pass from the last good focus spans only +-LOCAL_HALF_RANGE_D, where the curve is nearly flat (on the
     * SM-N950F at 8.3 D the scores across +-0.4 D differ by under 5 %), so any interior best counts there; its error
     * is bounded by that window around a focus already found.
     */
    static final double LOCAL_FLAT_RATIO = 1.0;

    /** peak() with a given flat-curve ratio. */
    static double peak(float[] d, double[] score, double flatRatio) {
        int n = Math.min(d.length, score.length);
        if (n < 3) return Double.NaN;
        int best = 0;
        double mn = Double.POSITIVE_INFINITY;
        for (int i = 0; i < n; i++) {
            if (score[i] > score[best]) best = i;
            mn = Math.min(mn, score[i]);
        }
        if (!(score[best] > 0) || score[best] < flatRatio * mn) return Double.NaN;
        if (best == 0 || best == n - 1) return Double.NaN;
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
