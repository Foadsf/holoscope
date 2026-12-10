package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertSame;

import org.junit.Test;

import java.util.List;

/** AN-2: malformed intent list extras (ev, isos, factors, groups) must not crash the activity. */
public class CaptureActionsTest {
    private static final double[] DFLT = {50, 100};

    @Test
    public void wellFormedListsParse() {
        assertArrayEquals(new double[]{2, -1.5, 0}, CaptureActions.parseList("2,-1.5, 0", DFLT), 0);
        assertArrayEquals(new double[]{50}, CaptureActions.parseList("50", DFLT), 0);
    }

    @Test
    public void malformedListsFallBackToTheDefault() {
        assertSame(DFLT, CaptureActions.parseList("2,xx", DFLT));   // was: NumberFormatException on the UI thread
        assertSame(DFLT, CaptureActions.parseList("xx", DFLT));
        assertSame(DFLT, CaptureActions.parseList("", DFLT));
        assertSame(DFLT, CaptureActions.parseList(null, DFLT));
    }

    @Test
    public void wellFormedGroupsParse() {
        List<int[]> g = RawBurst.parseGroups("0-7,8-15");
        assertEquals(2, g.size());
        assertArrayEquals(new int[]{0, 1, 2, 3, 4, 5, 6, 7}, g.get(0));
        assertArrayEquals(new int[]{8, 9, 10, 11, 12, 13, 14, 15}, g.get(1));
        assertArrayEquals(new int[]{3}, RawBurst.parseGroups("3").get(0));  // a single frame is a range of one
    }

    @Test
    public void malformedGroupsAreNullNotAnException() {
        assertNull(RawBurst.parseGroups("0-x"));    // was: NumberFormatException
        assertNull(RawBurst.parseGroups("8-3"));    // was: NegativeArraySizeException
        assertNull(RawBurst.parseGroups("0-7-9"));  // an extra "-" is not a range
        assertNull(RawBurst.parseGroups("-3"));
        assertNull(RawBurst.parseGroups("3-"));
        assertNull(RawBurst.parseGroups(""));
    }
}
