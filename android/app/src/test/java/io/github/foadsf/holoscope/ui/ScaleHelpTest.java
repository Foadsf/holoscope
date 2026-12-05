package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** G-UX-16's card line: each tier's opening words (the gate's table), then ScaleGate's reason. */
public class ScaleHelpTest {
    @Test
    public void eachTierOpensWithTheGatesWords() {
        assertTrue(ScaleHelp.line(ScaleHelp.State.UNKNOWN, null).startsWith("No scale"));
        assertTrue(ScaleHelp.line(ScaleHelp.State.APPROX, null).startsWith("Approximate scale"));
        assertTrue(ScaleHelp.line(ScaleHelp.State.CALIBRATED, null).startsWith("Calibrated scale"));
    }

    @Test
    public void theReasonFollowsAsItsOwnSentence() {
        // ScaleGate's wording for the three UNKNOWN / APPROX reasons a new user meets first
        assertEquals("No scale: no lengths and no scale bar.\nFocus at infinity or unknown.",
                ScaleHelp.line(ScaleHelp.State.UNKNOWN, "focus at infinity or unknown"));
        assertEquals("Approximate scale (≈): a guide from the lens, not a measurement.\n"
                        + "Approximate only: this camera is not calibrated.",
                ScaleHelp.line(ScaleHelp.State.APPROX, "approximate only: this camera is not calibrated"));
        assertTrue(ScaleHelp.line(ScaleHelp.State.APPROX, "approximate only: no calibration at 9.00 D")
                .endsWith("Approximate only: no calibration at 9.00 D."));
        assertEquals(ScaleHelp.line(ScaleHelp.State.CALIBRATED, null), ScaleHelp.line(ScaleHelp.State.CALIBRATED, " "));
    }
}
