package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * Where Measure's two end points start. The preview's focus gesture is a vertical drag, and the natural place for it
 * is the middle of the screen; a drag that starts on a handle moves the handle instead of the focus. So in every
 * orientation each start point stays off the screen's centre column by more than half a handle plus a margin, the
 * two handles do not overlap, and both sit whole inside the image, where they can be grabbed.
 */
public class MeasureStartTest {
    static final float DENSITY = 3f;  // xxhdpi, the SM-N950F's
    static final float HANDLE_PX = 56 * DENSITY;  // MeasureOverlay's handle size, 56 dp
    static final float CLEAR_PX = HANDLE_PX / 2 + 16 * DENSITY;

    @Test
    public void startPointsAreOffTheCentreColumn() {
        // The camera's buffer is landscape; the app turns it upright, so a portrait screen shows it at 90 or 270 and
        // a landscape screen at 0 or 180.
        int[][] views = {{1440, 2294}, {2700, 1300}, {1080, 1800}, {1800, 1000}};
        int[][] buffers = {{1440, 1080}, {1920, 1080}};
        for (int rot : new int[]{0, 90, 180, 270}) {
            for (int[] v : views) {
                if ((v[1] > v[0]) != (rot % 180 != 0)) continue;
                for (int[] b : buffers) {
                    ImageGeometry g = new ImageGeometry(v[0], v[1], b[0], b[1], rot);
                    String where = "rot " + rot + " view " + v[0] + "x" + v[1] + " buffer " + b[0] + "x" + b[1];
                    float[] pa = g.toView(MeasureOverlay.START_A[0], MeasureOverlay.START_A[1]);
                    float[] pb = g.toView(MeasureOverlay.START_B[0], MeasureOverlay.START_B[1]);
                    for (float[] p : new float[][]{pa, pb}) {
                        assertTrue(where + ": point at x " + p[0] + " is on the centre column",
                                Math.abs(p[0] - v[0] / 2f) > CLEAR_PX);
                        assertTrue(where + ": handle leaves the image",
                                p[0] - HANDLE_PX / 2 >= g.left && p[0] + HANDLE_PX / 2 <= g.left + g.width
                                        && p[1] - HANDLE_PX / 2 >= g.top && p[1] + HANDLE_PX / 2 <= g.top + g.height);
                    }
                    assertTrue(where + ": handles overlap",
                            Math.max(Math.abs(pa[0] - pb[0]), Math.abs(pa[1] - pb[1])) > HANDLE_PX);
                }
            }
        }
    }
}
