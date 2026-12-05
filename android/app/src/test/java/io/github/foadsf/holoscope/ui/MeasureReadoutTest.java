package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * The Measure readout against the G-SCALE-0 tiers, through the same Readout the overlay's 250 ms refresh calls. The
 * engine below follows PlaneMeasureEngine's contract: a reason for every tier but CALIBRATED, and a calibrated length
 * (no uncertainty claimed) otherwise.
 */
public class MeasureReadoutTest {
    enum Tier { UNKNOWN, APPROX, CALIBRATED }

    static final String UNKNOWN_WHY = "no scale yet: focus distance unknown";
    static final String APPROX_WHY = "no measurement: approximate scale";
    static final String LENGTH = ".*\\d+(\\.\\d+)? (µm|mm).*";

    static final class TierEngine implements MeasureEngine {
        Tier tier = Tier.UNKNOWN;
        double um = 27000, uncertaintyUm = Double.NaN;

        @Override
        public String unavailableReason() {
            return tier == Tier.UNKNOWN ? UNKNOWN_WHY : tier == Tier.APPROX ? APPROX_WHY : null;
        }

        @Override
        public Result measureSegment(float x0, float y0, float x1, float y1) {
            Result r = new Result();
            String why = unavailableReason();
            if (why != null) {
                r.note = why;
                return r;
            }
            r.lengthUm = um;
            r.uncertaintyUm = uncertaintyUm;
            r.calibrated = true;
            return r;
        }
    }

    private static final float[] A = {0.4f, 0.5f}, B = {0.6f, 0.5f};

    @Test
    public void readoutFollowsTheTierWhileShown() {
        TierEngine e = new TierEngine();
        MeasureOverlay.Readout r = new MeasureOverlay.Readout();
        assertTrue(r.next(e, A, B, true));  // shown: the overlay forces one query
        assertEquals(UNKNOWN_WHY, r.text);
        assertFalse(r.text.matches(LENGTH));

        e.tier = Tier.CALIBRATED;  // later refresh ticks (force = false) pick the change up
        assertTrue(r.next(e, A, B, false));
        assertEquals("27.000 mm", r.text);
        assertFalse(r.next(e, A, B, false));  // nothing changed: no rewrite

        e.tier = Tier.APPROX;
        assertTrue(r.next(e, A, B, false));
        assertEquals(APPROX_WHY, r.text);
        assertFalse(r.text.matches(LENGTH));

        e.tier = Tier.UNKNOWN;
        assertTrue(r.next(e, A, B, false));
        assertEquals(UNKNOWN_WHY, r.text);

        e.tier = Tier.CALIBRATED;
        e.um = 27000 * 1.004;  // jitter below STEADY after a reason still shows: there is no length on screen to keep
        assertTrue(r.next(e, A, B, false));
        assertEquals("27.108 mm", r.text);
    }

    @Test
    public void refusalShowsPixelsReasonAndHowTo() {  // G-UX-19
        TierEngine e = new TierEngine();
        MeasureOverlay.Readout r = new MeasureOverlay.Readout();
        r.bufW = 1920;
        r.bufH = 1080;
        r.howTo = "How to calibrate: set the focus by hand, then tap Calibrate scale.";
        r.next(e, A, B, true);  // 0.2 of the 1920 px width
        assertEquals("384 px\n" + UNKNOWN_WHY + "\nHow to calibrate: set the focus by hand, then tap Calibrate scale.", r.text);
        assertFalse(r.text.matches("(?s)" + LENGTH));  // no µm or mm without a calibrated scale

        float[] c = {0.4f, 0.5f}, d = {0.7f, 0.9f};  // 576 x 432 px: 720 px
        assertTrue(r.next(e, c, d, false));  // a handle moved: the pixels follow without waiting for STEADY
        assertTrue(r.text.startsWith("720 px\n"));

        e.tier = Tier.CALIBRATED;  // once calibrated, the physical length replaces the pixels
        assertTrue(r.next(e, A, B, false));
        assertEquals("27.000 mm", r.text);
    }

    @Test
    public void pixelLengthNeedsTheBufferSize() {
        assertTrue(Double.isNaN(MeasureOverlay.pixelLength(A, B, 0, 1080)));
        assertEquals(384.0, MeasureOverlay.pixelLength(A, B, 1920, 1080), 1e-3);
    }

    @Test
    public void calibratedLengthHasNoApproximateMark() {
        TierEngine e = new TierEngine();
        e.tier = Tier.CALIBRATED;
        MeasureOverlay.Readout r = new MeasureOverlay.Readout();
        r.next(e, A, B, true);
        assertFalse(r.text.contains("≈"));
        e.uncertaintyUm = 50;
        r.next(e, A, B, true);
        assertEquals("27.000 mm ± 0.050", r.text);
        // "≈" marks only a result the engine flags as not calibrated, as ScaleBarView marks an approximate scale
        MeasureEngine.Result x = new MeasureEngine.Result();
        x.lengthUm = 12.5;
        assertEquals("≈ 12.5 µm", MeasureOverlay.format(x));
    }
}
