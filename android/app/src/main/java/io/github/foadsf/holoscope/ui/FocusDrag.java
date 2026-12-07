package io.github.foadsf.holoscope.ui;

/** The focus drag on the live image, as {@link GestureLayer} does it today: along the screen's vertical. */
final class FocusDrag {
    private FocusDrag() {
    }

    /** Whether a move by (ox, oy) screen px from the gesture's start reads as an up-or-down drag. */
    static boolean starts(int turn, float ox, float oy) {
        return Math.abs(oy) >= 3 * Math.abs(ox);
    }

    /**
     * The focus change for one scroll step, as a fraction of the focus range (+ = nearer): (distX, distY) as
     * GestureDetector gives it (previous minus current) on a w × h layer. A full-height drag sweeps half the range.
     */
    static float delta(int turn, float distX, float distY, float w, float h) {
        return distY / (h * 2f);
    }
}
