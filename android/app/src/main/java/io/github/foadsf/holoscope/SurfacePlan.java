package io.github.foadsf.holoscope;

import java.util.Arrays;

/**
 * Surface mode's stack range from the focus search (pure logic, unit-tested). The search scores a TILES x TILES grid
 * over the whole frame at each step; each tile's peak (FocusSearch.peak) says where that part of the scene is sharp,
 * so the stack spans the scene's focus span (from the nearest to the farthest tile peak, plus a margin) instead of a
 * fixed ±1.5 D around the centre, which leaves cells beyond it peaking at the stack's ends (EDGE_PEAK).
 */
final class SurfacePlan {
    static final float STEP_D = 0.125f;
    /** Beyond the outermost tile peaks: Surface's centroid reaches +-1 D (SurfaceMode.FIT_HALF slices of STEP_D). */
    static final float MARGIN_D = 1.0f;
    static final float MIN_SPAN_D = 3.0f;
    static final float MAX_SPAN_D = 5.0f;

    final float lo, hi;
    final int n;
    /** Tiles whose search curve had a peak, and their peaks (diopters, NaN where none). */
    final int tilesWithPeak;
    final double[] tilePeaks;

    private SurfacePlan(float lo, float hi, int n, int tilesWithPeak, double[] tilePeaks) {
        this.lo = lo;
        this.hi = hi;
        this.n = n;
        this.tilesWithPeak = tilesWithPeak;
        this.tilePeaks = tilePeaks;
    }

    /**
     * steps: the search's focus steps; tiles: [step][tile] contrast (null: no tiles); centre: the search's own peak
     * (or the focus in use) for a scene without tile peaks; max: the lens's nearest focus (diopters).
     */
    static SurfacePlan of(float[] steps, double[][] tiles, float centre, float max) {
        int nt = tiles == null || tiles.length == 0 ? 0 : tiles[0].length;
        double[] peaks = new double[nt];
        int k = 0;
        double mn = Double.POSITIVE_INFINITY, mx = Double.NEGATIVE_INFINITY;
        for (int t = 0; t < nt; t++) {
            double[] s = new double[steps.length];
            for (int i = 0; i < steps.length; i++) s[i] = tiles[i][t];
            peaks[t] = hasNaN(s) ? Double.NaN : FocusSearch.peak(steps, s);
            if (Double.isNaN(peaks[t])) continue;
            k++;
            mn = Math.min(mn, peaks[t]);
            mx = Math.max(mx, peaks[t]);
        }
        float lo, hi;
        if (k == 0) {
            lo = centre - MIN_SPAN_D / 2;
            hi = centre + MIN_SPAN_D / 2;
        } else {
            lo = (float) mn - MARGIN_D;
            hi = (float) mx + MARGIN_D;
            if (hi - lo < MIN_SPAN_D) {
                float mid = (lo + hi) / 2;
                lo = mid - MIN_SPAN_D / 2;
                hi = mid + MIN_SPAN_D / 2;
            } else if (hi - lo > MAX_SPAN_D) {  // centre the widest allowed span on the median tile peak
                double[] v = new double[k];
                int j = 0;
                for (double p : peaks) if (!Double.isNaN(p)) v[j++] = p;
                Arrays.sort(v);
                float med = (float) (k % 2 == 1 ? v[k / 2] : 0.5 * (v[k / 2 - 1] + v[k / 2]));
                lo = med - MAX_SPAN_D / 2;
                hi = med + MAX_SPAN_D / 2;
            }
        }
        // inside the lens's range, keeping the width where it allows
        if (lo < 0) {
            hi = Math.min(max, hi - lo);
            lo = 0;
        }
        if (hi > max) {
            lo = Math.max(0, lo - (hi - max));
            hi = max;
        }
        int n = Math.max(2, Math.round((hi - lo) / STEP_D) + 1);
        return new SurfacePlan(lo, hi, n, k, peaks);
    }

    private static boolean hasNaN(double[] s) {
        for (double v : s) if (Double.isNaN(v)) return true;
        return false;
    }
}
