package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class MeasureSteadyTest {
    private static MeasureEngine.Result r(double um, boolean cal, String note) {
        MeasureEngine.Result x = new MeasureEngine.Result();
        x.lengthUm = um;
        x.calibrated = cal;
        x.note = note;
        return x;
    }

    @Test
    public void jitterBelowThresholdKeepsTheReadout() {
        assertTrue(MeasureOverlay.steady(r(27321, false, "n"), r(27321 * 1.004, false, "n")));
        assertTrue(MeasureOverlay.steady(r(27321, false, "n"), r(27321 * 0.996, false, "n")));
    }

    @Test
    public void aRealChangeUpdatesIt() {
        assertFalse(MeasureOverlay.steady(r(27321, false, "n"), r(27321 * 1.006, false, "n")));
        assertFalse(MeasureOverlay.steady(r(27321, false, "n"), r(27321 / 2, false, "n")));  // 2x zoom
    }

    @Test
    public void kindChangesAlwaysUpdate() {
        assertFalse(MeasureOverlay.steady(null, r(1, false, null)));
        assertFalse(MeasureOverlay.steady(r(1, false, null), r(1, true, null)));
        assertFalse(MeasureOverlay.steady(r(1, false, null), r(1, false, "different surfaces")));
        assertFalse(MeasureOverlay.steady(r(1, false, null), r(Double.NaN, false, null)));
        assertTrue(MeasureOverlay.steady(r(Double.NaN, false, "x"), r(Double.NaN, false, "x")));
    }
}
