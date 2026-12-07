package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/**
 * Stitch mode's guide over the live image: the tiles already taken, shaded where they lie relative to the current
 * view; the next tile's frame as an outline to bring onto the picture; and a small map of the grid (taken, next, and
 * where the view is now). Positions are in live-frame (analysis) pixels from where the session started; the image
 * geometry turns them to the screen.
 */
public final class StitchOverlay extends View {
    /** What to draw; the activity replaces it as the view moves. */
    public static final class State {
        public final int fw, fh;
        public final double x, y;
        /** Each tile's view position {x, y}, live-frame pixels from the start, and its grid cell {cx, cy}. */
        public final double[][] targets;
        public final int[][] cells;
        public final boolean[] taken;
        public final int next;
        public final boolean lost;

        public State(int fw, int fh, double x, double y, double[][] targets, int[][] cells, boolean[] taken, int next,
                     boolean lost) {
            this.fw = fw;
            this.fh = fh;
            this.x = x;
            this.y = y;
            this.targets = targets;
            this.cells = cells;
            this.taken = taken;
            this.next = next;
            this.lost = lost;
        }
    }

    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG), line = new Paint(Paint.ANTI_ALIAS_FLAG),
            halo = new Paint(Paint.ANTI_ALIAS_FLAG);
    /** Scratch rectangles, so a draw allocates nothing (issue #123). */
    private final RectF scratch = new RectF();
    private ImageGeometry geo;
    private State state;

    public StitchOverlay(Context c) {
        super(c);
        fill.setStyle(Paint.Style.FILL);
        line.setStyle(Paint.Style.STROKE);
    }

    public void setGeometry(ImageGeometry g) {
        geo = g;
        invalidate();
    }

    public void setState(State s) {
        state = s;
        setVisibility(s == null ? GONE : VISIBLE);
        invalidate();
    }

    /** A frame at view position (tx, ty) as a screen rectangle, seen from the current view, into out. */
    private RectF frameOnScreen(double tx, double ty, RectF out) {
        float u0 = (float) ((tx - state.x) / state.fw), v0 = (float) ((ty - state.y) / state.fh);
        float[] a = geo.toView(u0, v0), b = geo.toView(u0 + 1, v0 + 1);
        out.set(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1]));
        return out;
    }

    @Override
    protected void onDraw(Canvas cv) {
        if (geo == null || state == null) return;
        float dp = getResources().getDisplayMetrics().density;
        cv.save();
        cv.clipRect(geo.left, geo.top, geo.left + geo.width, geo.top + geo.height);
        // tiles taken: shaded, so the uncovered parts show
        fill.setColor(0x3328C76F);
        for (int k = 0; k < state.targets.length; k++) {
            if (state.taken[k]) cv.drawRect(frameOnScreen(state.targets[k][0], state.targets[k][1], scratch), fill);
        }
        // the next tile: the frame to bring onto the picture
        if (state.next < state.targets.length) {
            RectF r = frameOnScreen(state.targets[state.next][0], state.targets[state.next][1], scratch);
            // on a dark halo, so the frame reads over a white image too (issue #123)
            line.setStrokeWidth(3 * dp);
            line.setColor(state.lost ? Style.STITCH_LOST : Style.STITCH_NEXT);
            Style.haloFor(line, halo, dp, 1f);
            cv.drawRect(r, halo);
            cv.drawRect(r, line);
            line.setStrokeWidth(1.5f * dp);
            Style.haloFor(line, halo, dp, 1f);
            float cx = r.centerX(), cy = r.centerY(), s = 14 * dp;
            cv.drawLine(cx - s, cy, cx + s, cy, halo);
            cv.drawLine(cx, cy - s, cx, cy + s, halo);
            cv.drawLine(cx - s, cy, cx + s, cy, line);
            cv.drawLine(cx, cy - s, cx, cy + s, line);
        }
        cv.restore();
        drawMap(cv, dp);
    }

    /** The grid in the image's bottom-left corner, turned like the picture. */
    private void drawMap(Canvas cv, float dp) {
        float cell = 16 * dp, gap = 3 * dp;
        float[] c0 = ImageGeometry.bufferToDisplay(0.5f, 0.5f, geo.rotation);
        float[] ex = ImageGeometry.bufferToDisplay(0.75f, 0.5f, geo.rotation);
        float[] ey = ImageGeometry.bufferToDisplay(0.5f, 0.75f, geo.rotation);
        // screen direction of one grid step along the frame's x and y
        float xx = Math.signum(ex[0] - c0[0]), xy = Math.signum(ex[1] - c0[1]);
        float yx = Math.signum(ey[0] - c0[0]), yy = Math.signum(ey[1] - c0[1]);
        int span = 0;
        for (int[] c : state.cells) span = Math.max(span, Math.max(Math.abs(c[0]), Math.abs(c[1])));
        float half = (span + 0.5f) * (cell + gap);
        float mx = geo.left + 12 * dp + half, my = geo.top + geo.height - 12 * dp - half;
        fill.setColor(0x99000000);
        scratch.set(mx - half - gap, my - half - gap, mx + half + gap, my + half + gap);
        cv.drawRoundRect(scratch, 6 * dp, 6 * dp, fill);
        line.setStrokeWidth(2 * dp);
        for (int k = 0; k < state.cells.length; k++) {
            int[] c = state.cells[k];
            float px = mx + (c[0] * xx + c[1] * yx) * (cell + gap), py = my + (c[0] * xy + c[1] * yy) * (cell + gap);
            RectF r = scratch;
            r.set(px - cell / 2, py - cell / 2, px + cell / 2, py + cell / 2);
            if (state.taken[k]) {
                fill.setColor(0xCC28C76F);
                cv.drawRect(r, fill);
            } else {
                line.setColor(k == state.next ? Style.STITCH_NEXT : 0x66FFFFFF);
                cv.drawRect(r, line);
            }
        }
        // where the view is now, in grid steps
        if (state.targets.length > 1) {
            double sx = 0, sy = 0;
            for (int k = 0; k < state.targets.length; k++) {
                if (state.cells[k][0] != 0) sx = state.targets[k][0] / state.cells[k][0];
                if (state.cells[k][1] != 0) sy = state.targets[k][1] / state.cells[k][1];
            }
            float gx = (float) (sx != 0 ? state.x / sx : 0), gy = (float) (sy != 0 ? state.y / sy : 0);
            float px = mx + (gx * xx + gy * yx) * (cell + gap), py = my + (gx * xy + gy * yy) * (cell + gap);
            fill.setColor(state.lost ? Style.STITCH_LOST : 0xFFFFFFFF);
            cv.drawCircle(px, py, 4 * dp, fill);
        }
    }
}
