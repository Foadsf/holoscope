package io.github.foadsf.holoscope;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * After a Surface shot the app opens the result screen only when the phone is unlocked. The main screen shows over the
 * lock screen, but the result screen does not (a capture must not show over it). Opened on a locked phone, it hid the
 * app behind the lock screen, closed the camera, and left a later intent without a report (2026-12-06 diagnosis hold).
 */
public class SurfaceResultTest {
    @Test
    public void opensOnlyWithAMapAndUnlocked() {
        assertTrue(SurfaceMode.opensResult(true, false));
        assertFalse(SurfaceMode.opensResult(true, true));  // locked: stay on the main screen, say where the map is
        assertFalse(SurfaceMode.opensResult(false, false));  // no map: nothing to open
        assertFalse(SurfaceMode.opensResult(false, true));
    }
}
