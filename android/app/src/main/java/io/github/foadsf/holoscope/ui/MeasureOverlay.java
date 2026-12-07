package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.os.SystemClock;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.RelativeSizeSpan;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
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
    /**
     * Where the end points start, in normalised buffer coordinates: off the image's middle in both directions, so in
     * any orientation neither handle sits on the screen's centre column, where the vertical focus drag starts (a drag
     * that starts on a handle moves the handle, not the focus).
     */
    static final float[] START_A = {0.35f, 0.65f}, START_B = {0.65f, 0.65f};
    /** End points in normalised buffer coordinates. */
    private final float[] pa = START_A.clone(), pb = START_B.clone();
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
        readoutMargin = lp.topMargin;
        addView(readout, lp);

        // G-UX-18: the calibration panel, opened from a chip; every decision is the host's (G-SCALE-4)
        openCal = new Chip(c, c.getString(R.string.cal_open), false);
        openCal.setOnClickListener(v -> showPanel(true));
        openCal.setVisibility(GONE);
        LayoutParams olp = new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        olp.bottomMargin = Style.dp(c, 16);
        addView(openCal, olp);
        panel = new LinearLayout(c);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(Style.rounded(c, Style.SURFACE_HI, 20));
        int pp = Style.dp(c, 12);
        panel.setPadding(pp, pp, pp, pp);
        panel.setOnTouchListener((v, e) -> {  // taps on the panel do not reach the preview
            if (e.getActionMasked() == MotionEvent.ACTION_UP) v.performClick();
            return true;
        });
        TextView title = new TextView(c);
        Style.text(title, Style.TEXT_TITLE_SP, Style.ACCENT);
        title.setText(R.string.cal_title);
        panel.addView(title, wrap());
        LinearLayout lengthRow = new LinearLayout(c);
        lengthRow.setOrientation(LinearLayout.HORIZONTAL);
        lengthRow.setGravity(Gravity.CENTER_VERTICAL);
        lengthRow.addView(stepper(c, R.string.cal_down5, R.string.cal_down5_desc, -5));
        lengthRow.addView(stepper(c, R.string.cal_down1, R.string.cal_down1_desc, -1));
        lengthText = new TextView(c);
        Style.text(lengthText, Style.TEXT_TITLE_SP, Style.TEXT);
        int lp2 = Style.dp(c, 8);
        lengthText.setPadding(lp2, 0, lp2, 0);
        lengthRow.addView(lengthText, wrap());
        lengthRow.addView(stepper(c, R.string.cal_up1, R.string.cal_up1_desc, 1));
        lengthRow.addView(stepper(c, R.string.cal_up5, R.string.cal_up5_desc, 5));
        panel.addView(lengthRow, wrap());
        status = new TextView(c);
        Style.text(status, Style.TEXT_LABEL_SP, Style.TEXT);
        status.setMinLines(2);  // the live px and the drags so far, one line each
        panel.addView(status, wrap());
        WrapLayout actions = new WrapLayout(c, Style.dp(c, 8));
        add = new Chip(c, c.getString(R.string.cal_add), false);
        add.setOnClickListener(v -> editDrags(true));
        Chip undo = new Chip(c, c.getString(R.string.cal_undo), false);
        undo.setOnClickListener(v -> editDrags(false));
        Chip check = new Chip(c, c.getString(R.string.cal_check), false);
        check.setOnClickListener(v -> runCalibration(false));
        Chip save = new Chip(c, c.getString(R.string.cal_save), false);
        save.setOnClickListener(v -> runCalibration(true));
        Chip cancel = new Chip(c, c.getString(R.string.cal_cancel), false);
        cancel.setOnClickListener(v -> showPanel(false));
        for (Chip ch : new Chip[]{add, undo, check, save, cancel}) actions.addView(ch);
        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT,
                LayoutParams.WRAP_CONTENT);
        alp.topMargin = Style.dp(c, 4);
        panel.addView(actions, alp);
        // The how-to, or the last check's outcome in its place. Three lines either way, so the panel keeps its height
        // from one drag to the next and the image area above it does not move (G-UX-18 run 3: it moved on every
        // "Add drag"). Never cut: a longer outcome takes another line.
        message = new TextView(c);
        Style.text(message, Style.TEXT_LABEL_SP, Style.TEXT_DIM);
        message.setMinLines(3);
        message.setText(R.string.cal_help);
        panel.addView(message, wrap());
        // The panel is not part of the image area: the screen docks it in place of the mode strip and the shutter row,
        // so it covers neither the ruler nor the readouts (G-UX-18 run 1 put it under the top readouts).
        model.howTo = c.getString(R.string.measure_how_to);
    }

    /** Where the screen puts the calibration panel while it is open (the bottom dock). */
    interface PanelDock {
        void dock(View panel, boolean open);
    }

    private PanelDock panelDock;

    void setPanelDock(PanelDock d) {
        panelDock = d;
    }

    boolean isPanelOpen() {
        return panel.getParent() != null;
    }

    /** Closes the panel (and gives the dock back) when the Measure mode is left. */
    void closePanel() {
        if (panel.getParent() != null) showPanel(false);
    }

    // ---------------------------------------------------------------- calibration panel (G-UX-18)

    private final Chip openCal, add;
    private final LinearLayout panel;
    private final TextView message, lengthText, status;
    private final CalDrags drags = new CalDrags();
    private CalibrationHost host;
    private double livePx = Double.NaN;

    /** Text boxes as wide as their text, so the G-UX-7 contrast measure sees the glyphs, not the panel. */
    private static LinearLayout.LayoutParams wrap() {
        return new LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT);
    }

    private Chip stepper(Context c, int label, int desc, int deltaMm) {
        Chip s = new Chip(c, c.getString(label), false);
        s.setDescName(c.getString(desc));
        s.setOnClickListener(v -> {
            drags.step(deltaMm);
            refreshPanel();
        });
        return s;
    }

    void setCalibrationHost(CalibrationHost h) {
        host = h;
        if (h == null) showPanel(false);
        openCal.setVisibility(h != null && panel.getParent() == null ? VISIBLE : GONE);
    }

    private void showPanel(boolean on) {
        if (on && (host == null || panelDock == null)) return;
        if (!on) {
            drags.clear();
            showMessage(null);
        }
        if (panelDock != null) panelDock.dock(panel, on);
        openCal.setVisibility(!on && host != null ? VISIBLE : GONE);
        refreshPanel();
        place();
        if (on) logGeo();
    }

    /**
     * G-UX-18's capture places the end points from this: the screen point of buffer (0,0), (1,0) and (0,1). Logged
     * when the panel opens and again whenever the image area changes under it (the docked panel shrinks the area).
     */
    private void logGeo() {
        if (geo == null) return;
        int[] at = new int[2];
        getLocationOnScreen(at);
        float[] o = geo.toView(0, 0), ex = geo.toView(1, 0), ey = geo.toView(0, 1);
        Log.i("holoscope.ui", String.format(Locale.US, "measure geo o=%.2f,%.2f ex=%.2f,%.2f ey=%.2f,%.2f",
                at[0] + o[0], at[1] + o[1], at[0] + ex[0], at[1] + ex[1], at[0] + ey[0], at[1] + ey[1]));
    }

    /** Adds the current segment with the length set, or drops the last drag; an earlier outcome no longer applies. */
    private void editDrags(boolean addOne) {
        if (addOne) drags.add(pa, pb, livePx, host == null ? Double.NaN : host.focusD());
        else drags.undo();
        showMessage(null);
        refreshPanel();
    }

    private void runCalibration(boolean save) {
        if (host == null) return;
        CalibrationHost.Outcome o = host.calibrate(drags.segments(), drags.lengthsMm(), drags.focusesD(), save);
        showMessage(o.text);
        message.announceForAccessibility(o.text);
    }

    /** The last check's outcome, or the how-to when there is none (null). */
    private void showMessage(String outcome) {
        message.setText(outcome != null ? outcome : getContext().getString(R.string.cal_help));
        message.setTextColor(outcome != null ? Style.TEXT : Style.TEXT_DIM);
    }

    /** The drag's live px, the length being set and the drags so far; "Add drag" is greyed under the size rule. */
    private void refreshPanel() {
        if (panel.getParent() == null) return;
        Context c = getContext();
        livePx = host == null ? Double.NaN : host.segmentPx(pa[0], pa[1], pb[0], pb[1]);
        String len = c.getString(R.string.cal_length, drags.lengthMm);
        if (!len.contentEquals(lengthText.getText())) {
            lengthText.setText(len);
            lengthText.setContentDescription(c.getString(R.string.cal_length_desc, drags.lengthMm));
        }
        StringBuilder s = new StringBuilder(Double.isNaN(livePx) ? c.getString(R.string.cal_px_none)
                : c.getString(R.string.cal_px, Math.round(livePx)));
        s.append('\n');
        if (drags.count() == 0) {
            s.append(c.getString(R.string.cal_none));
        } else {
            StringBuilder l = new StringBuilder();
            for (int i = 0; i < drags.count(); i++) l.append(i == 0 ? "" : ", ").append(drags.lengthAt(i));
            s.append(c.getString(R.string.cal_drags, l.append(" mm")));
        }
        if (!s.toString().contentEquals(status.getText())) status.setText(s);
        boolean ok = host != null && !Double.isNaN(livePx) && host.longEnough(livePx);
        if (add.isEnabled() != ok) add.setEnabled(ok);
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
        model.bufW = g == null ? 0 : g.bufW;
        model.bufH = g == null ? 0 : g.bufH;
        place();
        if (panel.getParent() != null) post(this::logGeo);  // after the layout, so the screen offset is current
        update(true);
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
        refreshPanel();
    }

    /**
     * What the readout says, decided apart from the view so it can be tested: the formatted length when the engine
     * gives one, else (G-SCALE-0: no physical length unless the scale is calibrated) the segment in preview pixels,
     * the engine's reason and how to calibrate (G-UX-19). A refresh keeps a length that moved by less than
     * {@link #STEADY}; a change between a reason and a length always shows.
     */
    static final class Readout {
        String text = "";
        /** The result on screen, or null when the readout shows a reason or nothing. */
        MeasureEngine.Result shown;
        /** Preview buffer size in px, for the pixel length; 0 until the overlay knows it. */
        int bufW, bufH;
        /** One line on how to calibrate, shown with a refusal; null for none. */
        String howTo;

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
                    t = refusal(why, a, b);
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

        /** "312 px", the engine's reason as it gives it, and the how-to line: the first and last only when known. */
        String refusal(String why, float[] a, float[] b) {
            StringBuilder s = new StringBuilder();
            double px = pixelLength(a, b, bufW, bufH);
            if (!Double.isNaN(px)) s.append(String.format(Locale.US, "%.0f px", px)).append('\n');
            s.append(why);
            if (howTo != null) s.append('\n').append(howTo);
            return s.toString();
        }
    }

    /**
     * Length of a-b (normalised over the preview buffer) in preview buffer px: a pixel count, which needs no scale.
     * NaN while the buffer size is unknown.
     */
    static double pixelLength(float[] a, float[] b, int bufW, int bufH) {
        if (bufW <= 0 || bufH <= 0) return Double.NaN;
        return Math.hypot((b[0] - a[0]) * (double) bufW, (b[1] - a[1]) * (double) bufH);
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
        int nl = s.indexOf('\n');
        if (nl < 0) {
            readout.setText(s);
        } else {  // the value at full size, the lines under it (reason, how-to, note) smaller
            SpannableString sp = new SpannableString(s);
            sp.setSpan(new RelativeSizeSpan(0.7f), nl, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            readout.setText(sp);
        }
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
        clearReadout();
    }

    /** Views of the screen the readout must not cover: the top readouts, the pin and the level. */
    private final java.util.List<View> avoid = new java.util.ArrayList<>();

    void avoid(View v) {
        avoid.add(v);
        v.addOnLayoutChangeListener((w, l, t, r, b, ol, ot, or, ob) -> post(this::clearReadout));
    }

    /** The screen's turn for the viewer (clockwise degrees), as the labels use. */
    private int turn;

    /** Turns the readout with the labels and places it again at the viewer's top. */
    void setTurn(int deg) {
        turn = ((deg % 360) + 360) % 360;
        clearReadout();
    }

    /**
     * Puts the readout upright for the viewer at the middle of the viewer's top edge, then moves it toward the viewer's
     * bottom, past every avoided view it would overlap on screen. G-UX-19 run 1: the exposure readout covered its
     * first line, and the level its end. At pins 90 and 270 the unturned readout ran under the turned readouts. Window
     * rectangles, so the readouts' own turns and moves count.
     */
    private void clearReadout() {
        int w = readout.getWidth(), h = readout.getHeight();
        if (w == 0 || getWidth() == 0) return;
        float[] c = readoutCentre(turn, getWidth(), getHeight(), w, h, readoutMargin);
        int[] d = DOWN[turn / 90];
        boolean swap = turn % 180 != 0;
        float bw = swap ? h : w, bh = swap ? w : h;  // the turned readout's box on screen
        int[] at = new int[2];
        getLocationInWindow(at);  // the same frame as getGlobalVisibleRect
        android.graphics.Rect r = new android.graphics.Rect();
        int gap = Style.dp(getContext(), 8);
        for (int pass = 0; pass < 4; pass++) {  // a move can bring it against the next view along
            float l = at[0] + c[0] - bw / 2, t = at[1] + c[1] - bh / 2, rr = l + bw, b = t + bh;
            float move = 0;
            for (View v : avoid) {
                if (!v.isShown() || !v.getGlobalVisibleRect(r)) continue;
                if (!(r.left < rr && l < r.right && r.top < b && t < r.bottom)) continue;
                float need = d[1] > 0 ? r.bottom + gap - t : d[1] < 0 ? b - (r.top - gap)
                        : d[0] > 0 ? r.right + gap - l : rr - (r.left - gap);
                move = Math.max(move, need);
            }
            if (move <= 0) break;
            c[0] += d[0] * move;
            c[1] += d[1] * move;
        }
        readout.setPivotX(w / 2f);
        readout.setPivotY(h / 2f);
        if (readout.getRotation() != turn) readout.setRotation(turn);
        readout.setTranslationX(c[0] - (readout.getLeft() + w / 2f));
        readout.setTranslationY(c[1] - (readout.getTop() + h / 2f));
    }

    /** The viewer's "down" on screen at turns 0, 90, 180 and 270. */
    private static final int[][] DOWN = {{0, 1}, {-1, 0}, {0, -1}, {1, 0}};

    /** Space between the viewer's top edge and the readout before any avoidance (the readout's top margin). */
    private int readoutMargin;

    /**
     * Pure geometry: the centre of a w × h readout turned by {@code turn}, in an overlay of ow × oh, at the middle of
     * the viewer's top edge and {@code margin} below it.
     */
    static float[] readoutCentre(int turn, float ow, float oh, float w, float h, float margin) {
        float a = margin + h / 2;
        switch (turn) {
            case 90:
                return new float[]{ow - a, oh / 2};
            case 180:
                return new float[]{ow / 2, oh - a};
            case 270:
                return new float[]{a, oh / 2};
            default:
                return new float[]{ow / 2, a};
        }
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
                    // G-UX-18's capture reads the end points the app holds after each drag
                    Log.i("holoscope.ui", String.format(Locale.US, "measure a=%.6f,%.6f b=%.6f,%.6f", pa[0], pa[1],
                            pb[0], pb[1]));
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
