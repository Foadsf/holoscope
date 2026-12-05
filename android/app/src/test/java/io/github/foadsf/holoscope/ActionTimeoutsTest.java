package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** Every intent's action ends with a report when the camera never answers (PR #52, API 21 emulator run 47488727319). */
public class ActionTimeoutsTest {
    @Test
    public void aWaitingActionFailsUnlessItStartedOrQueuesBehindAnother() {
        assertEquals(ActionTimeouts.Tick.FAIL, ActionTimeouts.waitForCamera(true, false));
        assertEquals(ActionTimeouts.Tick.WAIT, ActionTimeouts.waitForCamera(true, true));
        assertEquals(ActionTimeouts.Tick.DONE, ActionTimeouts.waitForCamera(false, false));
        assertEquals(ActionTimeouts.Tick.DONE, ActionTimeouts.waitForCamera(false, true));
        assertTrue("within the CI's 150 s poll", ActionTimeouts.CAMERA_WAIT_MS < 150_000);
        assertTrue(ActionTimeouts.CAMERA_ACTION_MS < 150_000);
    }

    @Test
    public void aRunningPhotoOrSearchIsBoundedAndABenchIsNot() {
        assertEquals(ActionTimeouts.Tick.FAIL, ActionTimeouts.running(true));
        assertEquals(ActionTimeouts.Tick.DONE, ActionTimeouts.running(false));
        assertTrue(ActionTimeouts.boundedWhileRunning("photo"));
        assertTrue(ActionTimeouts.boundedWhileRunning("focus_search"));
        assertTrue(ActionTimeouts.boundedWhileRunning("focus_check"));
        assertFalse("a live bench ends on its own timer", ActionTimeouts.boundedWhileRunning("live_bench"));
    }

    @Test
    public void anIntentRetriesTheCameraOnlyWhenItIsMarkedUnavailable() {
        // the run's lv21: camera not ready and marked unavailable, so a fresh open, which ends in a report
        assertTrue(ActionTimeouts.retryOnIntent("live_bench", false, "no camera could stream: ..."));
        assertFalse("ready: run at once", ActionTimeouts.retryOnIntent("live_bench", true, null));
        assertFalse("still opening: the open in progress answers", ActionTimeouts.retryOnIntent("photo", false, null));
        assertFalse("needs no camera", ActionTimeouts.retryOnIntent("probe", false, "no camera"));
        assertFalse(ActionTimeouts.retryOnIntent(null, false, "no camera"));
    }

    @Test
    public void aCameraJustOpenedIsNotLost() {
        // the run's st21: opened at 35.0 s, no result yet at the resume 0.29 s later; the old check took it as lost
        assertFalse(ActionTimeouts.lost(true, true, false, 35_287, 35_000));
        assertTrue(ActionTimeouts.lost(true, true, false, 36_100, 35_000));
        assertFalse("an action may hold results back", ActionTimeouts.lost(true, true, true, 99_000, 35_000));
        assertFalse("not ready: an open is in progress", ActionTimeouts.lost(true, false, false, 99_000, 35_000));
        assertFalse("stopped", ActionTimeouts.lost(false, true, false, 99_000, 35_000));
    }

    @Test
    public void theWarningCarriesTheCamerasLastError() {
        assertEquals("camera did not open within 30 s", ActionTimeouts.waitWarning(30_000, null));
        // the CI's classifier looks for the service's own words in a failed report
        assertTrue(ActionTimeouts.waitWarning(30_000, "camera 0: Camera service is currently unavailable")
                .endsWith("Camera service is currently unavailable"));
    }
}
