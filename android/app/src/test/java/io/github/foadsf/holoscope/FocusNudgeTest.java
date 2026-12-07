package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * Issue #126: the calibrated window (FOCUS_MATCH_D either side of a calibrated focus) was a few pixels of the Focus
 * slider, so a thumb could not reliably set it. Nudges of 0.01 D reach every setting in that window.
 */
public class FocusNudgeTest {
    @Test
    public void aNudgeStepsOneHundredthOfADiopter() {
        assertEquals(1.41f, FocusNudge.next(1.40f, +1, 10f), 1e-4f);
        assertEquals(1.39f, FocusNudge.next(1.40f, -1, 10f), 1e-4f);
    }

    @Test
    public void staysInsideTheLensRange() {
        assertEquals(0f, FocusNudge.next(0.004f, -1, 10f), 1e-6f);
        assertEquals(10f, FocusNudge.next(9.995f, +1, 10f), 1e-6f);
    }

    @Test
    public void reachesTheCalibratedWindowOfAnySetting() {
        for (float target = 0.3f; target < 9.7f; target += 0.437f) {
            float f = 5.0f;
            int sign = target > f ? 1 : -1;
            for (int k = 0; k < 2000 && Math.abs(f - target) > Calibration.FOCUS_MATCH_D; k++) f = FocusNudge.next(f, sign, 10f);
            assertTrue("target " + target + " reached " + f, Math.abs(f - target) <= Calibration.FOCUS_MATCH_D);
        }
        assertTrue(FocusNudge.STEP_D <= Calibration.FOCUS_MATCH_D);
    }
}