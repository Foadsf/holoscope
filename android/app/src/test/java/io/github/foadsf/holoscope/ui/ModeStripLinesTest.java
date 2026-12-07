package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * Issue #125: on a 320 dp screen (the CI emulators) the seven mode tabs were 32-40 dp wide, below G-UX-1's 48 dp. The
 * strip takes a second line when one line cannot give every tab 48 dp; the 480 dp test phone keeps one line.
 */
public class ModeStripLinesTest {
    private static final int TABS = Mode.values().length;

    /** A tab's length on a strip of this length with this many lines (2 dp margins each side). */
    private static float tab(float lengthDp, int lines) {
        return lengthDp / ((TABS + lines - 1) / lines) - 4;
    }

    @Test
    public void wideStripsKeepOneLine() {
        assertEquals(1, ModeStrip.lines(468, TABS));  // SM-N950F portrait: 480 dp less the strip's 12 dp margins
        assertEquals(1, ModeStrip.lines(464, TABS));  // its landscape height less 16 dp
    }

    @Test
    public void narrowStripsTakeTwoLines() {
        assertEquals(2, ModeStrip.lines(308, TABS));  // the 320 dp CI emulators
        assertEquals(2, ModeStrip.lines(348, TABS));  // a 360 dp phone
    }

    @Test
    public void everyTabIsATouchTarget() {
        for (int len = 300; len <= 1200; len += 4) {
            int n = ModeStrip.lines(len, TABS);
            assertTrue(len + " dp: " + tab(len, n) + " dp a tab", tab(len, n) >= Style.TOUCH_DP);
        }
    }
}