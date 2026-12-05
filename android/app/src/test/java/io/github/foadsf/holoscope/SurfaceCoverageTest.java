package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class SurfaceCoverageTest {
    /** Search steps 0..10 D (21) with a Gaussian contrast peak per tile at the given diopters (NaN: flat tile). */
    private static double[][] tiles(float[] steps, double... peaks) {
        double[][] t = new double[steps.length][peaks.length];
        for (int i = 0; i < steps.length; i++)
            for (int k = 0; k < peaks.length; k++)
                t[i][k] = Double.isNaN(peaks[k]) ? 10 : 10 + 100 * Math.exp(-Math.pow((steps[i] - peaks[k]) / 0.8, 2));
        return t;
    }

    private static final float[] STEPS = FocusSearch.steps(0f, 10f, 21);

    @Test
    public void rangeSpansTheTilePeaksWithMargin() {
        SurfacePlan p = SurfacePlan.of(STEPS, tiles(STEPS, 2.0, 3.5, 4.5, Double.NaN), 3.5f, 10f);
        assertEquals(3, p.tilesWithPeak);
        assertEquals(2.0 - SurfacePlan.MARGIN_D, p.lo, 0.15);
        assertEquals(4.5 + SurfacePlan.MARGIN_D, p.hi, 0.15);
        assertEquals(Math.round((p.hi - p.lo) / 0.125f) + 1, p.n);
    }

    @Test
    public void narrowSceneGetsTheMinimumSpanAndWideSceneTheMaximum() {
        SurfacePlan narrow = SurfacePlan.of(STEPS, tiles(STEPS, 6.0, 6.1), 6f, 10f);
        assertEquals(3.0, narrow.hi - narrow.lo, 1e-4);
        SurfacePlan wide = SurfacePlan.of(STEPS, tiles(STEPS, 1.0, 4.0, 5.0, 9.0), 4.5f, 10f);
        assertEquals(5.0, wide.hi - wide.lo, 1e-4);
        assertTrue(wide.lo <= 4.0 && wide.hi >= 5.0);  // centred on the median tile peak
    }

    @Test
    public void noTilePeakFallsBackToTheCentreAndStaysInTheLens() {
        SurfacePlan p = SurfacePlan.of(STEPS, null, 9.5f, 10f);
        assertEquals(0, p.tilesWithPeak);
        assertEquals(10f, p.hi, 1e-6);
        assertEquals(7f, p.lo, 1e-6);
    }

    @Test
    public void holesFillFromMeasuredNeighboursOnly() {
        int gw = 7, gh = 7;
        float[] d = new float[gw * gh], s = new float[gw * gh];
        boolean[] v = new boolean[gw * gh];
        for (int i = 0; i < d.length; i++) {
            d[i] = 5f;
            s[i] = 0.05f;
            v[i] = true;
        }
        v[3 * gw + 3] = false;  // a hole in the middle: filled with the neighbours' 5 D
        d[3 * gw + 3] = Float.NaN;
        d[2 * gw + 2] = 9f;     // an outlier neighbour with a large sigma does not pull the median
        s[2 * gw + 2] = 5f;
        for (int x = 0; x < gw; x++) v[6 * gw + x] = false;  // the bottom row: holes with enough neighbours
        boolean[] f = SurfaceMap.fillHoles(d, s, v, gw, gh, 2, 8);
        assertTrue(f[3 * gw + 3]);
        assertEquals(5f, d[3 * gw + 3], 0f);
        assertTrue(f[6 * gw + 3]);
        // an isolated cell far from any measurement stays empty
        boolean[] lone = new boolean[gw * gh];
        lone[0] = true;
        boolean[] g = SurfaceMap.fillHoles(d.clone(), s, lone, gw, gh, 2, 8);
        assertFalse(g[gw * gh - 1]);
    }

    @Test
    public void filledCellsAreNotInLimitsOrRoughness() {
        int gw = 10, gh = 10;
        float[] d = new float[gw * gh];
        boolean[] v = new boolean[gw * gh], f = new boolean[gw * gh];
        for (int i = 0; i < d.length; i++) {
            d[i] = 8f;
            v[i] = true;
        }
        v[55] = false;
        f[55] = true;
        d[55] = 7f;  // a filled cell far off the plane
        SurfaceMap m = SurfaceMap.from(d, v, gw, gh, true, f);
        assertEquals(99, m.validCells);
        assertEquals(1, m.filledCells);
        assertEquals(0.0, m.roughness(0, 0, gw, gh).rq, 1e-3);   // measured cells are flat
        assertTrue(Math.abs(m.hi) < 1 && Math.abs(m.lo) < 1);    // limits ignore the filled cell
        assertEquals(m.filledCells, m.rotated(90).filledCells);
    }

    @Test
    public void filledCellsAreDrawnDimmed() {
        int gw = 9, gh = 9;
        float[] d = new float[gw * gh];
        boolean[] v = new boolean[gw * gh], f = new boolean[gw * gh];
        for (int y = 0; y < gh; y++)
            for (int x = 0; x < gw; x++) {
                int i = y * gw + x;
                d[i] = 5f + 0.1f * x + 0.02f * (x * y % 5);  // a slope with some texture, so the limits differ
                v[i] = true;
            }
        int c = 4 * gw + 4;
        v[c] = false;
        f[c] = true;
        SurfaceMap m = SurfaceMap.from(d, v, gw, gh, false, f);
        int[] px = m.argb();
        double t = (m.h[c] - m.lo) / (m.hi - m.lo);
        assertEquals(SurfaceMap.dim(SurfaceMap.colour(t)), px[c]);
        assertEquals(SurfaceMap.colour((m.h[c + 1] - m.lo) / (m.hi - m.lo)), px[c + 1]);
        assertTrue(px[c] != SurfaceMap.colour(t));
    }

    @Test
    public void coverageLineGivesMeasuredAndFilledApart() {
        assertEquals("Sparse: 17.7 % measured, 3.7 % filled (filled cells dimmed: not measured, not in the limits "
                + "or Ra/Rq).", SurfaceMode.coverageLine(134564, 28415, 762048));
        assertEquals("Sparse: 5.1 % measured, 0.0 % filled.", SurfaceMode.coverageLine(38504, 0, 762048));
        assertEquals("Coverage: 40.0 % measured, 5.0 % filled (filled cells dimmed: not measured, not in the limits "
                + "or Ra/Rq).", SurfaceMode.coverageLine(40, 5, 100));
        assertEquals(null, SurfaceMode.coverageLine(40, 0, 100));
    }

    @Test
    public void savedMapKeepsItsFilledCells() throws java.io.IOException {
        float[] h = {0f, 0.5f, Float.NaN, 1f};
        boolean[] f = {false, true, false, false};
        SurfaceMap m = SurfaceMap.of(2, 2, h, true, 0f, 1f, 2, f);
        java.io.File tmp = java.io.File.createTempFile("srf", ".bin");
        try {
            SurfaceMode.save(m, 4, tmp);
            Object[] r = SurfaceMode.load(tmp);
            SurfaceMap back = (SurfaceMap) r[0];
            assertEquals(4, ((Integer) r[1]).intValue());
            assertEquals(1, back.filledCells);
            assertTrue(back.filled[1]);
            assertEquals(0.5f, back.h[1], 0f);
            assertTrue(Float.isNaN(back.h[2]));
        } finally {
            assertTrue(tmp.delete());
        }
    }
}
