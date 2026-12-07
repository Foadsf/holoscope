package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** G-UX-18: the calibration panel hands the in-app calibration exactly the drags and lengths the user set. */
public class CalDragsTest {
    @Test
    public void aDragKeepsItsEndsWhenTheHandlesMoveOn() {
        CalDrags d = new CalDrags();
        float[] a = {0.402204f, 0.423657f}, b = {0.658466f, 0.396562f};
        d.lengthMm = 35;
        d.add(a, b, 370, 2.73);
        b[0] = 0.699405f;  // the handle is dragged on to the next mark
        b[1] = 0.392233f;
        d.step(5);
        d.add(a, b, 429, 2.73);
        float[][] s = d.segments();
        assertArrayEquals(new float[]{0.402204f, 0.423657f, 0.658466f, 0.396562f}, s[0], 0f);
        assertArrayEquals(new float[]{0.402204f, 0.423657f, 0.699405f, 0.392233f}, s[1], 0f);
        assertArrayEquals(new double[]{35, 40}, d.lengthsMm(), 0);
        assertEquals(429, d.pxAt(1), 0);
    }

    @Test
    public void eachDragKeepsTheFocusItWasAddedAt() {
        // issue #127: a focus search, drag or nudge between drags must not move the drags already added
        CalDrags d = new CalDrags();
        float[] a = {0.35f, 0.65f}, b = {0.65f, 0.65f};
        d.add(a, b, 400, 2.73);
        d.add(a, b, 400, 2.73);
        d.add(a, b, 400, 3.40);
        assertArrayEquals(new double[]{2.73, 2.73, 3.40}, d.focusesD(), 0);
        d.undo();
        assertArrayEquals(new double[]{2.73, 2.73}, d.focusesD(), 0);
    }

    @Test
    public void theLengthStaysInRangeAndUndoDropsTheLastDrag() {
        CalDrags d = new CalDrags();
        d.lengthMm = 3;
        d.step(-5);
        assertEquals(CalDrags.MIN_MM, d.lengthMm);
        d.lengthMm = 998;
        d.step(5);
        assertEquals(CalDrags.MAX_MM, d.lengthMm);
        float[] p = {0, 0};
        d.add(p, p, 0, 2.73);
        d.add(p, p, 0, 2.73);
        assertTrue(d.undo());
        assertEquals(1, d.count());
        d.clear();
        assertEquals(0, d.count());
        assertFalse(d.undo());
        assertEquals(0, d.segments().length);
    }
}
