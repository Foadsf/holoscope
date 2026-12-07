package io.github.foadsf.holoscope;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.view.View;

/**
 * A bubble level for the phone over the specimen: the bubble sits where gravity's tilt points in the preview, and turns
 * green within 1 degree. The scale stays right at any tilt (the object-plane model undoes it), but a level phone keeps
 * the whole field in focus and the magnification uniform.
 * <p>
 * The level is a guide for the person holding the phone. Its text holds a shown value within ±0.1° so the digit does not
 * flicker ({@link #shownTilt}). Nothing measures from it: scale and lengths take tilt from the accelerometer through the
 * plane model, never from this view.
 */
final class LevelView extends View implements io.github.foadsf.holoscope.ui.MicroscopeScreen.Turnable {
    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG), bubble = new Paint(Paint.ANTI_ALIAS_FLAG),
            text = new Paint(Paint.ANTI_ALIAS_FLAG), pill = new Paint(Paint.ANTI_ALIAS_FLAG),
            halo = new Paint(Paint.ANTI_ALIAS_FLAG), bubbleHalo = new Paint(Paint.ANTI_ALIAS_FLAG);
    private float bx, by, tilt = Float.NaN;
    private int turn;
    /** The text shown and the state of the last log line, so a draw allocates nothing when they hold (issue #123). */
    private String label = "";
    private float labelFor = Float.NaN;
    private final int[] at = new int[2], logged = new int[6];
    /** The tilt as shown, to 0.1°; it moves only when the tilt leaves ±0.1° of it, so the last digit does not flicker. */
    private float shown = Float.NaN;
    private final android.graphics.Matrix m = new android.graphics.Matrix();
    private final android.graphics.RectF tr = new android.graphics.RectF();

    /** The bubble stays in screen axes (it shows the phone's tilt); only the text turns to the viewer (G-UX-15). */
    @Override
    public void setTurn(int deg) {
        int t = ((deg % 360) + 360) % 360;
        if (t == turn) return;
        turn = t;
        invalidate();
    }

    LevelView(Context c) {
        super(c);
        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(3f);
        ring.setColor(io.github.foadsf.holoscope.ui.Style.OVERLAY_LINE);
        text.setColor(Color.WHITE);
        text.setTextSize(30f);
        text.setShadowLayer(3f, 0, 0, Color.BLACK);
        pill.setColor(io.github.foadsf.holoscope.ui.Style.SURFACE);
    }

    /** Gravity in screen axes (x right, y down) as a unit vector's horizontal part, and the tilt in degrees. */
    void set(double sx, double sy, double tiltDeg) {
        bx = (float) sx;
        by = (float) sy;
        tilt = (float) tiltDeg;
        invalidate();
    }

    /** The 0.1° value to show for a new tilt, given the one shown now (NaN when none). */
    static float shownTilt(float shown, float tilt) {
        if (Float.isNaN(tilt)) return shown;
        if (!Float.isNaN(shown) && Math.abs(tilt - shown) < 0.1f) return shown;
        return Math.round(tilt * 10f) / 10f;
    }

    @Override
    protected void onDraw(Canvas c) {
        if (Float.isNaN(tilt)) return;
        float r = Math.min(getWidth(), getHeight()) * 0.5f - 6f;
        float cx = getWidth() * 0.5f, cy = getHeight() * 0.5f;
        // on a dark halo, so the ring and the bubble read over a white card too (issue #123)
        float d0 = getResources().getDisplayMetrics().density, hr = io.github.foadsf.holoscope.ui.Style.HALO_DP * d0;
        io.github.foadsf.holoscope.ui.Style.haloFor(ring, halo, d0, 1f);
        c.drawCircle(cx, cy, r, halo);
        c.drawCircle(cx, cy, r * 0.1f, halo);
        c.drawCircle(cx, cy, r, ring);
        c.drawCircle(cx, cy, r * 0.1f, ring);  // 1 degree (the rim is 10 degrees)
        float k = r / (float) Math.sin(Math.toRadians(10));  // 10 degrees reaches the rim
        float px = cx + Math.max(-r, Math.min(r, bx * k)), py = cy + Math.max(-r, Math.min(r, by * k));
        bubble.setColor(tilt <= 1f ? io.github.foadsf.holoscope.ui.Style.LEVEL_OK
                : tilt <= 5f ? io.github.foadsf.holoscope.ui.Style.LEVEL_NEAR : io.github.foadsf.holoscope.ui.Style.LEVEL_OFF);
        io.github.foadsf.holoscope.ui.Style.haloFor(bubble, bubbleHalo, d0, 1f);
        c.drawCircle(px, py, r * 0.15f + hr, bubbleHalo);
        c.drawCircle(px, py, r * 0.15f, bubble);
        shown = shownTilt(shown, tilt);
        if (Float.compare(shown, labelFor) != 0) {
            labelFor = shown;
            label = String.format(java.util.Locale.US, "%.1f°", shown);
        }
        String s = label;
        // the square turns onto itself about its centre, so the text keeps the viewer's bottom-left corner
        m.reset();
        m.postRotate(turn, cx, cy);
        float d = getResources().getDisplayMetrics().density, pad = 4 * d;
        float x = 2f + pad, base = getHeight() - 2f - pad - text.descent();
        tr.set(2f, base - text.getTextSize() - pad, x + text.measureText(s) + pad, getHeight() - 2f);
        c.save();
        c.concat(m);
        // on a dark pill like the other readouts, so it reads over any part of the scene (G-UX-3)
        c.drawRoundRect(tr, 8 * d, 8 * d, pill);
        c.drawText(s, x, base, text);
        c.restore();
        getLocationOnScreen(at);
        // every change of what is shown (rare: the text holds still within ±0.1°), so a capture knows the text on screen;
        // the text rectangle follows from the text, the turn and the size, so those decide
        int sh = Float.floatToIntBits(shown);
        if (sh == logged[0] && turn == logged[1] && at[0] == logged[2] && at[1] == logged[3] && getWidth() == logged[4]
                && getHeight() == logged[5]) return;
        logged[0] = sh;
        logged[1] = turn;
        logged[2] = at[0];
        logged[3] = at[1];
        logged[4] = getWidth();
        logged[5] = getHeight();
        m.mapRect(tr);
        android.util.Log.i("holoscope.ui", String.format(java.util.Locale.US,
                "level turn=%d text=%s text_rect=%.0f,%.0f,%.0f,%.0f view=%d,%d,%d,%d",
                turn, s, at[0] + tr.left, at[1] + tr.top, at[0] + tr.right, at[1] + tr.bottom,
                at[0], at[1], at[0] + getWidth(), at[1] + getHeight()));
    }
}
