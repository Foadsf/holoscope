package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import org.junit.Test;

public class StitchTest {
    /** A deterministic texture: value noise at 8 and 23 px scales plus fine noise, 8-bit. */
    static byte[] texture(int w, int h, long seed) {
        long s = seed;
        int g1 = 8, g2 = 23;
        int n1x = w / g1 + 2, n1y = h / g1 + 2, n2x = w / g2 + 2, n2y = h / g2 + 2;
        double[] v1 = new double[n1x * n1y], v2 = new double[n2x * n2y];
        for (int i = 0; i < v1.length; i++) {
            s = s * 6364136223846793005L + 1442695040888963407L;
            v1[i] = ((s >>> 33) & 0xffff) / 65535.0;
        }
        for (int i = 0; i < v2.length; i++) {
            s = s * 6364136223846793005L + 1442695040888963407L;
            v2[i] = ((s >>> 33) & 0xffff) / 65535.0;
        }
        byte[] out = new byte[w * h];
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                double a = bilerp(v1, n1x, x / (double) g1, y / (double) g1);
                double b = bilerp(v2, n2x, x / (double) g2, y / (double) g2);
                s = s * 6364136223846793005L + 1442695040888963407L;
                double e = ((s >>> 33) & 0xff) / 255.0 - 0.5;
                out[y * w + x] = (byte) Math.max(0, Math.min(255, Math.round(40 + 90 * a + 90 * b + 10 * e)));
            }
        }
        return out;
    }

    private static double bilerp(double[] v, int nx, double x, double y) {
        int ix = (int) x, iy = (int) y;
        double fx = x - ix, fy = y - iy;
        double a = v[iy * nx + ix], b = v[iy * nx + ix + 1], c = v[(iy + 1) * nx + ix], d = v[(iy + 1) * nx + ix + 1];
        return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
    }

    /** A w × h NV21 crop at (x0, y0) of a luma texture, neutral chroma, luma scaled by gain. */
    static byte[] crop(byte[] tex, int tw, int x0, int y0, int w, int h, double gain) {
        byte[] d = new byte[w * h * 3 / 2];
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                int v = (int) Math.round((tex[(y0 + y) * tw + x0 + x] & 0xff) * gain);
                d[y * w + x] = (byte) Math.min(255, v);
            }
        }
        for (int i = w * h; i < d.length; i++) d[i] = (byte) 128;
        return d;
    }

    @Test
    public void phaseCorrelationFindsTheShift() {
        int tw = 400;
        byte[] tex = texture(tw, 400, 1);
        int n = 128;
        double[] a = StitchMath.patch(tex, tw, 400, tw, 100, 100, 1, n, null);
        // content moved by (+7, −12): b(x, y) = a(x − 7, y + 12), so b's window starts 7 left and 12 below
        double[] b = StitchMath.patch(tex, tw, 400, tw, 100 - 7, 100 + 12, 1, n, null);
        double[] r = StitchMath.phaseCorrelate(a, b, n);
        assertEquals(7, r[0], 0.3);
        assertEquals(-12, r[1], 0.3);
        assertTrue(r[2] > 0.2);
        // unrelated content: no peak to speak of
        byte[] other = texture(tw, 400, 99);
        double[] c = StitchMath.patch(other, tw, 400, tw, 100, 100, 1, n, null);
        assertTrue(StitchMath.phaseCorrelate(a, c, n)[2] < StitchTracker.MIN_PEAK);
    }

    @Test
    public void trackerFollowsTheView() {
        int tw = 1400, th = 1100;
        byte[] tex = texture(tw, th, 2);
        StitchTracker t = new StitchTracker();
        int fw = 640, fh = 480;
        int vx = 300, vy = 250;
        assertTrue(t.update(crop(tex, tw, vx, vy, fw, fh, 1), fw, fh, fw));
        // the view moves right and down in steps of up to 40 px, then holds still
        int[][] moves = {{20, 0}, {40, 0}, {40, 10}, {40, 30}, {35, 30}, {0, 40}, {-20, 40}, {-40, 10}};
        for (int[] m : moves) {
            vx += m[0];
            vy += m[1];
            assertTrue(t.update(crop(tex, tw, vx, vy, fw, fh, 1), fw, fh, fw));
        }
        for (int k = 0; k < StitchPlan.STEADY_FRAMES; k++) t.update(crop(tex, tw, vx, vy, fw, fh, 1), fw, fh, fw);
        assertEquals(vx - 300, t.x, 1.5);
        assertEquals(vy - 250, t.y, 1.5);
        assertTrue(t.steady >= StitchPlan.STEADY_FRAMES);
        assertEquals(0, t.lost);
    }

    @Test
    public void planSpiralsOutFromTheStart() {
        StitchPlan p = new StitchPlan(3, 3, 0.3);
        assertEquals(9, p.count());
        assertEquals(0, p.cells[0][0]);
        assertEquals(0, p.cells[0][1]);
        Set<String> seen = new HashSet<>();
        for (int k = 0; k < p.count(); k++) {
            assertTrue(Math.abs(p.cells[k][0]) <= 1 && Math.abs(p.cells[k][1]) <= 1);
            assertTrue(seen.add(p.cells[k][0] + "," + p.cells[k][1]));
            if (k > 0) {
                int step = Math.abs(p.cells[k][0] - p.cells[k - 1][0]) + Math.abs(p.cells[k][1] - p.cells[k - 1][1]);
                assertTrue("one cell per move", step <= 2);
            }
        }
        assertEquals(4, new StitchPlan(2, 2, 0.3).count());
        // targets are 70 % of a frame apart; a tile is taken only on target and still
        double[] t1 = p.target(1, 640, 480);
        assertEquals(448, t1[0], 1e-9);
        assertTrue(p.shouldTake(1, 448 + 40, 3, StitchPlan.STEADY_FRAMES, 640, 480));
        assertTrue(!p.shouldTake(1, 448 + 60, 3, StitchPlan.STEADY_FRAMES, 640, 480));
        assertTrue(!p.shouldTake(1, 448, 0, StitchPlan.STEADY_FRAMES - 1, 640, 480));
        assertTrue(!p.shouldTake(9, 0, 0, 10, 640, 480));
    }

    /** Nine tiles of a texture on a 3 × 3 grid with 30 % overlap, their guided positions off by up to 30 px. */
    private static List<StitchMosaic.Tile> grid(byte[] tex, int tw, int w, int h, int[][] truth, double[] gains) {
        int[][] err = {{0, 0}, {25, -18}, {-30, 12}, {14, 27}, {-22, -25}, {30, 5}, {-8, 30}, {19, -29}, {-27, 21}};
        List<StitchMosaic.Tile> tiles = new ArrayList<>();
        for (int k = 0; k < truth.length; k++) {
            tiles.add(new StitchMosaic.Tile(crop(tex, tw, truth[k][0], truth[k][1], w, h, gains[k]), w, h,
                    truth[k][0] - truth[0][0] + err[k][0], truth[k][1] - truth[0][1] + err[k][1]));
        }
        return tiles;
    }

    private static int[][] truthGrid(int w, int h, int x0, int y0) {
        StitchPlan p = new StitchPlan(3, 3, 0.3);
        int[][] t = new int[p.count()][];
        for (int k = 0; k < p.count(); k++) {
            double[] c = p.target(k, w, h);
            t[k] = new int[]{x0 + (int) Math.round(c[0]) + (k % 3) * 3, y0 + (int) Math.round(c[1]) - (k % 2) * 5};
        }
        return t;
    }

    @Test
    public void mosaicRegistersAndBlendsAGrid() {
        int w = 480, h = 360, tw = 1300, th = 1000;
        byte[] tex = texture(tw, th, 3);
        int[][] truth = truthGrid(w, h, 400, 320);
        double[] ones = new double[truth.length];
        java.util.Arrays.fill(ones, 1);
        List<StitchMosaic.Tile> tiles = grid(tex, tw, w, h, truth, ones);
        StitchMosaic.Layout l = StitchMosaic.layout(tiles);
        for (int k = 1; k < truth.length; k++) {
            assertEquals("x of tile " + k, truth[k][0] - truth[0][0], l.x[k], 0.5);
            assertEquals("y of tile " + k, truth[k][1] - truth[0][1], l.y[k], 0.5);
        }
        // the guided offsets were off by up to 60 px between tiles; false matches are dropped, not averaged in
        assertTrue(l.usedPairs >= 12);
        assertTrue("rms " + l.rmsPx, l.rmsPx < 0.5);
        StitchMosaic.Image m = StitchMosaic.blend(tiles, l);
        // each tile's centre, which no other tile covers, lands in the mosaic unchanged; the mosaic spans the grid
        for (int k = 0; k < truth.length; k++) {
            for (int ty = (int) (0.35 * h); ty < 0.65 * h; ty += 7) {
                for (int tx = (int) (0.35 * w); tx < 0.65 * w; tx += 7) {
                    int v = m.nv21[(m.oy[k] + ty) * m.w + m.ox[k] + tx] & 0xff;
                    assertEquals(tex[(truth[k][1] + ty) * tw + truth[k][0] + tx] & 0xff, v, 2);
                }
            }
        }
        assertEquals(w + 2 * 336 + 6, m.w, 8);
        assertEquals(h + 2 * 252 + 5, m.h, 8);
    }

    @Test
    public void gainsEvenOutABrighterTile() {
        int w = 480, h = 360, tw = 1300, th = 1000;
        byte[] tex = texture(tw, th, 4);
        int[][] truth = truthGrid(w, h, 400, 320);
        double[] g = new double[truth.length];
        java.util.Arrays.fill(g, 0.9);
        g[4] = 1.1;
        StitchMosaic.Layout l = StitchMosaic.layout(grid(tex, tw, w, h, truth, g));
        assertEquals(0.9 / 1.1, l.gain[4] / l.gain[0], 0.03);
        assertEquals(1, l.gain[1] / l.gain[0], 0.03);
    }

    @Test
    public void halvingKeepsTheImage() {
        int w = 64, h = 48;
        byte[] src = new byte[w * h * 3 / 2];
        for (int i = 0; i < w * h; i++) src[i] = (byte) 100;
        for (int i = w * h; i < src.length; i += 2) {
            src[i] = (byte) 140;
            src[i + 1] = (byte) 110;
        }
        int[] sz = new int[2];
        byte[] d = StitchMosaic.halveNv21(src, w, h, sz);
        assertEquals(32, sz[0]);
        assertEquals(24, sz[1]);
        assertEquals(32 * 24 * 3 / 2, d.length);
        assertEquals(100, d[5] & 0xff);
        assertEquals(140, d[32 * 24 + 6] & 0xff);
        assertEquals(110, d[32 * 24 + 7] & 0xff);
    }
}
