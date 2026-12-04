package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;

import android.content.pm.ActivityInfo;

import org.junit.Test;

/** G-UX-9/10: the orientation chosen from gravity, its hysteresis and the flat case. */
public class OrientationFollowerTest {
    private static final double G = 9.81;

    private static double[] at(double angleDeg, double tiltFromFlatDeg) {
        double plane = G * Math.sin(Math.toRadians(tiltFromFlatDeg)), z = G * Math.cos(Math.toRadians(tiltFromFlatDeg));
        double a = Math.toRadians(angleDeg);
        return new double[]{plane * Math.sin(a), plane * Math.cos(a), z};
    }

    private static int decide(double angleDeg, double tilt, int current) {
        double[] g = at(angleDeg, tilt);
        return OrientationFollower.decide(g[0], g[1], g[2], current);
    }

    @Test
    public void quarterTurnsWhenUpright() {
        assertEquals(0, decide(0, 90, 90));
        assertEquals(90, decide(90, 90, 0));
        assertEquals(180, decide(180, 90, 0));
        assertEquals(270, decide(270, 90, 0));
    }

    @Test
    public void hysteresisHoldsUntil65Degrees() {
        assertEquals(0, decide(60, 90, 0));
        assertEquals(0, decide(64, 90, 0));
        assertEquals(90, decide(66, 90, 0));
        assertEquals(90, decide(30, 90, 90));   // coming back: holds at 30° from portrait
        assertEquals(0, decide(24, 90, 90));
    }

    @Test
    public void steepDeskStandStillDecides() {
        // 20° from flat: the platform's listener gives up here; this rule does not.
        assertEquals(90, decide(90, 20, 0));
        assertEquals(270, decide(268, 15, 0));
    }

    @Test
    public void flatKeepsTheLastOrientation() {
        assertEquals(90, decide(0, 5, 90));
        assertEquals(270, decide(180, 10, 270));
        assertEquals(90, OrientationFollower.decide(0, 0, G, 90));
        assertEquals(90, OrientationFollower.decide(0, 0, 0, 90));
    }

    @Test
    public void angleConvention() {
        assertEquals(0, OrientationFollower.angleDeg(0, G), 1e-9);    // upright: gravity reads +y
        assertEquals(90, OrientationFollower.angleDeg(G, 0), 1e-9);   // right edge up
        assertEquals(270, OrientationFollower.angleDeg(-G, 0), 1e-9);
    }

    @Test
    public void pinCycle() {
        int p = OrientationFollower.AUTO;
        int[] want = {0, 90, 180, 270, OrientationFollower.AUTO};
        for (int w : want) {
            p = OrientationFollower.nextPin(p);
            assertEquals(w, p);
        }
    }

    @Test
    public void phoneMapping() {
        assertEquals(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT, OrientationFollower.screenOrientation(0, false));
        assertEquals(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE, OrientationFollower.screenOrientation(90, false));
        assertEquals(ActivityInfo.SCREEN_ORIENTATION_REVERSE_PORTRAIT, OrientationFollower.screenOrientation(180, false));
        assertEquals(ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE, OrientationFollower.screenOrientation(270, false));
    }
}
