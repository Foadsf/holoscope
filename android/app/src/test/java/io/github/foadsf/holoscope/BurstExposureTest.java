package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class BurstExposureTest {
    private static final long CAP = BurstExposure.OBSERVED_CAP_NS;

    private static double ev(long ns, int iso) {
        return Math.log(ns * (double) iso) / Math.log(2);
    }

    @Test
    public void atTheCapNothingChanges() {
        BurstExposure f = BurstExposure.fit(CAP, 400, 0, CAP, 40, 1600);
        assertFalse(f.capped);
        assertEquals(CAP, f.exposureNs);
        assertEquals(400, f.iso);
        // an HDR bracket whose 0 EV frame is the longest: same
        assertFalse(BurstExposure.fit(CAP, 400, 0, CAP, 40, 1600).capped);
    }

    @Test
    public void aHairOverTheCapIsNotCapped() {
        // phone run 2026-12-05 21:35: auto exposure 30.006 ms against the 50 Hz cap of 30 ms
        BurstExposure f = BurstExposure.fit(30_006_000L, 320, 0, 30_000_000L, 40, 1600);
        assertFalse(f.capped);
        assertEquals(320, f.iso);
        assertTrue(BurstExposure.fit(30_400_000L, 320, 0, 30_000_000L, 40, 1600).capped);  // 1.3 % over
    }

    @Test
    public void justAboveTheCapTradesExposureForIsoAtEqualEv() {
        long held = CAP + 1_000_000L;  // 1 ms over
        BurstExposure f = BurstExposure.fit(held, 400, 0, CAP, 40, 1600);
        assertTrue(f.capped);
        assertTrue(f.exposureNs <= CAP);
        assertTrue(f.iso > 400);
        assertEquals(ev(held, 400), ev(f.exposureNs, f.iso), 0.01);
        assertEquals(0, f.evLost, 0.01);
    }

    @Test
    public void theIsoClampLimitsTheTradeAndReportsTheEvLost() {
        BurstExposure f = BurstExposure.fit(4 * CAP, 1000, 0, CAP, 40, 1600);  // wants ISO 4000
        assertTrue(f.capped);
        assertEquals(1600, f.iso);
        assertTrue(f.exposureNs <= CAP);
        assertEquals(Math.log(4000.0 / 1600) / Math.log(2), f.evLost, 0.01);
    }

    @Test
    public void aBracketIsCappedByItsLongestFrame() {
        // 20 ms held with a +1 EV frame: 40 ms is over the cap, so the whole bracket shifts
        BurstExposure f = BurstExposure.fit(20_000_000L, 100, 1, CAP, 40, 1600);
        assertTrue(f.capped);
        assertTrue(f.exposureNs * 2 <= CAP);
        assertEquals(ev(20_000_000L, 100), ev(f.exposureNs, f.iso), 0.01);
        // the shipped bracket (-4/-2/0) at 20 ms is under the cap
        assertFalse(BurstExposure.fit(20_000_000L, 100, 0, CAP, 40, 1600).capped);
    }

    @Test
    public void theCapIsTheRawFrameDurationWhenThatIsLonger() {
        assertEquals(CAP, BurstExposure.capNs(0));
        assertEquals(50_000_000L, BurstExposure.capNs(50_000_000L));
    }

    @Test
    public void underAntiFlickerTheCapIsWholeHalfPeriods() {
        assertEquals(30_000_000L, BurstExposure.capNs(0, 50));
        assertEquals(CAP, BurstExposure.capNs(0, 0));
        // 60 Hz: four 8.33 ms half-periods
        assertEquals(4 * (1_000_000_000L / 120), BurstExposure.capNs(0, 60));
        // and a frame cut at the 50 Hz cap is applied unchanged: 30 ms is already a whole number of half-periods
        long cap = BurstExposure.capNs(0, 50);
        BurstExposure f = BurstExposure.fit(40_000_000L, 100, 0, cap, 40, 1600);
        assertTrue(f.capped);
        assertEquals(30_000_000L, f.exposureNs);
        assertEquals(133, f.iso);
    }
}
