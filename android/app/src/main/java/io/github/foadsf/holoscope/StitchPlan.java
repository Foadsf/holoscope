package io.github.foadsf.holoscope;

/**
 * Stitch mode's guidance, pure logic: a grid of tile positions around the starting view, visited in a spiral, each
 * step (1 − overlap) of a frame; the view's position comes from tracking the live frames (StitchTracker). A tile is
 * taken once the view is within TOL of the next position and has held still for STEADY_FRAMES frames.
 */
final class StitchPlan {
    /** How close to a target the view must be, as a share of the frame. */
    static final double TOL = 0.08;
    /** Live frames the view must hold still (each moving at most STILL_PX analysis pixels) before a tile. */
    static final int STEADY_FRAMES = 4;
    static final double STILL_PX = 1.5;

    final int cols, rows;
    final double overlap;
    /** Targets in cells relative to the start, (cx, cy), x to the right and y down in the analysis frame. */
    final int[][] cells;

    StitchPlan(int cols, int rows, double overlap) {
        this.cols = Math.max(1, cols);
        this.rows = Math.max(1, rows);
        this.overlap = Math.max(0.05, Math.min(0.9, overlap));
        this.cells = spiral(this.cols, this.rows);
    }

    /**
     * The grid's cells relative to its centre, in a spiral outwards from it (right, down, left, up, …), so the user
     * starts where they are and each move is one step. Even sizes put the start one cell left of and above the
     * middle.
     */
    static int[][] spiral(int cols, int rows) {
        int c0 = -(cols - 1) / 2, r0 = -(rows - 1) / 2, c1 = c0 + cols - 1, r1 = r0 + rows - 1;
        int[][] out = new int[cols * rows][];
        int n = 0, x = 0, y = 0;
        out[n++] = new int[]{0, 0};
        int[][] dirs = {{1, 0}, {0, 1}, {-1, 0}, {0, -1}};
        int d = 0, len = 1;
        while (n < cols * rows) {
            for (int rep = 0; rep < 2 && n < cols * rows; rep++) {
                for (int s = 0; s < len && n < cols * rows; s++) {
                    x += dirs[d][0];
                    y += dirs[d][1];
                    if (x >= c0 && x <= c1 && y >= r0 && y <= r1) out[n++] = new int[]{x, y};
                }
                d = (d + 1) % 4;
            }
            len++;
            if (len > 2 * Math.max(cols, rows) + 2) break;
        }
        return out;
    }

    int count() {
        return cells.length;
    }

    /** Target k's view position, analysis pixels relative to the start, for a frame of fw × fh. */
    double[] target(int k, int fw, int fh) {
        double step = 1 - overlap;
        return new double[]{cells[k][0] * step * fw, cells[k][1] * step * fh};
    }

    /** Whether the view at (x, y) is on target k: within TOL of a frame in each direction. */
    boolean onTarget(int k, double x, double y, int fw, int fh) {
        double[] t = target(k, fw, fh);
        return Math.abs(x - t[0]) <= TOL * fw && Math.abs(y - t[1]) <= TOL * fh;
    }

    /** Whether a tile should be taken now: the next tile k is on target and the view has held still long enough. */
    boolean shouldTake(int k, double x, double y, int steadyFrames, int fw, int fh) {
        return k < count() && steadyFrames >= STEADY_FRAMES && onTarget(k, x, y, fw, fh);
    }
}
