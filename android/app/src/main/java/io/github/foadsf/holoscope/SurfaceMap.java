package io.github.foadsf.holoscope;

import java.util.Arrays;

/**
 * Surface mode's height map from a depth-from-focus grid (pure Java, no Android types).
 *
 * <p>Height is the distance toward the camera above the plane fitted to the valid cells (the form, a tilt of the
 * sample, removed). Units are honest: where the camera reports its focus distance CALIBRATED the depth is 1000 / D mm
 * and the height is in approximate µm ("≈ µm"): that flag is the camera's own claim, not a measurement (on the test
 * phone the thin-lens distance was 4.9 % off a measured 107.5 mm at 8.50 D). Otherwise the diopter scale is not
 * trusted at all and the height is "relative", in fractions of the 2nd-98th percentile span of the map.
 */
public final class SurfaceMap {
    public final int gw, gh;
    /** Height per cell (approximate µm, or relative), NaN where the cell has no depth. */
    public final float[] h;
    public final boolean calibrated;
    /** Colour limits: 2nd and 98th percentile of the valid heights. */
    public final float lo, hi;
    public final int validCells;

    private SurfaceMap(int gw, int gh, float[] h, boolean calibrated, float lo, float hi, int validCells) {
        this.gw = gw;
        this.gh = gh;
        this.h = h;
        this.calibrated = calibrated;
        this.lo = lo;
        this.hi = hi;
        this.validCells = validCells;
    }

    /** A map as saved (SurfaceMode.save/load). */
    public static SurfaceMap of(int gw, int gh, float[] h, boolean calibrated, float lo, float hi, int validCells) {
        return new SurfaceMap(gw, gh, h, calibrated, lo, hi, validCells);
    }

    /** The map turned clockwise by 0, 90, 180 or 270 degrees (sensor frame to upright). */
    public SurfaceMap rotated(int turnCw) {
        int t = ((turnCw % 360) + 360) % 360;
        if (t == 0) return this;
        boolean swap = t == 90 || t == 270;
        int ow = swap ? gh : gw, oh = swap ? gw : gh;
        float[] o = new float[h.length];
        for (int y = 0; y < gh; y++)
            for (int x = 0; x < gw; x++) {
                int nx, ny;
                if (t == 90) {
                    nx = gh - 1 - y;
                    ny = x;
                } else if (t == 180) {
                    nx = gw - 1 - x;
                    ny = gh - 1 - y;
                } else {
                    nx = y;
                    ny = gw - 1 - x;
                }
                o[ny * ow + nx] = h[y * gw + x];
            }
        return new SurfaceMap(ow, oh, o, calibrated, lo, hi, validCells);
    }

    public String unit() {
        return calibrated ? "≈ µm" : "relative";
    }

    /** depthD: diopters per cell (NaN or !valid[i] where none), gw x gh, row-major. */
    public static SurfaceMap from(float[] depthD, boolean[] valid, int gw, int gh, boolean calibrated) {
        int n = gw * gh;
        double[] z = new double[n];
        boolean[] ok = new boolean[n];
        int m = 0;
        for (int i = 0; i < n; i++) {
            ok[i] = valid[i] && !Float.isNaN(depthD[i]) && depthD[i] > 0;
            if (!ok[i]) continue;
            // calibrated: depth in mm; otherwise the diopter value itself, whose scale is not trusted
            z[i] = calibrated ? 1000.0 / depthD[i] : -depthD[i];
            m++;
        }
        float[] h = new float[n];
        Arrays.fill(h, Float.NaN);
        if (m < 3) return new SurfaceMap(gw, gh, h, calibrated, Float.NaN, Float.NaN, m);
        double[] p = fitPlane(z, ok, gw, 0, 0, gw, gh);
        for (int y = 0; y < gh; y++) {
            for (int x = 0; x < gw; x++) {
                int i = y * gw + x;
                if (!ok[i]) continue;
                double r = p[0] + p[1] * x + p[2] * y - z[i];  // toward the camera is positive
                h[i] = (float) (calibrated ? r * 1000.0 : r);
            }
        }
        float[] lim = percentiles(h, 2, 98);
        if (!calibrated) {
            float span = lim[1] - lim[0];
            if (span > 0) {
                for (int i = 0; i < n; i++) if (!Float.isNaN(h[i])) h[i] = (h[i] - lim[0]) / span;
                lim = new float[]{0f, 1f};
            }
        }
        return new SurfaceMap(gw, gh, h, calibrated, lim[0], lim[1], m);
    }

    /** Least-squares plane v = a + b x + c y over ok cells in [x0, x1) x [y0, y1); {a, b, c}, or {mean, 0, 0}. */
    static double[] fitPlane(double[] v, boolean[] ok, int gw, int x0, int y0, int x1, int y1) {
        double sx = 0, sy = 0, sv = 0, k = 0;
        for (int y = y0; y < y1; y++)
            for (int x = x0; x < x1; x++) {
                int i = y * gw + x;
                if (!ok[i]) continue;
                sx += x;
                sy += y;
                sv += v[i];
                k++;
            }
        if (k == 0) return new double[]{0, 0, 0};
        double mx = sx / k, my = sy / k, mv = sv / k;
        double xx = 0, xy = 0, yy = 0, xv = 0, yv = 0;
        for (int y = y0; y < y1; y++)
            for (int x = x0; x < x1; x++) {
                int i = y * gw + x;
                if (!ok[i]) continue;
                double dx = x - mx, dy = y - my, dv = v[i] - mv;
                xx += dx * dx;
                xy += dx * dy;
                yy += dy * dy;
                xv += dx * dv;
                yv += dy * dv;
            }
        double det = xx * yy - xy * xy;
        if (k < 3 || Math.abs(det) < 1e-12) return new double[]{mv, 0, 0};
        double b = (xv * yy - yv * xy) / det, c = (yv * xx - xv * xy) / det;
        return new double[]{mv - b * mx - c * my, b, c};
    }

    static float[] percentiles(float[] v, double pLo, double pHi) {
        int m = 0;
        for (float f : v) if (!Float.isNaN(f)) m++;
        if (m == 0) return new float[]{Float.NaN, Float.NaN};
        float[] s = new float[m];
        int j = 0;
        for (float f : v) if (!Float.isNaN(f)) s[j++] = f;
        Arrays.sort(s);
        return new float[]{s[(int) Math.round(pLo / 100.0 * (m - 1))], s[(int) Math.round(pHi / 100.0 * (m - 1))]};
    }

    /** Roughness of a region (cells [x0, x1) x [y0, y1)) after removing the plane fitted inside it. */
    public static final class Roughness {
        public final double ra, rq;
        public final int cells, total;

        Roughness(double ra, double rq, int cells, int total) {
            this.ra = ra;
            this.rq = rq;
            this.cells = cells;
            this.total = total;
        }
    }

    public Roughness roughness(int x0, int y0, int x1, int y1) {
        x0 = Math.max(0, Math.min(gw, x0));
        x1 = Math.max(0, Math.min(gw, x1));
        y0 = Math.max(0, Math.min(gh, y0));
        y1 = Math.max(0, Math.min(gh, y1));
        int total = Math.max(0, x1 - x0) * Math.max(0, y1 - y0);
        double[] v = new double[h.length];
        boolean[] ok = new boolean[h.length];
        for (int i = 0; i < h.length; i++) {
            ok[i] = !Float.isNaN(h[i]);
            v[i] = ok[i] ? h[i] : 0;
        }
        double[] p = fitPlane(v, ok, gw, x0, y0, x1, y1);
        double sa = 0, sq = 0;
        int k = 0;
        for (int y = y0; y < y1; y++)
            for (int x = x0; x < x1; x++) {
                int i = y * gw + x;
                if (!ok[i]) continue;
                double r = v[i] - (p[0] + p[1] * x + p[2] * y);
                sa += Math.abs(r);
                sq += r * r;
                k++;
            }
        return k < 3 ? new Roughness(Double.NaN, Double.NaN, k, total) : new Roughness(sa / k, Math.sqrt(sq / k), k, total);
    }

    // Colour map: viridis at 9 anchors, linearly interpolated; cells without a depth are dark grey.
    private static final int[] ANCHORS = {0x440154, 0x472D7B, 0x3B528B, 0x2C728E, 0x21918C, 0x28AE80, 0x5EC962,
            0xADDC30, 0xFDE725};
    public static final int NO_DEPTH = 0xFF303030;

    /** ARGB of a fraction t in [0, 1] (clamped). */
    public static int colour(double t) {
        if (Double.isNaN(t)) return NO_DEPTH;
        t = Math.max(0, Math.min(1, t)) * (ANCHORS.length - 1);
        int k = Math.min(ANCHORS.length - 2, (int) Math.floor(t));
        double f = t - k;
        int a = ANCHORS[k], b = ANCHORS[k + 1], out = 0xFF000000;
        for (int sh = 16; sh >= 0; sh -= 8) {
            int ca = (a >> sh) & 0xFF, cb = (b >> sh) & 0xFF;
            out |= ((int) Math.round(ca + (cb - ca) * f) & 0xFF) << sh;
        }
        return out;
    }

    /** One ARGB pixel per cell, coloured between lo and hi. */
    public int[] argb() {
        int[] px = new int[h.length];
        float span = hi - lo;
        for (int i = 0; i < h.length; i++)
            px[i] = Float.isNaN(h[i]) || !(span > 0) ? NO_DEPTH : colour((h[i] - lo) / span);
        return px;
    }
}
