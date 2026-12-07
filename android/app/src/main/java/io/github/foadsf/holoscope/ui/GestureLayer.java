package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.SystemClock;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.View;

/**
 * Touch over the live image: pinch to zoom, tap to run a focus search, drag up or down to move the focus, double tap
 * to toggle 1× / 2× zoom. Draws the focus reticle and, while dragging, a focus gauge. It is not itself clickable, so
 * it never shadows the controls above it.
 */
final class GestureLayer extends View implements MicroscopeScreen.Turnable {
    interface Listener {
        void onTap(float x, float y);

        void onPinch(float scaleFactor);

        void onDragFocus(float deltaFraction);

        void onDoubleTap();

        void onGestureEnd();
    }

    private final Listener l;
    private final ScaleGestureDetector scale;
    private final GestureDetector gestures;
    private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG), fill = new Paint(Paint.ANTI_ALIAS_FLAG),
            text = new Paint(Paint.ANTI_ALIAS_FLAG), halo = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private ImageGeometry geo;
    private boolean scaling, dragging, focusEnabled = true;
    /** The viewer's turn, clockwise degrees (MicroscopeScreen.setTurn). */
    private int turn;
    /** Reticle state: the scored centre box, shown after a tap or a focus lock. */
    private long reticleUntil;
    private boolean reticleLocked;
    private float tapX = -1, tapY = -1;
    private long tapAt;
    /** Focus gauge while dragging: 0 = infinity, 1 = closest. */
    private float gaugeFraction = Float.NaN;
    private String gaugeText = "";
    private final float d;

    GestureLayer(Context c, Listener l) {
        super(c);
        this.l = l;
        d = c.getResources().getDisplayMetrics().density;
        stroke.setStyle(Paint.Style.STROKE);
        stroke.setStrokeWidth(2.5f * d);
        stroke.setStrokeCap(Paint.Cap.ROUND);
        text.setColor(Style.TEXT);
        text.setTextSize(Style.TEXT_READOUT_SP * c.getResources().getDisplayMetrics().scaledDensity);
        text.setShadowLayer(3 * d, 0, 0, 0xFF000000);
        scale = new ScaleGestureDetector(c, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override
            public boolean onScaleBegin(ScaleGestureDetector s) {
                scaling = true;
                return true;
            }

            @Override
            public boolean onScale(ScaleGestureDetector s) {
                GestureLayer.this.l.onPinch(s.getScaleFactor());
                return true;
            }
        });
        gestures = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
            @Override
            public boolean onDown(MotionEvent e) {
                return true;
            }

            @Override
            public boolean onSingleTapConfirmed(MotionEvent e) {
                if (geo != null && !geo.contains(e.getX(), e.getY())) return false;
                tapX = e.getX();
                tapY = e.getY();
                tapAt = SystemClock.uptimeMillis();
                GestureLayer.this.l.onTap(e.getX(), e.getY());
                invalidate();
                return true;
            }

            @Override
            public boolean onDoubleTap(MotionEvent e) {
                GestureLayer.this.l.onDoubleTap();
                return true;
            }

            @Override
            public boolean onScroll(MotionEvent a, MotionEvent b, float dx, float dy) {
                if (a == null || scaling || b.getPointerCount() > 1 || !focusEnabled) return false;
                if (!dragging && !FocusDrag.starts(turn, b.getX() - a.getX(), b.getY() - a.getY())) return false;
                dragging = true;
                // A full-height drag sweeps half of the focus range: fine control near the subject.
                GestureLayer.this.l.onDragFocus(FocusDrag.delta(turn, dx, dy, getWidth(), getHeight()));
                return true;
            }
        });
        gestures.setIsLongpressEnabled(false);
        setContentDescription(c.getString(io.github.foadsf.holoscope.R.string.drag_focus_hint));
    }

    void setGeometry(ImageGeometry g) {
        geo = g;
        invalidate();
    }

    /** Drags and the focus gauge follow the viewer's up and down (issue #127). */
    @Override
    public void setTurn(int deg) {
        turn = ((deg % 360) + 360) % 360;
        invalidate();
    }

    /** Manual focus available: drag-to-focus works. */
    void setFocusEnabled(boolean e) {
        focusEnabled = e;
    }

    /** Show the scored centre box; locked = focus has settled (amber, solid). */
    void showReticle(boolean locked, long ms) {
        reticleLocked = locked;
        reticleUntil = SystemClock.uptimeMillis() + ms;
        invalidate();
    }

    void showGauge(float fraction, String label) {
        gaugeFraction = fraction;
        gaugeText = label;
        if (dragging) invalidate();
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        scale.onTouchEvent(e);
        gestures.onTouchEvent(e);
        int a = e.getActionMasked();
        if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) {
            if (scaling || dragging) l.onGestureEnd();
            scaling = false;
            dragging = false;
            invalidate();
        }
        return true;
    }

    @Override
    protected void onDraw(Canvas c) {
        long now = SystemClock.uptimeMillis();
        if (geo != null && now < reticleUntil) {
            // The focus score covers the centre quarter of the image (3/8..5/8 on each axis).
            float cx = geo.left + geo.width / 2, cy = geo.top + geo.height / 2;
            float hw = geo.width / 8, hh = geo.height / 8, k = Math.min(hw, hh) / 3;
            stroke.setColor(reticleLocked ? Style.ACCENT : Style.TEXT);
            r.set(cx - hw, cy - hh, cx + hw, cy + hh);
            // corner brackets, on a dark halo so they read over a white image too (issue #123)
            Style.haloFor(stroke, halo, d, 1f);
            brackets(c, k, halo);
            brackets(c, k, stroke);
            postInvalidateDelayed(Math.max(16, reticleUntil - now));
        }
        if (tapX >= 0 && now - tapAt < 400) {
            float t = (now - tapAt) / 400f;
            stroke.setColor(Style.TEXT);
            stroke.setAlpha((int) (255 * (1 - t)));
            Style.haloFor(stroke, halo, d, 1 - t);
            c.drawCircle(tapX, tapY, (18 + 22 * t) * d, halo);
            c.drawCircle(tapX, tapY, (18 + 22 * t) * d, stroke);
            stroke.setAlpha(255);
            postInvalidateOnAnimation();
        }
        if (dragging && !Float.isNaN(gaugeFraction)) {
            // Vertical gauge on the viewer's right edge of the image: top = closest focus, bottom = infinity. Drawn in
            // the viewer's frame, so its text reads upright at any turn (issue #127).
            int w = getWidth(), h = getHeight();
            boolean across = turn % 180 != 0;
            c.save();
            c.translate(turn == 90 || turn == 180 ? w : 0, turn == 180 || turn == 270 ? h : 0);
            c.rotate(turn);
            float vh = across ? w : h;
            float x = (geo != null ? FocusDrag.viewerRight(turn, w, h, geo.left, geo.top, geo.left + geo.width,
                    geo.top + geo.height) : (across ? h : w)) - 28 * d;
            float y0 = vh * 0.2f, y1 = vh * 0.7f;
            stroke.setColor(Style.OVERLAY_LINE);
            Style.haloFor(stroke, halo, d, 1f);
            c.drawLine(x, y0, x, y1, halo);
            c.drawLine(x, y0, x, y1, stroke);
            float y = y1 - (y1 - y0) * gaugeFraction;
            fill.setColor(Style.ACCENT);
            Style.haloFor(fill, halo, d, 1f);
            c.drawCircle(x, y, (7 + Style.HALO_DP) * d, halo);
            c.drawCircle(x, y, 7 * d, fill);
            text.setTextAlign(Paint.Align.RIGHT);
            c.drawText(gaugeText, x - 14 * d, y + 5 * d, text);
            c.restore();
        }
    }

    /** The scored box's four corner brackets, arm length k, in paint p. */
    private void brackets(Canvas c, float k, Paint p) {
        c.drawLine(r.left, r.top, r.left + k, r.top, p);
        c.drawLine(r.left, r.top, r.left, r.top + k, p);
        c.drawLine(r.right, r.top, r.right - k, r.top, p);
        c.drawLine(r.right, r.top, r.right, r.top + k, p);
        c.drawLine(r.left, r.bottom, r.left + k, r.bottom, p);
        c.drawLine(r.left, r.bottom, r.left, r.bottom - k, p);
        c.drawLine(r.right, r.bottom, r.right - k, r.bottom, p);
        c.drawLine(r.right, r.bottom, r.right, r.bottom - k, p);
    }
}
