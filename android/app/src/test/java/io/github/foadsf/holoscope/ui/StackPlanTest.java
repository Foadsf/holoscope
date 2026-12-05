package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** Stack mode's slider mapping and focus plan. */
public class StackPlanTest {
    private static final float EPS = 1e-5f;

    @Test
    public void slidersRoundTripAndClamp() {
        assertEquals(StackPlan.MIN_SLICES, StackPlan.slices(0f));
        assertEquals(StackPlan.MAX_SLICES, StackPlan.slices(1f));
        assertEquals(StackPlan.MAX_SLICES, StackPlan.slices(7f));
        assertEquals(StackPlan.DEFAULT_SLICES, StackPlan.slices(StackPlan.slicesFraction(StackPlan.DEFAULT_SLICES)));
        assertEquals(StackPlan.MIN_SPAN_D, StackPlan.spanD(0f), EPS);
        assertEquals(StackPlan.MAX_SPAN_D, StackPlan.spanD(1f), EPS);
        assertEquals(StackPlan.DEFAULT_SPAN_D, StackPlan.spanD(StackPlan.spanFraction(StackPlan.DEFAULT_SPAN_D)), EPS);
    }

    @Test
    public void centredEvenAscending() {
        float[] d = StackPlan.focusDistances(5f, 5, 2f, 10f);
        assertArrayEquals(new float[]{4f, 4.5f, 5f, 5.5f, 6f}, d, EPS);
    }

    @Test
    public void spanShiftedInsideTheLensRange() {
        assertArrayEquals(new float[]{0f, 0.5f, 1f, 1.5f, 2f}, StackPlan.focusDistances(0.3f, 5, 2f, 10f), EPS);
        assertArrayEquals(new float[]{8f, 8.5f, 9f, 9.5f, 10f}, StackPlan.focusDistances(9.9f, 5, 2f, 10f), EPS);
        assertEquals(StackPlan.MIN_SLICES, StackPlan.focusDistances(5f, 2, 2f, 10f).length);  // at least 4 photos
        float[] all = StackPlan.focusDistances(1f, 4, 6f, 3f);  // span wider than the range: the whole range
        assertEquals(0f, all[0], EPS);
        assertEquals(3f, all[3], EPS);
        for (int i = 1; i < all.length; i++) assertTrue(all[i] > all[i - 1]);
    }

    @Test
    public void noFocusRangeNoPlan() {
        assertNull(StackPlan.focusDistances(1f, 10, 2f, 0f));
        assertNull(StackPlan.focusDistances(Float.NaN, 10, 2f, 10f));
    }
}
