package io.github.foadsf.holoscope;

/**
 * Fine focus steps (issue #126). A calibrated scale holds only within FOCUS_MATCH_D (0.02 D) of a calibrated focus
 * setting; the Focus slider's 1000 steps over the lens's range make that window a few pixels wide. The sheet's
 * nudge buttons step the focus by STEP_D, half that window, so every setting in it can be reached by taps.
 */
final class FocusNudge {
    static final double STEP_D = 0.01;

    private FocusNudge() {
    }

    /** The focus after one nudge (sign +1 nearer, -1 farther) from current, inside 0..minFocusD, to 0.001 D. */
    static float next(float current, int sign, float minFocusD) {
        double v = Math.max(0, Math.min(minFocusD, current + Integer.signum(sign) * STEP_D));
        return (float) (Math.round(v * 1000) / 1000.0);
    }
}