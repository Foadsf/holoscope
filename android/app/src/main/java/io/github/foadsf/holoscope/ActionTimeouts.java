package io.github.foadsf.holoscope;

/**
 * Bounds on how long an intent's action may wait, so that every action ends with a report even when the camera never
 * answers (a camera service that died, a device closed under a session). The decisions are pure; MainActivity runs the
 * timers on its UI handler.
 */
final class ActionTimeouts {
    private ActionTimeouts() {
    }

    /** An action that needs the camera and waits for it to open fails after this long (the CI polls for 150 s). */
    static final long CAMERA_WAIT_MS = 30_000;
    /**
     * A running photo or focus search that has not ended after this long fails. A photo's focus search over the
     * lens's whole range (coarse and fine passes, settled samples) took about 50 s on the SM-N950F, so 120 s.
     */
    static final long CAMERA_ACTION_MS = 120_000;
    /** At resume, a camera that has delivered no result for this long since it opened is taken as lost. */
    static final long STALE_FRAME_MS = 1000;

    /** What a timer finds when it fires. */
    enum Tick { DONE, WAIT, FAIL }

    /**
     * The wait for the camera: DONE when the action has started or another intent replaced it; WAIT (start the timer
     * again) while another action runs, since a queued action waits behind it; otherwise FAIL.
     */
    static Tick waitForCamera(boolean stillPending, boolean otherActionRunning) {
        if (!stillPending) return Tick.DONE;
        return otherActionRunning ? Tick.WAIT : Tick.FAIL;
    }

    /** A running camera action: DONE once it has ended (or another run took its place), otherwise FAIL. */
    static Tick running(boolean sameRunStillRunning) {
        return sameRunStillRunning ? Tick.FAIL : Tick.DONE;
    }

    /** Actions that wait on camera callbacks and have no end of their own (a live bench ends on its own timer). */
    static boolean boundedWhileRunning(String action) {
        return "photo".equals(action) || "focus_search".equals(action);
    }

    /** Actions that need no camera (they run at once, whatever the camera does). */
    static boolean needsCamera(String action) {
        return action != null && !"probe".equals(action) && !"selftest".equals(action);
    }

    /**
     * A new intent that needs the camera, arriving while the camera is marked unavailable, starts a fresh attempt to
     * open it, as each intent's resume used to do before the camera stayed open across an intent.
     */
    static boolean retryOnIntent(String action, boolean cameraReady, String unavailable) {
        return needsCamera(action) && !cameraReady && unavailable != null;
    }

    /**
     * At resume: the open camera counts as lost when it has delivered no result for STALE_FRAME_MS. The clock starts at
     * the open (sinceMs is the later of the open and the last result), so a camera just opened is not lost. Nothing is
     * judged while an action runs: a still or burst capture may hold the preview's results back on purpose.
     */
    static boolean lost(boolean live, boolean cameraReady, boolean actionRunning, long nowMs, long sinceMs) {
        return live && cameraReady && !actionRunning && nowMs - sinceMs > STALE_FRAME_MS;
    }

    /** The report's warning for an action that waited too long, with the camera's last error when there was one. */
    static String waitWarning(long waitedMs, String lastCameraError) {
        String w = "camera did not open within " + waitedMs / 1000 + " s";
        return lastCameraError == null ? w : w + ": " + lastCameraError;
    }
}
