package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * VCM pre-wind (issue #113 part 4). A voice-coil lens lands a little differently depending on the side it comes from
 * (backlash). Sweeps and stacks run far to near (rising diopters), so a search's park at its peak, which comes back
 * from the far end, and the first slice of a stack, which comes from wherever the live view left the lens, first
 * settle PREWIND_D below their target. Every landing then comes from the same side as the sweep's.
 */
public class PrewindTest {
    @Test
    public void prewindIsBelowTheTarget() {
        assertEquals(7.5f, FocusSearch.prewindD(8f), 1e-6f);
        assertEquals(0f, FocusSearch.prewindD(0.3f), 1e-6f);  // never past infinity
        assertEquals(FocusSearch.PREWIND_D, 0.5f, 0f);
    }

    @Test
    public void onlyATargetAboveInfinityNeedsOne() {
        assertTrue(FocusSearch.needsPrewind(8f));
        assertTrue(FocusSearch.needsPrewind(0.3f));
        assertFalse(FocusSearch.needsPrewind(0f));  // nothing lies below infinity
    }

    @Test
    public void sweepsRunFarToNear() {
        float[] s = FocusSearch.steps(6f, 10f, 9);
        for (int i = 1; i < s.length; i++) assertTrue(s[i] > s[i - 1]);
    }
}
