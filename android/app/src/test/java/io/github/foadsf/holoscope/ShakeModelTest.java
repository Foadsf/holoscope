package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/** ShakeModel: the gyro path over an exposure, its RMS radius and its axes. */
public class ShakeModelTest {
    private static final int N = 101;

    private static long[] times(long t0, long step) {
        long[] t = new long[N];
        for (int i = 0; i < N; i++) t[i] = t0 + i * step;
        return t;
    }

    private static float[] constant(float v) {
        float[] a = new float[N];
        java.util.Arrays.fill(a, v);
        return a;
    }

    @Test
    public void aWindowStartingOnTheFirstSampleIsMeasured() {
        // issue #103: t0 == t[0] was refused (the first sample at or after t0 had to be the second)
        long[] t = times(0, 2_000_000L);
        ShakeModel.Blur b = ShakeModel.path(t, constant(0.1f), constant(0f), N, 0L, 10_000_000L, 3000, 90, 15_000_000L);
        assertNotNull(b);
        assertEquals(3.0, b.extentPx, 1e-3);
    }
    @Test
    public void constantRateGivesALineOfKnownLength() {
        long[] t = times(0, 2_000_000L);  // 500 Hz over 200 ms
        // 0.1 rad/s about x for 10 ms at f = 3000 px: a 3 px line along +u (sensor at 90 degrees)
        ShakeModel.Blur b = ShakeModel.path(t, constant(0.1f), constant(0f), N, 50_000_000L, 60_000_000L, 3000, 90,
                15_000_000L);
        assertNotNull(b);
        assertEquals(3.0, b.extentPx, 1e-3);
        assertEquals(3.0 / Math.sqrt(12), b.rmsPx, 1e-3);
        assertEquals(3.0, b.du, 1e-3);
        assertEquals(0.0, b.dv, 1e-6);
        // about y: along -v
        ShakeModel.Blur c = ShakeModel.path(t, constant(0f), constant(0.1f), N, 50_000_000L, 60_000_000L, 3000, 90,
                15_000_000L);
        assertEquals(-3.0, c.dv, 1e-3);
        // a sensor mounted at 270 degrees turns the path by 180
        ShakeModel.Blur d = ShakeModel.path(t, constant(0.1f), constant(0f), N, 50_000_000L, 60_000_000L, 3000, 270,
                15_000_000L);
        assertEquals(-3.0, d.du, 1e-3);
    }

    @Test
    public void stillPhoneHasNoBlurAndAWindowOffTheSamplesHasNone() {
        long[] t = times(0, 2_000_000L);
        ShakeModel.Blur b = ShakeModel.path(t, constant(0f), constant(0f), N, 10_000_000L, 40_000_000L, 3000, 90,
                15_000_000L);
        assertEquals(0.0, b.rmsPx, 1e-12);
        assertNull(ShakeModel.path(t, constant(0f), constant(0f), N, 190_000_000L, 210_000_000L, 3000, 90, 15_000_000L));
    }

    @Test
    public void aGapInTheSamplesIsRefused() {
        long[] t = times(0, 2_000_000L);
        for (int i = 30; i < N; i++) t[i] += 40_000_000L;  // 40 ms hole after 58 ms
        assertNull(ShakeModel.path(t, constant(0f), constant(0f), N, 50_000_000L, 70_000_000L, 3000, 90, 15_000_000L));
    }
}
