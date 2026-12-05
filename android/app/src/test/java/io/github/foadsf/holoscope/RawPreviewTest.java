package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** The RAW preview's white-balance fallback when the capture result has no COLOR_CORRECTION_GAINS. */
public class RawPreviewTest {
    @Test
    public void gainsAreGreenOverEachChannel() {
        assertArrayEquals(new double[]{2, 1, 1, 1.25}, RawBurst.gainsFromNeutral(0.5, 1, 0.8), 1e-12);
    }

    @Test
    public void aUiShotHandsBackTheControlsTheBurstHeld() {
        CameraController.Controls c = new CameraController.Controls();
        c.afAuto = true;
        c.aeAuto = true;
        c.exposureNs = 20_000_000;
        c.iso = 125;
        c.torch = true;
        c.focusDiopters = 3.5f;
        CameraController.Controls kept = RawBurst.snapshot(c);
        // what holdForBurst does with the bracket's first frame (-4 EV)
        c.aeAuto = false;
        c.afAuto = false;
        c.exposureNs = 1_250_000;
        c.iso = 80;
        c.torch = false;
        c.focusDiopters = 0.5f;
        RawBurst.restore(c, kept);
        assertTrue(c.aeAuto && c.afAuto && c.torch);
        assertEquals(20_000_000L, c.exposureNs);
        assertEquals(125, c.iso);
        assertEquals(3.5f, c.focusDiopters, 0f);
    }

    @Test
    public void noGainsWithoutAUsableNeutral() {
        assertNull(RawBurst.gainsFromNeutral(0, 1, 1));
        assertNull(RawBurst.gainsFromNeutral(1, Double.NaN, 1));
        assertNull(RawBurst.gainsFromNeutral(1, 1, -1));
    }
}
