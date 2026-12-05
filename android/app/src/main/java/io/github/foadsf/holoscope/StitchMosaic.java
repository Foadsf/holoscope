package io.github.foadsf.holoscope;

import java.util.ArrayList;
import java.util.List;

/**
 * Stitch mode's mosaic, pure Java: registers tiles pairwise by phase correlation (coarse on block means, then fine at
 * full tile resolution), places them by a weighted least-squares adjustment of all pairs, matches their brightness, and
 * feather-blends them into one NV21 image. Tiles are translated only: the specimen slides under the phone, or the phone
 * moves over it, without turning.
 */
final class StitchMosaic {
    private StitchMosaic() {
    }

    /** A pair needs at least this share of a tile overlapping, as predicted. */
    static final double MIN_OVERLAP = 0.08;
    /** A pair counts only with a correlation peak at least this high. */
    static final double MIN_PEAK = 0.04;
    /** Patch size of the correlation. */
    static final int N = 256;
    /** The guided positions keep every tile in the adjustment with this small weight, so it is never singular. */
    static final double PRIOR_WEIGHT = 1e-3;
    /** A pair whose residual after the adjustment exceeds this (or 3 × the median) is dropped as a false match. */
    static final double OUTLIER_PX = 3;
    /** Feather width of the blend, tile pixels. */
    static final int FEATHER = 96;

    /** One tile: NV21 pixels and its guided position (tile pixels, from the live tracking). */
    static final class Tile {
        final byte[] nv21;
        final int w, h;
        final double px, py;

        Tile(byte[] nv21, int w, int h, double px, double py) {
            this.nv21 = nv21;
            this.w = w;
            this.h = h;
            this.px = px;
            this.py = py;
        }
    }

    /** A measured offset of tile j's origin in tile i's frame. */
    static final class Pair {
        final int i, j;
        double dx, dy, peak, meanI, meanJ;
        /** used: a match, in the adjustment; rejected: a match dropped as an outlier. */
        boolean used, rejected;

        Pair(int i, int j) {
            this.i = i;
            this.j = j;
        }
    }

    /** The adjustment: tile positions, gains, the pairs and their RMS residual. */
    static final class Layout {
        final double[] x, y, gain;
        final List<Pair> pairs;
        final double rmsPx;
        final int usedPairs;

        Layout(double[] x, double[] y, double[] gain, List<Pair> pairs, double rmsPx, int usedPairs) {
            this.x = x;
            this.y = y;
            this.gain = gain;
            this.pairs = pairs;
            this.rmsPx = rmsPx;
            this.usedPairs = usedPairs;
        }
    }

    /** The blended mosaic: NV21, its size, and where each tile's origin landed in it. */
    static final class Image {
        final byte[] nv21;
        final int w, h;
        final int[] ox, oy;

        Image(byte[] nv21, int w, int h, int[] ox, int[] oy) {
            this.nv21 = nv21;
            this.w = w;
            this.h = h;
            this.ox = ox;
            this.oy = oy;
        }
    }

    private static int pow2AtMost(int v) {
        int p = 1;
        while (p * 2 <= v) p *= 2;
        return p;
    }

    /**
     * Measures tile b's origin in tile a's frame around the guided offset (b.px − a.px, b.py − a.py); null when they
     * are predicted not to overlap enough. pair.used says whether the correlation found a match.
     */
    static Pair register(Tile a, Tile b, int i, int j) {
        double dx = b.px - a.px, dy = b.py - a.py;
        Pair p = null;
        int s = 0, f = 1;
        double cx = 0, cy = 0;
        boolean matched = false;
        // coarse: the square of the overlap in block means, re-centred on the latest offset until it settles, since a
        // guided offset that is off shrinks and shifts the true overlap
        for (int it = 0; it < 4; it++) {
            double x0 = Math.max(0, dx), x1 = Math.min(a.w, dx + b.w);
            double y0 = Math.max(0, dy), y1 = Math.min(a.h, dy + b.h);
            double ow = x1 - x0, oh = y1 - y0;
            if (ow <= 0 || oh <= 0 || ow * oh < MIN_OVERLAP * a.w * a.h) {
                if (it == 0) return null;
                break;
            }
            if (p == null) p = new Pair(i, j);
            s = (int) Math.min(ow, oh);
            int n = Math.min(N, pow2AtMost(Math.max(16, s)));
            f = Math.max(1, s / n);
            cx = (x0 + x1) / 2;
            cy = (y0 + y1) / 2;
            double[] m = new double[1];
            double half = n * f / 2.0;
            // whole-pixel windows; the offset follows from where they actually start
            long ax = Math.round(cx - half), ay = Math.round(cy - half);
            long bx = Math.round(cx - half - dx), by = Math.round(cy - half - dy);
            double[] pa = StitchMath.patch(a.nv21, a.w, a.h, a.w, ax, ay, f, n, m);
            double ma = m[0];
            double[] pb = StitchMath.patch(b.nv21, b.w, b.h, b.w, bx, by, f, n, m);
            double[] r = StitchMath.phaseCorrelate(pa, pb, n);
            if (!(r[2] >= MIN_PEAK) || Math.abs(r[0]) > n / 2.0 - 2 || Math.abs(r[1]) > n / 2.0 - 2) break;
            double nx = ax - bx - r[0] * f, ny = ay - by - r[1] * f;
            double step = Math.hypot(nx - dx, ny - dy);
            dx = nx;
            dy = ny;
            p.peak = r[2];
            p.meanI = ma;
            p.meanJ = m[0];
            matched = true;
            if (step < 0.5) break;
        }
        if (!matched) {
            p.dx = dx;
            p.dy = dy;
            return p;
        }
        if (f > 1) {
            // fine: the centre of the overlap at full tile resolution, from the coarse offset
            int nf = Math.min(N, pow2AtMost(Math.max(16, s)));
            double hf = nf / 2.0;
            long ax = Math.round(cx - hf), ay = Math.round(cy - hf);
            long bx = Math.round(cx - hf - dx), by = Math.round(cy - hf - dy);
            double[] fa = StitchMath.patch(a.nv21, a.w, a.h, a.w, ax, ay, 1, nf, null);
            double[] fb = StitchMath.patch(b.nv21, b.w, b.h, b.w, bx, by, 1, nf, null);
            double[] q = StitchMath.phaseCorrelate(fa, fb, nf);
            if (q[2] >= MIN_PEAK && Math.abs(q[0]) < nf / 4.0 && Math.abs(q[1]) < nf / 4.0) {
                dx = ax - bx - q[0];
                dy = ay - by - q[1];
                p.peak = Math.max(p.peak, q[2]);
            }
        }
        p.dx = dx;
        p.dy = dy;
        p.used = true;
        return p;
    }

    /** Registers every overlapping pair and adjusts all positions together, tile 0 held at its guided position. */
    static Layout layout(List<Tile> tiles) {
        int n = tiles.size();
        List<Pair> pairs = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            for (int j = i + 1; j < n; j++) {
                Pair p = register(tiles.get(i), tiles.get(j), i, j);
                if (p != null) pairs.add(p);
            }
        }
        double[] x = new double[n], y = new double[n];
        for (int k = 0; k < n; k++) {
            x[k] = tiles.get(k).px;
            y[k] = tiles.get(k).py;
        }
        for (int round = 0; round < 4 && n > 1; round++) {
            adjust(tiles, pairs, x, y);
            // a pair whose residual stands out (OUTLIER_PX, or 3 × the median) is a false match: drop it, adjust again
            List<Double> res = new ArrayList<>();
            for (Pair p : pairs) if (p.used) res.add(Math.hypot(x[p.j] - x[p.i] - p.dx, y[p.j] - y[p.i] - p.dy));
            if (res.isEmpty()) break;
            java.util.Collections.sort(res);
            double limit = Math.max(OUTLIER_PX, 3 * res.get(res.size() / 2));
            boolean dropped = false;
            for (Pair p : pairs) {
                if (p.used && Math.hypot(x[p.j] - x[p.i] - p.dx, y[p.j] - y[p.i] - p.dy) > limit) {
                    p.used = false;
                    p.rejected = true;
                    dropped = true;
                }
            }
            if (!dropped) break;
        }
        double r2 = 0;
        int used = 0;
        for (Pair p : pairs) {
            if (!p.used) continue;
            double ex = x[p.j] - x[p.i] - p.dx, ey = y[p.j] - y[p.i] - p.dy;
            r2 += ex * ex + ey * ey;
            used++;
        }
        return new Layout(x, y, gains(n, pairs), pairs, used > 0 ? Math.sqrt(r2 / used) : Double.NaN, used);
    }

    /**
     * Weighted least squares over the used pairs, tile 0 held at its guided position and every tile kept near its
     * guided position at PRIOR_WEIGHT; writes the positions of tiles 1..n-1 into x, y.
     */
    private static void adjust(List<Tile> tiles, List<Pair> pairs, double[] x, double[] y) {
        int n = tiles.size(), u = n - 1;
        double[][] ax = new double[u][u], ay = new double[u][u];
        double[] bx = new double[u], by = new double[u];
        for (int k = 1; k < n; k++) {
            ax[k - 1][k - 1] += PRIOR_WEIGHT;
            ay[k - 1][k - 1] += PRIOR_WEIGHT;
            bx[k - 1] += PRIOR_WEIGHT * tiles.get(k).px;
            by[k - 1] += PRIOR_WEIGHT * tiles.get(k).py;
        }
        for (Pair p : pairs) {
            if (!p.used) continue;
            double w = Math.min(1, p.peak);
            addTerm(ax, bx, p.i, p.j, p.dx, w, x[0]);
            addTerm(ay, by, p.i, p.j, p.dy, w, y[0]);
        }
        double[] sx = StitchMath.solve(ax, bx), sy = StitchMath.solve(ay, by);
        if (sx == null || sy == null) return;
        for (int k = 1; k < n; k++) {
            x[k] = sx[k - 1];
            y[k] = sy[k - 1];
        }
    }

    /** One pair term (x_j − x_i − d)² · w into the normal equations; tile 0 is fixed at x0. */
    private static void addTerm(double[][] a, double[] b, int i, int j, double d, double w, double x0) {
        // residual x_j − x_i − d, with x_0 known
        if (i == 0) {
            a[j - 1][j - 1] += w;
            b[j - 1] += w * (d + x0);
        } else {
            a[i - 1][i - 1] += w;
            a[j - 1][j - 1] += w;
            a[i - 1][j - 1] -= w;
            a[j - 1][i - 1] -= w;
            b[i - 1] -= w * d;
            b[j - 1] += w * d;
        }
    }

    /**
     * Brightness gains so that overlaps match: log g_i + log m_i = log g_j + log m_j over the used pairs, the mean log
     * gain held at 0; each gain kept within 0.7–1.4.
     */
    static double[] gains(int n, List<Pair> pairs) {
        double[][] a = new double[n][n];
        double[] b = new double[n];
        for (int k = 0; k < n; k++) a[k][k] += PRIOR_WEIGHT;
        for (Pair p : pairs) {
            if (!p.used || !(p.meanI > 1) || !(p.meanJ > 1)) continue;
            double d = Math.log(p.meanJ / p.meanI);  // g_i − g_j in log
            a[p.i][p.i] += 1;
            a[p.j][p.j] += 1;
            a[p.i][p.j] -= 1;
            a[p.j][p.i] -= 1;
            b[p.i] += d;
            b[p.j] -= d;
        }
        double[] g = StitchMath.solve(a, b);
        double[] out = new double[n];
        double mean = 0;
        for (int k = 0; k < n; k++) mean += g == null ? 0 : g[k];
        mean /= n;
        for (int k = 0; k < n; k++) out[k] = Math.max(0.7, Math.min(1.4, Math.exp((g == null ? 0 : g[k]) - mean)));
        return out;
    }

    /**
     * Blends the tiles at their adjusted positions (rounded to even pixels, so chroma stays aligned): each pixel is
     * the average of the tiles covering it, weighted by the distance to each tile's edge up to FEATHER. Uncovered
     * pixels are black.
     */
    static Image blend(List<Tile> tiles, Layout l) {
        int n = tiles.size();
        double minX = Double.POSITIVE_INFINITY, minY = Double.POSITIVE_INFINITY;
        for (int k = 0; k < n; k++) {
            minX = Math.min(minX, l.x[k]);
            minY = Math.min(minY, l.y[k]);
        }
        int[] ox = new int[n], oy = new int[n];
        int w = 0, h = 0;
        for (int k = 0; k < n; k++) {
            ox[k] = (int) Math.round((l.x[k] - minX) / 2) * 2;
            oy[k] = (int) Math.round((l.y[k] - minY) / 2) * 2;
            w = Math.max(w, ox[k] + tiles.get(k).w);
            h = Math.max(h, oy[k] + tiles.get(k).h);
        }
        w &= ~1;
        h &= ~1;
        byte[] out = new byte[w * h * 3 / 2];
        float[] acc = new float[w], wsum = new float[w];
        // luma
        for (int row = 0; row < h; row++) {
            java.util.Arrays.fill(acc, 0);
            java.util.Arrays.fill(wsum, 0);
            for (int k = 0; k < n; k++) {
                Tile t = tiles.get(k);
                int ty = row - oy[k];
                if (ty < 0 || ty >= t.h) continue;
                float g = (float) l.gain[k];
                int ey = Math.min(ty + 1, t.h - ty);
                int base = ty * t.w;
                int c0 = Math.max(0, ox[k]), c1 = Math.min(w, ox[k] + t.w);
                for (int col = c0; col < c1; col++) {
                    int tx = col - ox[k];
                    float wt = Math.min(FEATHER, Math.min(ey, Math.min(tx + 1, t.w - tx)));
                    acc[col] += wt * g * (t.nv21[base + tx] & 0xff);
                    wsum[col] += wt;
                }
            }
            int o = row * w;
            for (int col = 0; col < w; col++) {
                out[o + col] = wsum[col] > 0 ? (byte) Math.min(255, Math.round(acc[col] / wsum[col])) : 0;
            }
        }
        // chroma: interleaved VU at half resolution
        int cw = w / 2, chh = h / 2;
        float[] av = new float[cw], au = new float[cw], cws = new float[cw];
        for (int row = 0; row < chh; row++) {
            java.util.Arrays.fill(av, 0);
            java.util.Arrays.fill(au, 0);
            java.util.Arrays.fill(cws, 0);
            for (int k = 0; k < n; k++) {
                Tile t = tiles.get(k);
                int tcw = t.w / 2, tch = t.h / 2;
                int ty = row - oy[k] / 2;
                if (ty < 0 || ty >= tch) continue;
                int ey = Math.min(ty + 1, tch - ty);
                int base = t.w * t.h + ty * t.w;
                int c0 = Math.max(0, ox[k] / 2), c1 = Math.min(cw, ox[k] / 2 + tcw);
                for (int col = c0; col < c1; col++) {
                    int tx = col - ox[k] / 2;
                    float wt = Math.min(FEATHER / 2f, Math.min(ey, Math.min(tx + 1, tcw - tx)));
                    av[col] += wt * (t.nv21[base + 2 * tx] & 0xff);
                    au[col] += wt * (t.nv21[base + 2 * tx + 1] & 0xff);
                    cws[col] += wt;
                }
            }
            int o = w * h + row * w;
            for (int col = 0; col < cw; col++) {
                out[o + 2 * col] = cws[col] > 0 ? (byte) Math.round(av[col] / cws[col]) : (byte) 128;
                out[o + 2 * col + 1] = cws[col] > 0 ? (byte) Math.round(au[col] / cws[col]) : (byte) 128;
            }
        }
        return new Image(out, w, h, ox, oy);
    }

    /** NV21 at half size in each direction (2 × 2 means), even dimensions. */
    static byte[] halveNv21(byte[] src, int w, int h, int[] outSize) {
        int w2 = (w / 2) & ~1, h2 = (h / 2) & ~1;
        byte[] d = new byte[w2 * h2 * 3 / 2];
        for (int y = 0; y < h2; y++) {
            int a = 2 * y * w, b = a + w, o = y * w2;
            for (int x = 0; x < w2; x++) {
                int s = (src[a + 2 * x] & 0xff) + (src[a + 2 * x + 1] & 0xff) + (src[b + 2 * x] & 0xff)
                        + (src[b + 2 * x + 1] & 0xff);
                d[o + x] = (byte) ((s + 2) >> 2);
            }
        }
        int cw2 = w2 / 2, ch2 = h2 / 2, srcC = w * h, dstC = w2 * h2;
        for (int y = 0; y < ch2; y++) {
            int a = srcC + 2 * y * w, b = a + w, o = dstC + y * w2;
            for (int x = 0; x < cw2; x++) {
                for (int c = 0; c < 2; c++) {
                    int s = (src[a + 4 * x + c] & 0xff) + (src[a + 4 * x + 2 + c] & 0xff) + (src[b + 4 * x + c] & 0xff)
                            + (src[b + 4 * x + 2 + c] & 0xff);
                    d[o + 2 * x + c] = (byte) ((s + 2) >> 2);
                }
            }
        }
        outSize[0] = w2;
        outSize[1] = h2;
        return d;
    }

    /** ARGB pixels to full-range (JFIF) NV21, even dimensions (for cameras that only give JPEG). */
    static byte[] argbToNv21(int[] argb, int w, int h) {
        w &= ~1;
        h &= ~1;
        byte[] d = new byte[w * h * 3 / 2];
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                int c = argb[y * w + x];
                int r = (c >> 16) & 0xff, g = (c >> 8) & 0xff, b = c & 0xff;
                d[y * w + x] = (byte) Math.max(0, Math.min(255, Math.round(0.299f * r + 0.587f * g + 0.114f * b)));
                if ((x & 1) == 0 && (y & 1) == 0) {
                    int o = w * h + (y / 2) * w + x;
                    float v = 128 + 0.5f * r - 0.418688f * g - 0.081312f * b;
                    float u = 128 - 0.168736f * r - 0.331264f * g + 0.5f * b;
                    d[o] = (byte) Math.max(0, Math.min(255, Math.round(v)));
                    d[o + 1] = (byte) Math.max(0, Math.min(255, Math.round(u)));
                }
            }
        }
        return d;
    }
}
