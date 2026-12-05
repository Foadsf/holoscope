package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/** The RAW preview's white-balance fallback when the capture result has no COLOR_CORRECTION_GAINS. */
public class RawPreviewTest {
    @Test
    public void gainsAreGreenOverEachChannel() {
        assertArrayEquals(new double[]{2, 1, 1, 1.25}, RawBurst.gainsFromNeutral(0.5, 1, 0.8), 1e-12);
    }

    @Test
    public void noGainsWithoutAUsableNeutral() {
        assertNull(RawBurst.gainsFromNeutral(0, 1, 1));
        assertNull(RawBurst.gainsFromNeutral(1, Double.NaN, 1));
        assertNull(RawBurst.gainsFromNeutral(1, 1, -1));
    }
}
