package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * The RAW burst restarts exactly where G-RAW-1 fails: a step above num/den of the requested frame duration, the one
 * fraction in python/holoscope/gates/raw_step_bound.json that G-RAW-1's judge reads too (python/tests/test_step_bound.py).
 * Every test is relative to that constant except todaysValuePinned, which a change of the constant must break.
 */
public class BurstGapTest {
    // camera 0 of the test phone: RAW16 4032x3024 minimum frame duration (report min_frame_duration_ns)
    private static final long MIN_FRAME = 33_331_760L;
    private static final long LIM = Math.min(MIN_FRAME * BuildConfig.RAW_STEP_NUM / BuildConfig.RAW_STEP_DEN,
            BuildConfig.RAW_STEP_CAP_NS);

    @Test
    public void limitIsTheSharedConstant() {
        assertEquals(CameraController.RAW_GAP_NUM, BuildConfig.RAW_STEP_NUM);
        assertEquals(CameraController.RAW_GAP_DEN, BuildConfig.RAW_STEP_DEN);
        assertEquals(CameraController.RAW_GAP_CAP_NS, BuildConfig.RAW_STEP_CAP_NS);
        assertEquals(LIM, CameraController.rawStepLimitNs(MIN_FRAME, 20_000_000L));  // exposure within a slot
        assertEquals(50_000_000L * BuildConfig.RAW_STEP_NUM / BuildConfig.RAW_STEP_DEN,
                CameraController.rawStepLimitNs(MIN_FRAME, 50_000_000L));          // exposure longer than a slot
        assertEquals(0L, CameraController.rawStepLimitNs(0, 0));
    }

    @Test
    public void restartsAboveTheBoundOnly() {
        long lim = CameraController.rawStepLimitNs(MIN_FRAME, 20_000_000L);
        assertFalse(CameraController.rawStepTooLong(0, 33_302_116L, lim, 33_333_000L));  // nraw1's steps
        assertFalse(CameraController.rawStepTooLong(0, lim, lim, 33_333_000L));          // at the bound: G-RAW-1 passes
        assertTrue(CameraController.rawStepTooLong(0, lim + 1, lim, 33_333_000L));        // above it: G-RAW-1 fails
        assertTrue(CameraController.rawStepTooLong(0, 66_000_000L, lim, 33_333_000L));    // nraw2's gap (one slot)
    }

    @Test
    public void unknownLimitFallsBackToTheFrameDuration() {
        long d = 33_333_334L;
        long lim = Math.min(d * BuildConfig.RAW_STEP_NUM / BuildConfig.RAW_STEP_DEN, BuildConfig.RAW_STEP_CAP_NS);
        assertFalse(CameraController.rawStepTooLong(0, lim, 0, d));
        assertTrue(CameraController.rawStepTooLong(0, lim + 1, 0, d));
    }

    @Test
    public void todaysValuePinned() {
        // 6/5: GATES.md's "≤ 1.2 × the minimum frame duration". Breaks when the constant changes, on purpose; the old
        // 1.5 × factor kept the 45 ms step below, which G-RAW-1 fails.
        assertEquals(6L, BuildConfig.RAW_STEP_NUM);
        assertEquals(5L, BuildConfig.RAW_STEP_DEN);
        assertEquals(40_000_000L, BuildConfig.RAW_STEP_CAP_NS);
        assertEquals(39_998_112L, CameraController.rawStepLimitNs(MIN_FRAME, 20_000_000L));
        assertTrue(CameraController.rawStepTooLong(0, 45_000_000L, LIM, 33_333_000L));
    }
}
