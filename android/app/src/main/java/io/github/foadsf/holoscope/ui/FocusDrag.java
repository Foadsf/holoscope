package io.github.foadsf.holoscope.ui;

/**
 * The focus drag on the live image, in the viewer's frame (issue #127). The layout stays portrait and only the labels
 * turn (G-UX-12), so at a turn of 90 or 270° the viewer's up and down run along the screen's horizontal. Turns are
 * clockwise, as {@link MicroscopeScreen#setTurn}.
 */
final class FocusDrag {
    private FocusDrag() {
    }

    /** The viewer's right and down as screen unit vectors, per quarter turn (as MicroscopeScreen.viewerPoint). */
    private static final int[][] RIGHT = {{1, 0}, {0, 1}, {-1, 0}, {0, -1}}, DOWN = {{0, 1}, {-1, 0}, {0, -1}, {1, 0}};

    private static int k(int turn) {
        return ((turn / 90) % 4 + 4) % 4;
    }

    /** Whether a move by (ox, oy) screen px from the gesture's start reads as an up-or-down drag for the viewer. */
    static boolean starts(int turn, float ox, float oy) {
        int q = k(turn);
        float vx = ox * RIGHT[q][0] + oy * RIGHT[q][1], vy = ox * DOWN[q][0] + oy * DOWN[q][1];
        return Math.abs(vy) >= 3 * Math.abs(vx);
    }

    /**
     * The focus change for one scroll step, as a fraction of the focus range (+ = nearer, the viewer's up): (distX,
     * distY) as GestureDetector gives it (previous minus current) on a w × h layer. A drag over the viewer's full
     * height sweeps half the range.
     */
    static float delta(int turn, float distX, float distY, float w, float h) {
        int q = k(turn);
        float vy = distX * DOWN[q][0] + distY * DOWN[q][1];
        return vy / ((q % 2 == 0 ? h : w) * 2f);
    }

    /** The viewer's x of the right edge of the screen rectangle (l, t, r, b) on a w × h layer. */
    static float viewerRight(int turn, float w, float h, float l, float t, float r, float b) {
        switch (k(turn)) {
            case 1:
                return b;
            case 2:
                return w - l;
            case 3:
                return h - t;
            default:
                return r;
        }
    }
}
