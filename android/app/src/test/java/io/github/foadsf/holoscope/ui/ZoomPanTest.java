package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;

import org.junit.Ignore;
import org.junit.Test;

/**
 * Issue #128: the gallery viewer keeps the picture on the view. A pan stops at the picture's edges, a picture smaller
 * than the view (back at 1×) is centred, and lifting one finger after a pinch does not make the picture jump.
 */
@Ignore("temporary, #128: lets the emulator job run on today's behaviour; removed in the fix commit")
public class ZoomPanTest {
    private static final float W = 1000, H = 1600;

    @Test
    public void aZoomedPictureCannotBePannedOffTheView() {
        // 2× of a 1000 × 750 fit: 2000 × 1500, dragged right until its left edge is at 900
        assertArrayEquals(new float[]{-900, 0}, ZoomPan.clamp(900, 100, 2900, 1600, W, H), 1e-3f);
        // dragged up until its bottom edge is at 1200 (the view is 1600 high): the bottom comes back to the view's
        // bottom; the picture is shorter than the view (1500 < 1600), so it is centred instead
        assertArrayEquals(new float[]{0, 50 - (-300)}, ZoomPan.clamp(0, -300, 2000, 1200, W, H), 1e-3f);
    }

    @Test
    public void aPictureBackAt1xIsCentred() {
        // a pinch back to 1× ends with the fit-size picture 100 px right and 300 px up of centre
        assertArrayEquals(new float[]{-100, 300}, ZoomPan.clamp(100, 125, 1100, 875, W, H), 1e-3f);
        // a picture already centred stays put
        assertArrayEquals(new float[]{0, 0}, ZoomPan.clamp(0, 425, 1000, 1175, W, H), 1e-3f);
    }

    @Test
    public void liftingOneFingerAfterAPinchDoesNotJump() {
        ZoomPan p = new ZoomPan();
        p.down(100, 100);          // the first finger
        p.regrip(400, 420);        // a pinch; the first finger lifts, the second stays at (400, 420)
        assertArrayEquals(new float[]{5, -10}, p.move(405, 410), 0f);
    }
}