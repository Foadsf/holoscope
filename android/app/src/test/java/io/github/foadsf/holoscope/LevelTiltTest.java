package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class LevelTiltTest {
    @Test
    public void jitterAcrossARoundingBoundaryKeepsTheShownDigit() {
        // run 2 of G-UX-15: the tilt sat near 16.05°, and the text flickered between 16.0° and 16.1°
        float shown = LevelView.shownTilt(Float.NaN, 16.04f);
        assertEquals(16.0f, shown, 1e-6f);
        for (float t : new float[]{16.06f, 16.04f, 16.07f, 15.96f, 16.09f}) {
            shown = LevelView.shownTilt(shown, t);
            assertEquals(16.0f, shown, 1e-6f);
        }
    }

    @Test
    public void aRealChangeMovesIt() {
        assertEquals(16.1f, LevelView.shownTilt(16.0f, 16.10f), 1e-6f);
        assertEquals(15.9f, LevelView.shownTilt(16.0f, 15.89f), 1e-6f);
        assertEquals(3.0f, LevelView.shownTilt(16.0f, 3.02f), 1e-6f);
        assertEquals(16.0f, LevelView.shownTilt(16.0f, Float.NaN), 1e-6f);
    }
}
