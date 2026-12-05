package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class SurfaceMapTest {
    private static final int GW = 40, GH = 30;

    /** A tilted plane at about 120 mm with a 50 µm step (toward the camera) on the right half. */
    private static float[] tiltedStep(boolean[] valid) {
        float[] d = new float[GW * GH];
        for (int y = 0; y < GH; y++)
            for (int x = 0; x < GW; x++) {
                double zMm = 120.0 + 0.01 * x - 0.005 * y - (x >= GW / 2 ? 0.050 : 0);
                d[y * GW + x] = (float) (1000.0 / zMm);
                valid[y * GW + x] = true;
            }
        return d;
    }

    @Test
    public void calibratedHeightIsMicrometresAboveThePlane() {
        boolean[] v = new boolean[GW * GH];
        SurfaceMap m = SurfaceMap.from(tiltedStep(v), v, GW, GH, true);
        assertEquals("≈ µm", m.unit());
        // the step is 50 µm across neighbouring cells; the plane fitted over the whole map tilts by a few µm a cell
        double left = m.h[15 * GW + GW / 2 - 1], right = m.h[15 * GW + GW / 2];
        assertEquals(50.0, right - left, 3.0);
        // inside one flat half the plane-removed roughness is near zero; across the step a fitted plane leaves
        // Ra = 0.208 x step for a step in the middle (residual of a straight line fitted to a step function)
        SurfaceMap.Roughness flat = m.roughness(0, 0, GW / 2, GH);
        assertTrue(flat.rq < 0.5);
        SurfaceMap.Roughness step = m.roughness(0, 0, GW, GH);
        assertEquals(0.208 * 50, step.ra, 1.0);
        assertEquals(GW * GH, step.cells);
    }

    @Test
    public void uncalibratedHeightIsRelative() {
        boolean[] v = new boolean[GW * GH];
        SurfaceMap m = SurfaceMap.from(tiltedStep(v), v, GW, GH, false);
        assertEquals("relative", m.unit());
        assertEquals(0f, m.lo, 0f);
        assertEquals(1f, m.hi, 0f);
        assertTrue(m.h[15 * GW + GW / 2] > m.h[15 * GW + GW / 2 - 1] + 0.3f);
    }

    @Test
    public void cellsWithoutDepthStayEmpty() {
        boolean[] v = new boolean[GW * GH];
        float[] d = tiltedStep(v);
        v[0] = false;
        d[1] = Float.NaN;
        SurfaceMap m = SurfaceMap.from(d, v, GW, GH, true);
        assertTrue(Float.isNaN(m.h[0]) && Float.isNaN(m.h[1]));
        assertEquals(GW * GH - 2, m.validCells);
        assertEquals(SurfaceMap.NO_DEPTH, m.argb()[0]);
        SurfaceMap.Roughness none = SurfaceMap.from(new float[4], new boolean[4], 2, 2, true).roughness(0, 0, 2, 2);
        assertTrue(Double.isNaN(none.ra));
        assertFalse(none.cells > 0);
    }

    @Test
    public void rotationTurnsClockwise() {
        // 3 x 2 grid, values = index
        float[] v = {0, 1, 2, 3, 4, 5};
        SurfaceMap m = SurfaceMap.of(3, 2, v, true, 0, 5, 6);
        SurfaceMap r = m.rotated(90);
        assertEquals(2, r.gw);
        assertEquals(3, r.gh);
        // clockwise: the bottom-left (3) comes to the top-left, the top-left (0) to the top-right
        assertEquals(3f, r.h[0], 0f);
        assertEquals(0f, r.h[1], 0f);
        assertEquals(5f, r.h[4], 0f);
        SurfaceMap back = r.rotated(270);
        for (int i = 0; i < 6; i++) assertEquals(v[i], back.h[i], 0f);
        assertEquals(5f, m.rotated(180).h[0], 0f);
    }

    @Test
    public void colourEnds() {
        assertEquals(0xFF440154, SurfaceMap.colour(0));
        assertEquals(0xFFFDE725, SurfaceMap.colour(1));
        assertEquals(0xFFFDE725, SurfaceMap.colour(7));
    }

    @Test
    public void breathingAndWindow() {
        assertEquals(1.0, DepthFromFocus.breathingScale(8.0, 8.0, 4.3e-3), 1e-12);
        assertTrue(DepthFromFocus.breathingScale(9.0, 8.0, 4.3e-3) > 1.0);  // nearer focus: lens farther out
        assertEquals(4, DepthFromFocus.fitHalf(new double[]{7.0, 7.125, 7.25, 7.375}, 0.5));
        assertEquals(1, DepthFromFocus.fitHalf(new double[]{7.0}, 0.5));
    }
}
