package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * The focus drag follows the viewer's up and down at every turn (issue #127). The layout stays portrait and only the
 * labels turn (G-UX-12), so at 90 and 270° the viewer's vertical is the screen's horizontal.
 */
public class FocusDragTest {
    private static final float W = 1440, H = 2000, EPS = 1e-6f;

    @Test
    public void portraitKeepsTodaysDrag() {
        assertTrue(FocusDrag.starts(0, 0, -100));
        assertFalse(FocusDrag.starts(0, 100, 0));
        // finger moving up: GestureDetector's distance (previous minus current) is +100 in y; nearer focus
        assertEquals(100 / (2 * H), FocusDrag.delta(0, 0, 100, W, H), EPS);
    }

    @Test
    public void at90TheViewersVerticalIsTheScreensHorizontal() {
        // turn 90: the phone's right edge is up, so the viewer's up is the screen's +x
        assertTrue("viewer-vertical drag starts", FocusDrag.starts(90, 100, 0));
        assertFalse("viewer-horizontal drag does not", FocusDrag.starts(90, 0, -100));
        // finger moving to screen +x (viewer up): distance -100 in x; nearer, over the viewer's height (screen width)
        assertEquals(100 / (2 * W), FocusDrag.delta(90, -100, 0, W, H), EPS);
        assertEquals(0, FocusDrag.delta(90, 0, 100, W, H), EPS);
    }

    @Test
    public void at270TheViewersUpIsTheScreensLeft() {
        assertTrue(FocusDrag.starts(270, -100, 0));
        assertFalse(FocusDrag.starts(270, 0, 100));
        assertEquals(100 / (2 * W), FocusDrag.delta(270, 100, 0, W, H), EPS);
    }

    @Test
    public void theGaugeSitsAtTheImagesRightEdgeForTheViewer() {
        // image (100, 200)-(1300, 1800) on the W × H layer; the gauge goes at the viewer's right edge of it
        assertEquals(1300, FocusDrag.viewerRight(0, W, H, 100, 200, 1300, 1800), EPS);
        assertEquals(1800, FocusDrag.viewerRight(90, W, H, 100, 200, 1300, 1800), EPS);
        assertEquals(W - 100, FocusDrag.viewerRight(180, W, H, 100, 200, 1300, 1800), EPS);
        assertEquals(H - 200, FocusDrag.viewerRight(270, W, H, 100, 200, 1300, 1800), EPS);
        // the same edge as MicroscopeScreen's viewer frame: its viewer point (viewerRight, 0) lies on the image's edge
        float[] p = MicroscopeScreen.viewerPoint(90, 0, 0, W, H, 1800, 0);
        assertEquals(1800, p[1], EPS);
    }

    @Test
    public void at180UpAndDownSwap() {
        assertTrue(FocusDrag.starts(180, 0, 100));
        assertEquals(-100 / (2 * H), FocusDrag.delta(180, 0, 100, W, H), EPS);
    }
}
