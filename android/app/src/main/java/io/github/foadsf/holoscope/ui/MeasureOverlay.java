package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.TextView;

import java.util.Locale;

import io.github.foadsf.holoscope.R;

/**
 * The Measure mode's UI shell: two draggable end points over the live image, the line between them, and a readout.
 * Lengths come only from a {@link MeasureEngine}; without one the overlay stays hidden and the mode shows its
 * "not yet" card instead.
 */
final class MeasureOverlay extends FrameLayout {
    private final Handle a, b;
    private final TextView readout;
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG), halo = new Paint(Paint.ANTI_ALIAS_FLAG);
    private MeasureEngine engine;
    private ImageGeometry geo;
    /** End points in normalised buffer coordinates. */
    private final float[] pa = {0.4f, 0.5f}, pb = {0.6f, 0.5f};
    private long lastMeasure;

    MeasureOverlay(Context c) {
        super(c);
        setWillNotDraw(false);
        float d = c.getResources().getDisplayMetrics().density;
        line.setColor(Style.ACCENT);
        line.setStrokeWidth(2 * d);
        halo.setColor(0xAA000000);
        halo.setStrokeWidth(5 * d);
        a = new Handle(c, pa, c.getString(R.string.measure_handle_a));
        b = new Handle(c, pb, c.getString(R.string.measure_handle_b));
        int s = Style.dp(c, 56);
        addView(a, new LayoutParams(s, s));
        addView(b, new LayoutParams(s, s));
        readout = new TextView(c);
        Style.text(readout, Style.TEXT_TITLE_SP, Style.TEXT);
        readout.setBackground(Style.rounded(c, Style.SURFACE, Style.CORNER_DP));
        int p = Style.dp(c, 10);
        readout.setPadding(2 * p, p, 2 * p, p);
        LayoutParams lp = new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        lp.topMargin = Style.dp(c, 64);
        addView(readout, lp);
    }

    void setEngine(MeasureEngine e) {
        engine = e;
        update(true);
        startRefresh();
    }

    boolean hasEngine() {
        return engine != null;
    }

    void setGeometry(ImageGeometry g) {
        geo = g;
        place();
    }

    private void place() {
        if (geo == null) return;
        for (Handle h : new Handle[]{a, b}) {
            float[] v = geo.toView(h.p[0], h.p[1]);
            h.setX(v[0] - h.getWidth() / 2f);
            h.setY(v[1] - h.getHeight() / 2f);
        }
        invalidate();
    }

    /**
     * Re-queries the engine every {@link #REFRESH_MS} while the overlay is shown, so an untouched segment follows
     * focus, zoom and tilt, and a scale that becomes valid after the overlay was set up shows without a drag.
     */
    static final long REFRESH_MS = 250;
    private final Runnable refresh = new Runnable() {
        @Override
        public void run() {
            if (!isShown()) return;
            update(false);
            postDelayed(this, REFRESH_MS);
        }
    };

    private void startRefresh() {
        removeCallbacks(refresh);
        if (engine != null && isShown()) postDelayed(refresh, REFRESH_MS);
    }

    @Override
    protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        startRefresh();
    }

    @Override
    protected void onDetachedFromWindow() {
        removeCallbacks(refresh);
        super.onDetachedFromWindow();
    }

    @Override
    protected void onVisibilityChanged(View changed, int visibility) {
        super.onVisibilityChanged(changed, visibility);
        if (isShown()) update(true);
        startRefresh();
    }

    private final Readout model = new Readout();

    private void update(boolean force) {
        long now = SystemClock.uptimeMillis();
        if (engine != null && !force && now - lastMeasure < 100) return;
        lastMeasure = now;
        if (model.next(engine, pa, pb, force)) show(model.text);
    }

    /**
     * What the readout says, decided apart from the view so it can be tested: the engine's refusal reason whenever it
     * gives one (G-SCALE-0: no number unless the scale is calibrated), else the formatted length. A refresh keeps a
     * length that moved by less than {@link #STEADY}; a change between a reason and a length always shows.
     */
    static final class Readout {
        String text = "";
        /** The result on screen, or null when the readout shows a reason or nothing. */
        MeasureEngine.Result shown;

        /** Queries e for the segment a-b; true when the text changed. */
        boolean next(MeasureEngine e, float[] a, float[] b, boolean force) {
            String t;
            if (e == null) {
                shown = null;
                t = "";
            } else {
                String why = e.unavailableReason();
                if (why != null) {
                    shown = null;
                    t = why;
                } else {
                    MeasureEngine.Result r = e.measureSegment(a[0], a[1], b[0], b[1]);
                    if (!force && steady(shown, r)) return false;
                    shown = r;
                    t = format(r);
                }
            }
            if (t.equals(text)) return false;
            text = t;
            return true;
        }
    }
    /** A refresh changes the readout only past this relative change, so frame-to-frame jitter does not churn it. */
    static final double STEADY = 0.005;

    /** True when r would show the same kind of value as s and its length moved by less than {@link #STEADY}. */
    static boolean steady(MeasureEngine.Result s, MeasureEngine.Result r) {
        if (s == null || r == null || s.calibrated != r.calibrated) return false;
        if (s.note == null ? r.note != null : !s.note.equals(r.note)) return false;
        if (Double.isNaN(s.lengthUm) || Double.isNaN(r.lengthUm)) return Double.isNaN(s.lengthUm) && Double.isNaN(r.lengthUm);
        return Math.abs(r.lengthUm - s.lengthUm) <= STEADY * Math.abs(s.lengthUm);
    }

    /** Sets the readout only when it changes, so the 4 Hz refresh does not relayout or re-announce it. */
    private void show(String s) {
        if (s.contentEquals(readout.getText())) return;
        readout.setText(s);
        readout.setContentDescription(s.isEmpty() ? null : getContext().getString(R.string.measure_readout_desc, s));
    }

    static String format(MeasureEngine.Result r) {
        if (r == null) return "—";
        // No length (e.g. the end points lie on different surfaces): the engine's note says why.
        if (Double.isNaN(r.lengthUm)) return r.note != null ? r.note : "—";
        String v = r.lengthUm >= 1000 ? String.format(Locale.US, "%.3f mm", r.lengthUm / 1000)
                : String.format(Locale.US, "%.1f µm", r.lengthUm);
        String s;
        if (!r.calibrated) s = "≈ " + v;
        else if (!Double.isNaN(r.uncertaintyUm)) s = v + (r.lengthUm >= 1000
                ? String.format(Locale.US, " ± %.3f", r.uncertaintyUm / 1000)
                : String.format(Locale.US, " ± %.1f", r.uncertaintyUm));
        else s = v;
        return r.note == null ? s : s + "\n" + r.note;
    }

    @Override
    protected void onLayout(boolean changed, int l, int t, int r, int b) {
        super.onLayout(changed, l, t, r, b);
        place();
    }

    @Override
    protected void onDraw(Canvas c) {
        if (geo == null) return;
        float ax = a.getX() + a.getWidth() / 2f, ay = a.getY() + a.getHeight() / 2f;
        float bx = b.getX() + b.getWidth() / 2f, by = b.getY() + b.getHeight() / 2f;
        c.drawLine(ax, ay, bx, by, halo);
        c.drawLine(ax, ay, bx, by, line);
    }

    /** A 56 dp draggable end point with a crosshair at its centre. */
    private final class Handle extends View {
        final float[] p;
        private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG), shade = new Paint(Paint.ANTI_ALIAS_FLAG);
        private float dx, dy;

        Handle(Context c, float[] p, String desc) {
            super(c);
            this.p = p;
            float d = c.getResources().getDisplayMetrics().density;
            ring.setStyle(Paint.Style.STROKE);
            ring.setStrokeWidth(2 * d);
            ring.setColor(Style.ACCENT);
            shade.setStyle(Paint.Style.STROKE);
            shade.setStrokeWidth(4 * d);
            shade.setColor(0xAA000000);
            setContentDescription(desc);
            setClickable(true);
        }

        @Override
        protected void onDraw(Canvas c) {
            float cx = getWidth() / 2f, cy = getHeight() / 2f, r = cx * 0.55f;
            c.drawCircle(cx, cy, r, shade);
            c.drawCircle(cx, cy, r, ring);
            c.drawLine(cx - r * 0.5f, cy, cx + r * 0.5f, cy, ring);
            c.drawLine(cx, cy - r * 0.5f, cx, cy + r * 0.5f, ring);
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    dx = getX() - e.getRawX();
                    dy = getY() - e.getRawY();
                    return true;
                case MotionEvent.ACTION_MOVE:
                    if (geo == null) return true;
                    float x = e.getRawX() + dx + getWidth() / 2f, y = e.getRawY() + dy + getHeight() / 2f;
                    float[] q = geo.toBuffer(x, y);
                    p[0] = q[0];
                    p[1] = q[1];
                    place();
                    update(false);
                    return true;
                case MotionEvent.ACTION_UP:
                    update(true);
                    performClick();
                    return true;
                default:
                    return true;
            }
        }

        @Override
        public boolean performClick() {
            return super.performClick();
        }
    }
}
