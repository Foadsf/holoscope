package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;

/**
 * The shutter: a white ring around a disc that shrinks while pressed and turns into a spinner arc while a capture
 * runs; a run of known length shows the share done as an arc from the top instead (issue #124). Dimmed (and not
 * clickable) in a mode that cannot capture. A running Stack or Surface shows a stop square, and
 * a tap cancels it (issue #124).
 */
public final class ShutterButton extends View {
    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG), disc = new Paint(Paint.ANTI_ALIAS_FLAG),
            arc = new Paint(Paint.ANTI_ALIAS_FLAG);
    private boolean busy, focusFirst, cancellable;
    private float progress = Float.NaN;
    private final android.graphics.RectF stop = new android.graphics.RectF();

    public ShutterButton(Context c) {
        super(c);
        float d = c.getResources().getDisplayMetrics().density;
        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(4 * d);
        ring.setColor(Style.TEXT);
        disc.setColor(Style.TEXT);
        arc.setStyle(Paint.Style.STROKE);
        arc.setStrokeWidth(4 * d);
        arc.setStrokeCap(Paint.Cap.ROUND);
        arc.setColor(Style.ACCENT);
        setClickable(true);
        setFocusable(true);
        setHapticFeedbackEnabled(true);
        setMinimumWidth(Style.dp(c, Style.SHUTTER_DP));
        setMinimumHeight(Style.dp(c, Style.SHUTTER_DP));
    }

    /**
     * Degrees of the progress arc for the share of a run of known length done (0..1), clockwise from the top; NaN when
     * the length is not known (issue #124).
     */
    static float sweepDeg(float fraction) {
        if (Float.isNaN(fraction)) return Float.NaN;
        return 360f * Math.max(0f, Math.min(1f, fraction));
    }

    /** Start angle of the spinner of a run of unknown length at uptime t, the same speed at any refresh rate. */
    static float spinDeg(long uptimeMs) {
        return ((uptimeMs % 2000) * 0.54f) % 360f;  // 540 degrees a second; 2 s is three whole turns
    }

    /** The share done of a run of known length (0..1), drawn as an arc; NaN: unknown (a spinner while busy). */
    public void setProgress(float fraction) {
        if (Float.compare(progress, fraction) == 0) return;
        progress = fraction;
        invalidate();
    }

    /** A capture is running: show progress and refuse taps. */
    public void setBusy(boolean b) {
        if (busy == b) return;
        busy = b;
        invalidate();
    }

    /** While busy, a tap cancels the capture (issue #124): a stop square replaces the disc and taps go through. */
    public void setCancellable(boolean c) {
        if (cancellable == c) return;
        cancellable = c;
        invalidate();
    }

    /** Photo mode: an amber centre says the shutter searches focus first. */
    public void setFocusFirst(boolean f) {
        if (focusFirst == f) return;
        focusFirst = f;
        invalidate();
    }

    @Override
    public void setEnabled(boolean e) {
        super.setEnabled(e);
        setAlpha(e ? 1f : 0.45f);
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        if (busy && !cancellable) return true;
        boolean r = super.onTouchEvent(e);
        invalidate();
        return r;
    }

    @Override
    protected void onDraw(Canvas c) {
        float cx = getWidth() / 2f, cy = getHeight() / 2f;
        float r = Math.min(cx, cy) - ring.getStrokeWidth();
        c.drawCircle(cx, cy, r, ring);
        float inner = r * (isPressed() ? 0.66f : 0.78f);
        disc.setColor(focusFirst ? Style.ACCENT : Style.TEXT);
        if (busy && cancellable) {  // a stop square: a tap cancels
            float s = inner * 0.55f;
            stop.set(cx - s, cy - s, cx + s, cy + s);
            c.drawRoundRect(stop, s * 0.2f, s * 0.2f, disc);
        } else {
            c.drawCircle(cx, cy, inner, disc);
        }
        float sweep = sweepDeg(progress);
        if (!Float.isNaN(sweep)) {
            c.drawArc(cx - r, cy - r, cx + r, cy + r, -90, sweep, false, arc);  // the share done, from the top
        } else if (busy) {
            c.drawArc(cx - r, cy - r, cx + r, cy + r, spinDeg(android.os.SystemClock.uptimeMillis()), 90, false, arc);
            postInvalidateOnAnimation();
        }
    }
}
