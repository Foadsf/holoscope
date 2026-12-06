package io.github.foadsf.holoscope;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

import io.github.foadsf.holoscope.ui.MicroscopeScreen;
import io.github.foadsf.holoscope.ui.Style;

/**
 * Scale bar over the live view: a "nice" length (1, 2 or 5 × 10^k µm) about a fifth of the picture's width, drawn
 * from the object pixel size and how many screen pixels one preview pixel covers. "≈" marks an uncalibrated scale.
 * Drawn bottom-left inside the view's padding (the screen pads it clear of the controls) on a dark pill, so it reads on
 * a white card as well as on a dark sample. Its content description carries the length for TalkBack.
 */
final class ScaleBarView extends View implements MicroscopeScreen.Turnable {
    private final Paint bar = new Paint(Paint.ANTI_ALIAS_FLAG), text = new Paint(Paint.ANTI_ALIAS_FLAG),
            pill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private double umPerScreenPx = Double.NaN;
    private boolean approximate = true;
    private float imageLongPx = Float.NaN;
    private String lastLog = "";
    private int turn;
    private final Matrix toScreen = new Matrix();
    private final RectF onScreen = new RectF();
    private final int[] at = new int[2];

    /** Draws the pill at the viewer's bottom-left, reading upright for the viewer (G-UX-15). */
    @Override
    public void setTurn(int deg) {
        int t = ((deg % 360) + 360) % 360;
        if (t == turn) return;
        turn = t;
        describe();
        invalidate();
    }

    ScaleBarView(Context c) {
        super(c);
        float d = getResources().getDisplayMetrics().density;
        bar.setColor(Style.TEXT);
        bar.setStrokeWidth(4 * d);
        bar.setStrokeCap(Paint.Cap.BUTT);
        pill.setColor(Style.SURFACE);
        text.setColor(Style.TEXT);
        text.setTextSize(Style.TEXT_SCALE_SP * getResources().getDisplayMetrics().scaledDensity);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
    }

    /** imageLongPx: the displayed image's long side on screen, for the G-UX-9 log line only. */
    void set(double umPerScreenPx, boolean approximate, float imageLongPx) {
        if (umPerScreenPx == this.umPerScreenPx && approximate == this.approximate && imageLongPx == this.imageLongPx)
            return;
        this.umPerScreenPx = umPerScreenPx;
        this.approximate = approximate;
        this.imageLongPx = imageLongPx;
        post(this::describe);
        postInvalidate();
    }

    @Override
    protected void onLayout(boolean changed, int left, int top, int right, int bottom) {
        super.onLayout(changed, left, top, right, bottom);
        describe();  // the bar's length depends on the size and the padding
    }

    /** The length for TalkBack, set when what decides it changes, never while drawing (issue #123). */
    private void describe() {
        String lbl = label();
        CharSequence now = getContentDescription();
        if (lbl == null) {
            if (now != null) setContentDescription(null);
            return;
        }
        String desc = "Scale bar " + lbl;
        if (!desc.contentEquals(now == null ? "" : now)) setContentDescription(desc);
    }

    private String label() {
        if (Double.isNaN(umPerScreenPx) || umPerScreenPx <= 0) return null;
        double um = ScaleModel.niceBarUm(availableWidth() * 0.2 * umPerScreenPx);
        return (approximate ? "≈ " : "") + ScaleModel.format(um);
    }

    /** Padding in the viewer's frame: [left, top, right, bottom] as the viewer sees them. */
    private int[] viewerPadding() {
        int[] scr = {getPaddingTop(), getPaddingRight(), getPaddingBottom(), getPaddingLeft()};  // clockwise from top
        int k = turn / 90;
        return new int[]{scr[(3 + k) % 4], scr[k % 4], scr[(1 + k) % 4], scr[(2 + k) % 4]};
    }

    private int availableWidth() {
        int[] p = viewerPadding();
        float vw = MicroscopeScreen.viewerSize(turn, getWidth(), getHeight())[0];
        return Math.max(1, Math.round(vw) - p[0] - p[2]);
    }

    @Override
    protected void onDraw(Canvas c) {
        String lbl = label();
        if (lbl == null) return;
        double um = ScaleModel.niceBarUm(availableWidth() * 0.2 * umPerScreenPx);
        float len = (float) (um / umPerScreenPx);
        float d = getResources().getDisplayMetrics().density;
        int[] vp = viewerPadding();
        float vh = MicroscopeScreen.viewerSize(turn, getWidth(), getHeight())[1];
        float[] o = MicroscopeScreen.viewerPoint(turn, 0, 0, getWidth(), getHeight(), 0, 0);
        toScreen.reset();
        toScreen.postRotate(turn);
        toScreen.postTranslate(o[0], o[1]);
        c.save();
        c.concat(toScreen);
        float pad = 10 * d, x0 = vp[0] + 12 * d + pad, yBar = vh - vp[3] - 12 * d - pad;
        float tw = text.measureText(lbl), th = text.getTextSize();
        float yText = yBar - 8 * d;
        r.set(x0 - pad, yText - th - pad * 0.5f, x0 + Math.max(len, tw) + pad, yBar + bar.getStrokeWidth() + pad);
        c.drawRoundRect(r, 12 * d, 12 * d, pill);
        c.drawLine(x0, yBar, x0 + len, yBar, bar);
        // end ticks
        c.drawLine(x0, yBar - 5 * d, x0, yBar + 2 * d, bar);
        c.drawLine(x0 + len, yBar - 5 * d, x0 + len, yBar + 2 * d, bar);
        c.drawText(lbl, x0, yText, text);
        c.restore();
        toScreen.mapRect(onScreen, r);
        getLocationOnScreen(at);
        // G-UX-9: what was drawn, once per visible change (bar px rounded), so a judge can check the field of view.
        String log = String.format(java.util.Locale.US, "scale_bar um=%.1f px=%.0f image_long_px=%.0f view=%dx%d"
                        + " turn=%d view_at=%d,%d pill=%.0f,%.0f,%.0f,%.0f",
                um, len, imageLongPx, getWidth(), getHeight(), turn, at[0], at[1],
                at[0] + onScreen.left, at[1] + onScreen.top, at[0] + onScreen.right, at[1] + onScreen.bottom);
        if (!log.equals(lastLog)) {
            lastLog = log;
            android.util.Log.i("holoscope.ui", log);
        }
    }
}
