package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/** The blur table: the entry nearest the shot's focus, only within 0.5 D, only for its own phone and camera. */
public class PsfTest {
    private static final String TABLE = "{\"entries\":["
            + "{\"model\":\"SM-N950F\",\"camera\":\"0\",\"focus_d\":8.268,\"sigma_px\":2.72,\"source\":\"a\"},"
            + "{\"model\":\"SM-N950F\",\"camera\":\"0\",\"focus_d\":5.0,\"sigma_px\":1.5,\"source\":\"b\"},"
            + "{\"model\":\"SM-N950F\",\"camera\":\"1\",\"focus_d\":8.3,\"sigma_px\":9.0,\"source\":\"c\"},"
            + "{\"model\":\"Other\",\"camera\":\"0\",\"focus_d\":8.4,\"sigma_px\":9.0,\"source\":\"d\"}]}";

    @Test
    public void nearestMeasuredFocusWithinHalfADiopter() {
        assertEquals(2.72, Psf.lookup(TABLE, "SM-N950F", "0", 8.40).sigmaPx, 1e-12);  // the eval shots' focus
        assertEquals(2.72, Psf.lookup(TABLE, "SM-N950F", "0", 8.70).sigmaPx, 1e-12);
        assertEquals(1.5, Psf.lookup(TABLE, "SM-N950F", "0", 5.3).sigmaPx, 1e-12);
        assertNull(Psf.lookup(TABLE, "SM-N950F", "0", 7.0));  // 1.27 D away: not measured, not sharpened
        assertNull(Psf.lookup(TABLE, "SM-N950F", "0", Double.NaN));
    }

    @Test
    public void onlyItsOwnPhoneAndCamera() {
        assertNull(Psf.lookup(TABLE, "SM-G950F", "0", 8.4));
        assertEquals("a", Psf.lookup(TABLE, "SM-N950F", "0", 8.3).source);
        assertNull(Psf.lookup("{not json", "SM-N950F", "0", 8.3));
    }
}