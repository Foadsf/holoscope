package io.github.foadsf.holoscope.ui;

/**
 * Stack mode's settings and the focus distances they give: a number of slices spread evenly over a span of focus
 * (diopters) centred on the current focus, kept inside the lens range [0, min focus]. When the span would cross an end
 * of the range it is shifted inwards, so the user still gets the span asked for; a span wider than the range covers
 * the whole range. Pure logic (the sliders map fractions onto it), unit-tested.
 */
public final class StackPlan {
    public static final int MIN_SLICES = 4, MAX_SLICES = 24, DEFAULT_SLICES = 10;
    public static final float MIN_SPAN_D = 0.5f, MAX_SPAN_D = 6.0f, DEFAULT_SPAN_D = 2.0f;

    private StackPlan() {
    }

    /** Slider fraction 0..1 to a slice count, and back. */
    public static int slices(float fraction) {
        float f = Math.max(0f, Math.min(1f, fraction));
        return MIN_SLICES + Math.round(f * (MAX_SLICES - MIN_SLICES));
    }

    public static float slicesFraction(int n) {
        return (clampSlices(n) - MIN_SLICES) / (float) (MAX_SLICES - MIN_SLICES);
    }

    /** Slider fraction 0..1 to a span in diopters (0.1 D steps), and back. */
    public static float spanD(float fraction) {
        float f = Math.max(0f, Math.min(1f, fraction));
        return Math.round((MIN_SPAN_D + f * (MAX_SPAN_D - MIN_SPAN_D)) * 10f) / 10f;
    }

    public static float spanFraction(float spanD) {
        return (clampSpan(spanD) - MIN_SPAN_D) / (MAX_SPAN_D - MIN_SPAN_D);
    }

    public static int clampSlices(int n) {
        return Math.max(MIN_SLICES, Math.min(MAX_SLICES, n));
    }

    public static float clampSpan(float d) {
        return Float.isNaN(d) ? DEFAULT_SPAN_D : Math.max(MIN_SPAN_D, Math.min(MAX_SPAN_D, d));
    }

    /**
     * The focus distances of a stack, ascending (diopters): n slices evenly over span centred on centreD, inside
     * [0, maxD]. Returns null when the lens has no focus range (maxD <= 0) or the centre is unknown.
     */
    public static float[] focusDistances(float centreD, int n, float spanD, float maxD) {
        if (!(maxD > 0f) || Float.isNaN(centreD)) return null;
        n = clampSlices(n);
        float span = Math.min(clampSpan(spanD), maxD);
        float c = Math.max(0f, Math.min(maxD, centreD));
        float lo = c - span / 2f, hi = c + span / 2f;
        if (lo < 0f) {
            hi -= lo;
            lo = 0f;
        }
        if (hi > maxD) {
            lo -= hi - maxD;
            hi = maxD;
        }
        lo = Math.max(0f, lo);
        float[] d = new float[n];
        for (int i = 0; i < n; i++) d[i] = lo + (hi - lo) * i / (n - 1);
        return d;
    }
}
