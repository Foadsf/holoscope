package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * Issue #124: the shutter showed the same spinning quarter arc whether or not a run's length was known, and turned it
 * 9 degrees per drawn frame, so it spun twice as fast on a 120 Hz screen. A run of known length (Stack slices, Surface
 * slices, Stitch tiles) shows the share done; the spinner turns by time.
 */
public class ShutterProgressTest {
    @Test
    public void knownLengthShowsTheShareDone() {
        assertEquals(0f, ShutterButton.sweepDeg(0f), 1e-4f);
        assertEquals(108f, ShutterButton.sweepDeg(3f / 10f), 1e-3f);
        assertEquals(360f, ShutterButton.sweepDeg(1f), 1e-4f);
        assertEquals("clamped", 360f, ShutterButton.sweepDeg(1.5f), 1e-4f);
        assertEquals("clamped", 0f, ShutterButton.sweepDeg(-0.2f), 1e-4f);
    }

    @Test
    public void unknownLengthHasNoSweep() {
        assertTrue(Float.isNaN(ShutterButton.sweepDeg(Float.NaN)));
    }

    @Test
    public void spinnerTurnsByTimeNotByFrame() {
        // 540 degrees per second: 9 degrees per 60 Hz frame, as before, and also 9 per two 120 Hz frames
        assertEquals(0f, ShutterButton.spinDeg(0), 1e-3f);
        assertEquals(180f, ShutterButton.spinDeg(1000), 1e-3f);
        assertEquals(270f, ShutterButton.spinDeg(500), 1e-3f);
        float a = ShutterButton.spinDeg(10_000), b = ShutterButton.spinDeg(10_000 + 1000 / 60);
        assertEquals(8.64f, ((b - a) % 360 + 360) % 360, 1e-2f);
    }
}