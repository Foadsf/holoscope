package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Outline;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewOutlineProvider;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import io.github.foadsf.holoscope.R;

/**
 * The microscope screen: live image full-bleed, readouts on top, and the controls in the thumb zone. In portrait the
 * mode strip and the shutter row sit at the bottom and the settings sheet opens above them; in landscape the shutter
 * column stands at the right edge with the vertical mode strip beside it and the sheet as a side panel. Pure view
 * code: every action goes to a {@link Listener} (the activity), every value comes in through a setter.
 */
public final class MicroscopeScreen extends FrameLayout {
    /** Everything the user can do; implemented by the activity, which owns the camera. */
    public interface Listener {
        void onShutter(Mode mode);

        void onModeChanged(Mode mode);

        void onFocusFraction(float f);

        /** One fine focus step: +1 nearer, -1 farther (issue #126). */
        void onFocusNudge(int sign);

        void onExposureFraction(float f);

        void onIsoFraction(float f);

        void onZoomFraction(float f);

        void onToggleAf();

        void onToggleAe();

        void onToggleLight();

        void onTogglePeaking();

        void onToggleZebra();

        void onFindFocus();

        /** Tap on the image, in normalised preview-buffer coordinates. */
        void onTapFocus(float bx, float by);

        void onPinchZoom(float scaleFactor);

        /** Drag on the image; positive = towards the closest focus, as a fraction of the focus range. */
        void onDragFocus(float deltaFraction);

        void onDoubleTapZoom();

        void onOpenGallery();

        /** The orientation pin control: Auto → 0 → 90 → 180 → 270 → Auto. */
        void onCycleOrientation();
    }

    private final Listener l;
    private final GestureLayer gestures;
    private final MeasureOverlay measure;
    private final StitchOverlay stitch;
    private final LinearLayout top;
    private final WrapLayout readouts;
    private final TextView umPerPx, focusDist, expIso, status, notYetTitle, notYetBody;
    private final ShakeMeterView shake;
    private final LinearLayout notYet;
    /** G-UX-16: what the scale means, by tier, and how to calibrate; shown once by itself, then from the readout. */
    private final LinearLayout scaleCard;
    private final TextView scaleLine;
    private ScaleHelp.State scaleState = ScaleHelp.State.UNKNOWN;
    private String scaleReason;
    private boolean scaleCardAuto;
    private final ModeStrip modes;
    private final ShutterButton shutter;
    private final ImageView gallery;
    private final ImageView settings;
    private final ControlSheet sheet;
    private final LinearLayout dock;
    /** Holds the open sheet over the image area at turns other than 0 ({@link #placeSheet}). */
    private final FrameLayout sheetHost;
    private final LinearLayout controls;
    /** Docked strip + shutter row: portrait height (6 + 56 + 112 dp) and landscape width (96 + 112 dp). */
    private static final int DOCK_BOTTOM_DP = 174, DOCK_SIDE_DP = 208;
    private View scaleBar, preview, corner;
    private final Chip rotate;
    private int cornerDp;
    private boolean landscape, sheetOpen, busy, cameraReady, cancellable;
    private ImageGeometry geo;
    private int bufW, bufH, rotation;
    private int turn;
    private final Runnable hideStatus;
    /** Stack mode settings (StackPlan), kept across launches. */
    private int stackSlices;
    private float stackSpanD;
    private int photoFormat;
    /** The format's preference key: a new key when the default changed to RAW (PSF-SHARP), so the old choice of the
     *  previous default does not carry over. */
    private static final String FORMAT_KEY = "format_v2";
    /** RAW's photo is sharpened against the measured lens blur (the format row's Sharpen chip). */
    private boolean sharpen = true;
    private boolean rawAvailable;

    public MicroscopeScreen(Context c, Listener listener) {
        super(c);
        l = listener;
        setBackgroundColor(Style.BG);
        gestures = new GestureLayer(c, new GestureLayer.Listener() {
            @Override
            public void onTap(float x, float y) {
                if (geo == null) return;
                float[] b = geo.toBuffer(x, y);
                l.onTapFocus(b[0], b[1]);
            }

            @Override
            public void onPinch(float s) {
                l.onPinchZoom(s);
            }

            @Override
            public void onDragFocus(float d) {
                l.onDragFocus(d);
            }

            @Override
            public void onDoubleTap() {
                l.onDoubleTapZoom();
            }

            @Override
            public void onGestureEnd() {
            }
        });
        addView(gestures, imageAreaParams());
        gestures.addOnLayoutChangeListener((v, a, b, cc, d, e, f, g, h) -> {
            if (cc - a != g - e || d - b != h - f) updateGeometry();
        });
        measure = new MeasureOverlay(c);
        measure.setPanelDock(this::dockPanel);
        measure.setVisibility(GONE);
        addView(measure, imageAreaParams());
        stitch = new StitchOverlay(c);
        stitch.setVisibility(GONE);
        addView(stitch, imageAreaParams());

        // ---- readouts and status (top start): wrap on narrow screens, a column in landscape
        top = new LinearLayout(c);
        top.setOrientation(LinearLayout.VERTICAL);
        readouts = new WrapLayout(c, Style.dp(c, 6));
        umPerPx = readout(c);
        focusDist = readout(c);
        expIso = readout(c);
        shake = new ShakeMeterView(c);
        shake.setBackground(Style.rounded(c, Style.SURFACE, Style.CORNER_DP));
        int ph = Style.dp(c, 10), pv = Style.dp(c, 6);
        shake.setPadding(ph, pv, ph, pv);
        shake.setMinimumHeight(Style.dp(c, 30));
        for (View v : new View[]{umPerPx, shake, focusDist, expIso}) readouts.addView(v);
        // the scale readout opens the scale card: a 48 dp target with an info mark (G-UX-1, G-UX-16)
        umPerPx.setMinHeight(Style.dp(c, Style.TOUCH_DP));
        umPerPx.setGravity(Gravity.CENTER_VERTICAL);
        umPerPx.setCompoundDrawablesRelativeWithIntrinsicBounds(0, 0, R.drawable.ic_info, 0);
        umPerPx.setCompoundDrawablePadding(Style.dp(c, 6));
        umPerPx.setBackground(Style.pressable(c, Style.SURFACE, Style.CORNER_DP));
        umPerPx.setOnClickListener(v -> showScaleCard(true));
        top.addView(readouts, new LinearLayout.LayoutParams(-1, -2));
        status = new TextView(c);
        Style.text(status, Style.TEXT_CAPTION_SP, Style.TEXT);
        status.setBackground(Style.rounded(c, Style.SURFACE, Style.CORNER_DP));
        status.setPadding(ph, pv, ph, pv);
        status.setMaxLines(3);
        status.setVisibility(GONE);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-2, -2);
        slp.topMargin = Style.dp(c, 6);
        top.addView(status, slp);
        addView(top);
        hideStatus = () -> status.setVisibility(GONE);

        // ---- orientation pin (top end of the image area): amber badge when pinned
        rotate = new Chip(c, c.getString(R.string.orient_auto), false);
        rotate.setMinimumWidth(Style.dp(c, Style.TOUCH_DP));
        rotate.setPadding(Style.dp(c, 8), 0, Style.dp(c, 8), 0);
        rotate.setOnClickListener(v -> l.onCycleOrientation());
        setOrientationPin(OrientationFollower.AUTO);
        addView(rotate, rotateParams());
        // the Measure readout keeps clear of the top readouts, the status line and the pin (G-UX-19)
        for (View v : new View[]{umPerPx, shake, focusDist, expIso, status, rotate}) measure.avoid(v);

        // ---- "not yet" card for modes that are not built
        notYet = new LinearLayout(c);
        notYet.setOrientation(LinearLayout.VERTICAL);
        notYet.setBackground(Style.rounded(c, Style.SURFACE, 20));
        int p = Style.dp(c, 18);
        notYet.setPadding(p, p, p, p);
        notYetTitle = new TextView(c);
        Style.text(notYetTitle, Style.TEXT_TITLE_SP, Style.ACCENT);
        notYetBody = new TextView(c);
        Style.text(notYetBody, Style.TEXT_LABEL_SP, Style.TEXT);
        notYetBody.setLineSpacing(0, 1.2f);
        notYet.addView(notYetTitle);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-2, -2);
        blp.topMargin = Style.dp(c, 6);
        notYet.addView(notYetBody, blp);
        notYet.setVisibility(GONE);
        LayoutParams nlp = new LayoutParams(Style.dp(c, 300), -2, Gravity.CENTER);
        addView(notYet, nlp);

        scaleCard = new LinearLayout(c);
        scaleCard.setOrientation(LinearLayout.VERTICAL);
        scaleCard.setBackground(Style.rounded(c, Style.SURFACE_HI, 20));
        scaleCard.setPadding(p, p, p, p);
        // taps on the card do not reach the preview (tap to focus), and the card is no clickable node of its own
        scaleCard.setOnTouchListener((v, e) -> {
            if (e.getActionMasked() == MotionEvent.ACTION_UP) v.performClick();
            return true;
        });
        TextView st = new TextView(c);
        Style.text(st, Style.TEXT_TITLE_SP, Style.ACCENT);
        st.setText(R.string.scale_help_title);
        scaleCard.addView(st, new LinearLayout.LayoutParams(-2, -2));  // the title's box is its text
        scaleLine = new TextView(c);
        Style.text(scaleLine, Style.TEXT_LABEL_SP, Style.TEXT);
        scaleLine.setLineSpacing(0, 1.2f);
        scaleCard.addView(scaleLine, blpOf(c, 8));
        TextView how = new TextView(c);
        Style.text(how, Style.TEXT_LABEL_SP, Style.TEXT_DIM);
        how.setLineSpacing(0, 1.2f);
        how.setText(R.string.scale_help_how);
        scaleCard.addView(how, blpOf(c, 10));
        Chip ok = new Chip(c, c.getString(R.string.scale_help_ok), false);
        ok.setOnClickListener(v -> {
            scaleHelpPrefs().edit().putBoolean("scale_help_seen", true).apply();
            scaleCard.setVisibility(GONE);
        });
        LinearLayout.LayoutParams olp = new LinearLayout.LayoutParams(-2, Style.dp(c, Style.TOUCH_DP));
        olp.topMargin = Style.dp(c, 12);
        olp.gravity = Gravity.END;
        scaleCard.addView(ok, olp);
        scaleCard.setVisibility(GONE);
        addView(scaleCard, new LayoutParams(Style.dp(c, 320), -2, Gravity.CENTER));

        // ---- dock: sheet + mode strip + shutter row
        android.content.SharedPreferences sp = stackPrefs();
        stackSlices = StackPlan.clampSlices(sp.getInt("slices", StackPlan.DEFAULT_SLICES));
        stackSpanD = StackPlan.clampSpan(sp.getFloat("span_d", StackPlan.DEFAULT_SPAN_D));
        sheet = new ControlSheet(c, l, new ControlSheet.StackListener() {
            @Override
            public void onStackSlices(float f) {
                stackSlices = StackPlan.slices(f);
                stackPrefs().edit().putInt("slices", stackSlices).apply();
                sheet.showStack(true, stackSlices, stackSpanD);
            }

            @Override
            public void onStackRange(float f) {
                stackSpanD = StackPlan.spanD(f);
                stackPrefs().edit().putFloat("span_d", stackSpanD).apply();
                sheet.showStack(true, stackSlices, stackSpanD);
            }
        }, f -> {
            if (f == PhotoFormat.TOGGLE_SHARPEN) {
                sharpen = !sharpen;
                getContext().getSharedPreferences("photo", Context.MODE_PRIVATE).edit().putBoolean("sharpen", sharpen).apply();
                updateModeUi();
                return;
            }
            if (f != PhotoFormat.PHOTO && !rawAvailable) {
                setStatus(getContext().getString(R.string.raw_unavailable), true);
                return;
            }
            photoFormat = PhotoFormat.clamp(f);
            getContext().getSharedPreferences("photo", Context.MODE_PRIVATE).edit().putInt(FORMAT_KEY, photoFormat).apply();
            updateModeUi();
        });
        photoFormat = PhotoFormat.clamp(getContext().getSharedPreferences("photo", Context.MODE_PRIVATE).getInt(FORMAT_KEY,
                PhotoFormat.DEFAULT));
        sharpen = getContext().getSharedPreferences("photo", Context.MODE_PRIVATE).getBoolean("sharpen", true);
        sheet.setVisibility(GONE);
        modes = new ModeStrip(c, m -> {
            updateModeUi();
            l.onModeChanged(m);
        });
        shutter = new ShutterButton(c);
        shutter.setOnClickListener(v -> {
            Haptics.capture(v);
            l.onShutter(modes.selected());
        });
        gallery = new ImageView(c);
        gallery.setScaleType(ImageView.ScaleType.CENTER);
        gallery.setImageResource(R.drawable.ic_gallery);
        gallery.setBackground(Style.pressable(c, Style.SURFACE_HI, 28));
        gallery.setClipToOutline(true);
        gallery.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View v, Outline o) {
                o.setOval(0, 0, v.getWidth(), v.getHeight());
            }
        });
        gallery.setOnClickListener(v -> l.onOpenGallery());
        gallery.setContentDescription(c.getString(R.string.gallery_empty_desc));
        settings = new ImageView(c);
        settings.setScaleType(ImageView.ScaleType.CENTER);
        settings.setImageResource(R.drawable.ic_tune);
        settings.setBackground(Style.pressable(c, Style.SURFACE_HI, 28));
        settings.setClickable(true);
        settings.setFocusable(true);
        settings.setOnClickListener(v -> setSheetOpen(!sheetOpen));
        controls = new LinearLayout(c);
        controls.setGravity(Gravity.CENTER);
        dock = new LinearLayout(c);
        dock.setBackgroundColor(Style.SURFACE);
        sheetHost = new FrameLayout(c);
        addView(sheetHost, imageAreaParams());
        addView(dock);
        setSheetOpen(false);
        layoutFor(false);
        updateModeUi();
        OnLayoutChangeListener reanchor = (v, a, b, cc, d, e, f, g, h) -> post(this::anchorBlocks);
        top.addOnLayoutChangeListener(reanchor);
        rotate.addOnLayoutChangeListener(reanchor);
        gestures.addOnLayoutChangeListener(reanchor);
        sheetHost.addOnLayoutChangeListener((v, a, b, cc, d, e, f, g, h) -> post(this::placeSheet));
        dock.addOnLayoutChangeListener((v, a, b, cc, d, e, f, g, h) -> post(this::fitImageAreaToDock));
    }

    private static TextView readout(Context c) {
        TextView t = new TextView(c);
        Style.text(t, Style.TEXT_READOUT_SP, Style.TEXT);
        t.setBackground(Style.rounded(c, Style.SURFACE, Style.CORNER_DP));
        int ph = Style.dp(c, 10), pv = Style.dp(c, 6);
        t.setPadding(ph, pv, ph, pv);
        t.setSingleLine(true);
        t.setVisibility(GONE);
        return t;
    }

    // ------------------------------------------------------------------ layout

    /** Puts the activity's preview view behind everything, in the image area. */
    public void setPreview(View v) {
        preview = v;
        addView(v, 0, imageAreaParams());
    }

    /** The scale bar overlay, drawn in the image area. */
    public void setScaleBar(View v) {
        scaleBar = v;
        addView(v, indexOfChild(measure) + 1, imageAreaParams());
        if (v instanceof Turnable) ((Turnable) v).setTurn(turn);
    }

    /**
     * The image area: the screen minus the docked mode strip and shutter row (bottom in portrait, right in landscape),
     * so the controls never cover the picture; the settings sheet, when open, does.
     */
    private LayoutParams imageAreaParams() {
        Context c = getContext();
        LayoutParams lp = new LayoutParams(-1, -1);
        if (landscape) lp.rightMargin = Math.max(Style.dp(c, DOCK_SIDE_DP), panelDockPx);
        else lp.bottomMargin = Math.max(Style.dp(c, DOCK_BOTTOM_DP), panelDockPx);
        return lp;
    }

    /**
     * The dock's size across the image area while the calibration panel is docked (0 otherwise). The panel is taller
     * than the mode strip and shutter row it replaces, so the image area gives way to it: G-UX-18 run 2 had the dock
     * reach up under the image area's gesture layer and scale bar.
     */
    private int panelDockPx;

    private void fitImageAreaToDock() {
        int want = dockedPanel == null ? 0 : (landscape ? dock.getWidth() : dock.getHeight());
        if (want == panelDockPx) return;
        panelDockPx = want;
        applyImageArea();
    }

    /**
     * A small square indicator (e.g. the level) pinned to the top-end corner of the image area; the readouts keep
     * clear of it.
     */
    public void setCornerIndicator(View v, int sizeDp) {
        corner = v;
        measure.avoid(v);
        cornerDp = sizeDp;
        addView(v, indexOfChild(top), cornerParams());
        v.addOnLayoutChangeListener((w, a, b, cc, d, e, f, g, h) -> post(this::anchorBlocks));
        if (v instanceof Turnable) ((Turnable) v).setTurn(turn);
        layoutFor(landscape);
    }

    private LayoutParams cornerParams() {
        Context c = getContext();
        LayoutParams lp = new LayoutParams(Style.dp(c, cornerDp), Style.dp(c, cornerDp), Gravity.TOP | Gravity.END);
        int m = Style.dp(c, 10);
        lp.setMargins(m, m + Style.dp(c, Style.TOUCH_DP + 8), m + (landscape ? Style.dp(c, DOCK_SIDE_DP) : 0), m);
        return lp;
    }

    private LayoutParams rotateParams() {
        Context c = getContext();
        LayoutParams lp = new LayoutParams(LayoutParams.WRAP_CONTENT, Style.dp(c, Style.TOUCH_DP), Gravity.TOP | Gravity.END);
        int m = Style.dp(c, 10);
        lp.setMargins(m, m, m + (landscape ? Style.dp(c, DOCK_SIDE_DP) : 0), m);
        return lp;
    }

    /**
     * Turns labels, icons and readouts so they read upright for the viewer (clockwise degrees: 90 when the phone's
     * right edge is up). The layout itself stays put, so the shutter never leaves the phone's bottom (G-UX-12): round
     * icons and mode labels turn in place, and the readout block and the pin move to the viewer's top corners.
     */
    public void setTurn(int deg) {
        int t = ((deg % 360) + 360) % 360;
        if (t == turn && getWidth() > 0) return;
        turn = t;
        // The gallery button keeps the photo as the live view shows it (a window, G-UX-12), so it does not turn.
        for (View v : new View[]{settings, shutter, notYet, scaleCard}) spin(v, t);
        modes.setTurn(t);
        measure.setTurn(t);  // the Measure readout reads upright at the viewer's top, clear of the readouts
        for (View v : new View[]{scaleBar, corner}) if (v instanceof Turnable) ((Turnable) v).setTurn(t);
        gestures.setTurn(t);  // the focus drag follows the viewer's up and down (issue #127)
        anchorBlocks();
        placeSheet();
    }

    public int turn() {
        return turn;
    }

    /** Animates a view's rotation to t the short way round. */
    private static void spin(View v, int t) {
        float cur = v.getRotation();
        float d = ((t - cur) % 360 + 540) % 360 - 180;
        v.animate().rotation(cur + d).setDuration(200).start();
    }

    /** Places the readout block at the viewer's top-left and the pin at the viewer's top-right of the image area. */
    private void anchorBlocks() {
        if (gestures.getWidth() == 0) return;
        int m = Style.dp(getContext(), 10);
        int l = gestures.getLeft(), tp = gestures.getTop(), r = gestures.getRight(), b = gestures.getBottom();
        place(top, false, l, tp, r, b, m);
        place(rotate, true, l, tp, r, b, m);
        placeCorner(l, tp, r, b, m);
    }

    /**
     * The corner indicator (the level) at the viewer's top-right, under the pin, as at turn 0. It moves but does not
     * rotate: the level draws its bubble in screen axes and turns only its own text.
     */
    private void placeCorner(int l, int t, int r, int b, int m) {
        if (corner == null || corner.getWidth() == 0) return;
        float s = corner.getWidth();
        float vw = viewerSize(turn, r - l, b - t)[0];
        float below = m + Style.dp(getContext(), Style.TOUCH_DP + 8) + s / 2f;
        float[] p = viewerPoint(turn, l, t, r, b, vw - m - s / 2f, below);
        corner.setTranslationX(p[0] - (corner.getLeft() + s / 2f));
        corner.setTranslationY(p[1] - (corner.getTop() + corner.getHeight() / 2f));
    }

    /**
     * At a turn other than 0 (portrait only) the open sheet leaves the dock and lies along the viewer's bottom edge of
     * the image area, turned with the labels, so its sliders run along the viewer's horizontal. At 0 it stays docked.
     */
    private void placeSheet() {
        boolean over = turn != 0 && !landscape;
        ViewGroup want = over ? sheetHost : dock;
        if (sheet.getParent() != want) {
            if (sheet.getParent() != null) ((ViewGroup) sheet.getParent()).removeView(sheet);
            if (!over) {
                layoutFor(landscape);  // re-docks the sheet in its place
                return;
            }
            sheetHost.addView(sheet, new FrameLayout.LayoutParams(1, 1, Gravity.TOP | Gravity.START));
        }
        if (!over) {
            sheet.setRotation(0);
            sheet.setTranslationX(0);
            sheet.setTranslationY(0);
            return;
        }
        int hw = sheetHost.getWidth(), hh = sheetHost.getHeight();
        if (hw == 0 || hh == 0) {
            sheetHost.post(this::placeSheet);
            return;
        }
        float[] v = viewerSize(turn, hw, hh);
        int gap = Style.dp(getContext(), 10);
        int w = Math.round(v[0]) - 2 * gap;
        sheet.measure(MeasureSpec.makeMeasureSpec(w, MeasureSpec.EXACTLY),
                MeasureSpec.makeMeasureSpec(0, MeasureSpec.UNSPECIFIED));
        int h = Math.min(sheet.getMeasuredHeight(), Math.round(v[1] * 0.6f));
        ViewGroup.LayoutParams lp = sheet.getLayoutParams();
        if (lp.width != w || lp.height != h) {
            lp.width = w;
            lp.height = h;
            sheet.setLayoutParams(lp);
        }
        float[] c = viewerPoint(turn, 0, 0, hw, hh, v[0] / 2f, v[1] - gap - h / 2f);
        sheet.setPivotX(w / 2f);
        sheet.setPivotY(h / 2f);
        sheet.setRotation(turn);
        sheet.setTranslationX(c[0] - w / 2f);
        sheet.setTranslationY(c[1] - h / 2f);
    }

    /**
     * Maps a point in the viewer's frame of the rectangle (l, t, r, b) to the screen. The viewer's frame starts at the
     * viewer's top-left corner, x to the viewer's right, y to the viewer's bottom; for a turn of 90 or 270 its width is
     * the rectangle's height. Clockwise turns, as {@link #setTurn}.
     */
    public static float[] viewerPoint(int turn, float l, float t, float r, float b, float vx, float vy) {
        int k = ((turn / 90) % 4 + 4) % 4;
        float[][] c = {{l, t}, {r, t}, {r, b}, {l, b}};
        float[] o = c[k];
        // the viewer's right and down as screen unit vectors
        int[][] right = {{1, 0}, {0, 1}, {-1, 0}, {0, -1}};
        int[][] down = {{0, 1}, {-1, 0}, {0, -1}, {1, 0}};
        return new float[]{o[0] + vx * right[k][0] + vy * down[k][0], o[1] + vx * right[k][1] + vy * down[k][1]};
    }

    /** The viewer's width and height of a w × h screen rectangle at this turn. */
    public static float[] viewerSize(int turn, float w, float h) {
        return turn % 180 == 0 ? new float[]{w, h} : new float[]{h, w};
    }

    /** A view that draws its own text upright for the viewer (the scale bar, the level). */
    public interface Turnable {
        void setTurn(int deg);
    }

    /** Pure geometry for {@link #place}: the screen corner (x, y) of the viewer's top-left or top-right corner. */
    static int[] viewerCorner(int turn, boolean right, int l, int t, int r, int b) {
        float[] p = viewerPoint(turn, l, t, r, b, right ? viewerSize(turn, r - l, b - t)[0] : 0, 0);
        return new int[]{Math.round(p[0]), Math.round(p[1])};
    }

    private void place(View v, boolean right, int l, int t, int r, int b, int m) {
        int w = v.getWidth(), h = v.getHeight();
        if (w == 0 || h == 0) return;
        boolean swap = turn % 180 != 0;
        int bw = swap ? h : w, bh = swap ? w : h;
        int[] c = viewerCorner(turn, right, l, t, r, b);
        float x0 = c[0] == l ? l + m : r - m - bw, y0 = c[1] == t ? t + m : b - m - bh;
        v.setPivotX(w / 2f);
        v.setPivotY(h / 2f);
        v.setRotation(turn);
        v.setTranslationX(x0 + bw / 2f - (v.getLeft() + w / 2f));
        v.setTranslationY(y0 + bh / 2f - (v.getTop() + h / 2f));
    }

    /** Shows the orientation pin: "Auto", or the pinned angle on an amber badge. */
    public void setOrientationPin(int pin) {
        Context c = getContext();
        boolean pinned = pin != OrientationFollower.AUTO;
        rotate.setText(pinned ? c.getString(R.string.orient_pinned, pin) : c.getString(R.string.orient_auto));
        rotate.setDescName(pinned ? c.getString(R.string.orient_pinned_desc, pin)
                : c.getString(R.string.orient_auto_desc));
        rotate.setSelected(pinned);
        rotate.setBadge(pinned);
    }

    private void applyImageArea() {
        if (corner != null) corner.setLayoutParams(cornerParams());
        if (rotate != null) rotate.setLayoutParams(rotateParams());
        if (sheetHost != null) sheetHost.setLayoutParams(imageAreaParams());
        for (View v : new View[]{preview, gestures, measure, stitch, scaleBar})
            if (v != null) v.setLayoutParams(imageAreaParams());
    }

    public void setLandscape(boolean land) {
        if (land == landscape && dock.getChildCount() > 0) return;
        layoutFor(land);
    }

    private void layoutFor(boolean land) {
        landscape = land;
        Context c = getContext();
        dock.removeAllViews();
        controls.removeAllViews();
        int side = Style.dp(c, Style.SIDE_BUTTON_DP), shut = Style.dp(c, Style.SHUTTER_DP);
        int gap = Style.dp(c, 10);
        controls.setOrientation(land ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams glp = new LinearLayout.LayoutParams(side, side);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(shut, shut);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(side, side);
        int far = Style.dp(c, 36);
        if (land) {
            slp.setMargins(0, far, 0, far);
        } else {
            slp.setMargins(far, 0, far, 0);
        }
        // Gallery first (top / left), settings last (bottom / right): the thumb rests near settings.
        controls.addView(gallery, glp);
        controls.addView(shutter, slp);
        controls.addView(settings, tlp);
        modes.setVertical(land);
        sheet.setVisibility(sheetOpen ? VISIBLE : GONE);
        if (sheet.getParent() != null) ((ViewGroup) sheet.getParent()).removeView(sheet);
        if (land) {
            dock.setOrientation(LinearLayout.HORIZONTAL);
            LinearLayout.LayoutParams shp = new LinearLayout.LayoutParams(Style.dp(c, 360), -1);
            shp.setMargins(gap, gap, gap, gap);
            dock.addView(sheet, shp);
            LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(Style.dp(c, modes.lineCount() > 1 ? 108 : 96), -1);
            mlp.setMargins(0, gap, 0, gap);
            dock.addView(modes, mlp);
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(Style.dp(c, 112), -1);
            dock.addView(controls, clp);
            dock.setLayoutParams(new LayoutParams(-2, -1, Gravity.END));
        } else {
            dock.setOrientation(LinearLayout.VERTICAL);
            LinearLayout.LayoutParams shp = new LinearLayout.LayoutParams(-1, -2);
            shp.setMargins(gap, gap, gap, 0);
            dock.addView(sheet, shp);
            LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(-1, Style.dp(c, modes.lineCount() > 1 ? 108 : 56));
            mlp.setMargins(Style.dp(c, 6), Style.dp(c, 6), Style.dp(c, 6), 0);
            dock.addView(modes, mlp);
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-1, Style.dp(c, 112));
            dock.addView(controls, clp);
            dock.setLayoutParams(new LayoutParams(-1, -2, Gravity.BOTTOM));
        }
        // Readouts: wrap across the top in portrait, a narrow column at the left in landscape.
        LayoutParams tp = new LayoutParams(land ? Style.dp(c, 200) : -1, -2, Gravity.TOP | Gravity.START);
        // keep clear of the pin control (and the corner indicator under it) at the top end
        int clear = Style.dp(c, Math.max(Style.TOUCH_DP + 40, corner != null ? cornerDp + 10 : 0));
        tp.setMargins(Style.dp(c, 10), Style.dp(c, 10), Style.dp(c, 10) + (land ? 0 : clear), 0);
        top.setLayoutParams(tp);
        addDockedPanel();  // the calibration panel stays open across a relayout
        applyImageArea();
        requestLayout();
        placeSheet();
    }

    public boolean isSheetOpen() {
        return sheetOpen;
    }

    public void setSheetOpen(boolean open) {
        sheetOpen = open;
        sheet.setVisibility(open ? VISIBLE : GONE);
        Context c = getContext();
        settings.setSelected(open);
        Style.setPressable(settings, open ? Style.ACCENT : Style.SURFACE_HI, 28);
        settings.setColorFilter(open ? Style.ON_ACCENT : Style.TEXT);
        settings.setContentDescription(c.getString(open ? R.string.settings_hide_desc : R.string.settings_desc));
        if (sheetHost != null) placeSheet();
    }


    /** Preview buffer size and the clockwise rotation that makes it upright on the display. */
    public void setImageGeometry(int bufW, int bufH, int rotation) {
        this.bufW = bufW;
        this.bufH = bufH;
        this.rotation = rotation;
        updateGeometry();
    }

    private void updateGeometry() {
        if (bufW <= 0 || gestures.getWidth() <= 0) return;
        geo = new ImageGeometry(gestures.getWidth(), gestures.getHeight(), bufW, bufH, rotation);
        gestures.setGeometry(geo);
        measure.setGeometry(geo);
        stitch.setGeometry(geo);
    }

    /** Current image placement, or null before the camera opened. */
    public ImageGeometry geometry() {
        return geo;
    }

    // ------------------------------------------------------------------ state in

    public void setCameraCaps(boolean manualFocus, boolean manualSensor, boolean flash, boolean zoom) {
        cameraReady = true;
        sheet.focus.setEnabled(manualFocus);
        sheet.nearer.setEnabled(manualFocus);
        sheet.farther.setEnabled(manualFocus);
        sheet.findFocus.setEnabled(manualFocus);
        sheet.af.setEnabled(manualFocus);
        sheet.exposure.setEnabled(manualSensor);
        sheet.iso.setEnabled(manualSensor);
        sheet.ae.setEnabled(manualSensor);
        sheet.light.setEnabled(flash);
        sheet.zoom.setEnabled(zoom);
        gestures.setFocusEnabled(manualFocus);
        updateModeUi();
    }

    public void setToggles(boolean afAuto, boolean aeAuto, boolean light, boolean peaking, boolean zebra) {
        sheet.setAf(afAuto);
        sheet.setAe(aeAuto);
        sheet.light.setOn(light);
        sheet.peaking.setOn(peaking);
        sheet.zebra.setOn(zebra);
    }

    public void showFocus(float fraction, String value) {
        sheet.focus.show(fraction, value);
        gestures.showGauge(fraction, value);
    }

    public void showExposure(float fraction, String value) {
        sheet.exposure.show(fraction, value);
    }

    public void showIso(float fraction, String value) {
        sheet.iso.show(fraction, value);
    }

    public void showZoom(float fraction, String value) {
        sheet.zoom.show(fraction, value);
    }

    /** Top readouts; null hides one. */
    private static LinearLayout.LayoutParams blpOf(Context c, int topDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = Style.dp(c, topDp);
        return lp;
    }

    private android.content.SharedPreferences scaleHelpPrefs() {
        return getContext().getSharedPreferences("onboarding", Context.MODE_PRIVATE);
    }

    /**
     * The live scale tier and ScaleGate's reason (null at CALIBRATED). On a first run (the card never dismissed) a tier
     * other than CALIBRATED opens the card once by itself.
     */
    public void setScaleState(ScaleHelp.State state, String reason) {
        boolean changed = state != scaleState || (reason == null ? scaleReason != null : !reason.equals(scaleReason));
        scaleState = state;
        scaleReason = reason;
        if (changed && scaleCard.getVisibility() == VISIBLE) scaleLine.setText(ScaleHelp.line(state, reason));
        if (!scaleCardAuto && state != ScaleHelp.State.CALIBRATED && !scaleHelpPrefs().getBoolean("scale_help_seen", false)) {
            scaleCardAuto = true;
            showScaleCard(false);
        }
    }

    public boolean isScaleCardShown() {
        return scaleCard.getVisibility() == VISIBLE;
    }

    public void hideScaleCard() {
        scaleCard.setVisibility(GONE);
    }

    public boolean isCalibrationPanelOpen() {
        return measure.isPanelOpen();
    }

    public void closeCalibrationPanel() {
        measure.closePanel();
    }

    /** Shows the scale card for the current tier; a tap on the readout toggles it. */
    private void showScaleCard(boolean fromTap) {
        if (fromTap && scaleCard.getVisibility() == VISIBLE) {
            scaleCard.setVisibility(GONE);
            return;
        }
        scaleLine.setText(ScaleHelp.line(scaleState, scaleReason));
        scaleCard.setVisibility(VISIBLE);
        scaleCard.bringToFront();
    }

    public void setReadouts(String scale, String focus, String exposure) {
        put(umPerPx, scale);
        if (scale != null) {  // only on a change: a per-frame rewrite would keep the accessibility tree busy
            String d = getContext().getString(R.string.scale_readout_hint, scale);
            if (!d.contentEquals(umPerPx.getContentDescription() == null ? "" : umPerPx.getContentDescription()))
                umPerPx.setContentDescription(d);
        }
        put(focusDist, focus);
        put(expIso, exposure);
    }

    private static void put(TextView t, String s) {
        if (s == null) {
            t.setVisibility(GONE);
            return;
        }
        if (!s.contentEquals(t.getText())) t.setText(s);
        t.setVisibility(VISIBLE);
    }

    /** Gyroscope peak |ω| (rad/s), NaN without a gyroscope. */
    public void setShake(float radPerS) {
        shake.set(radPerS);
    }

    /** A short message; transient ones fade after 4 s. */
    public void setStatus(String s, boolean transientMsg) {
        removeCallbacks(hideStatus);
        if (s == null || s.isEmpty()) {
            status.setVisibility(GONE);
            return;
        }
        status.setText(s);
        status.setVisibility(VISIBLE);
        if (transientMsg) postDelayed(hideStatus, 4000);
    }

    public void setBusy(boolean b) {
        busy = b;
        shutter.setBusy(b);
    }

    /** While a capture runs, the shutter cancels it (issue #124); false gives the mode's shutter back. */
    public void setCancellable(boolean c) {
        if (cancellable == c) return;
        cancellable = c;
        shutter.setCancellable(c);
        if (c) shutter.setContentDescription(getContext().getString(R.string.shutter_desc_cancel));
        else updateModeUi();
    }

    public void setGallery(Bitmap thumb, int count) {
        Context c = getContext();
        if (thumb != null) {
            gallery.setScaleType(ImageView.ScaleType.CENTER_CROP);
            gallery.setImageBitmap(thumb);
        }
        gallery.setContentDescription(count > 0 ? c.getString(R.string.gallery_desc, count)
                : c.getString(R.string.gallery_empty_desc));
    }

    /** A feature owner turns its mode on once it is built and wired. */
    public void setModeAvailable(Mode m, boolean available) {
        modes.setAvailable(m, available);
        updateModeUi();
    }

    public Mode mode() {
        return modes.selected();
    }

    /** Stack mode: photos per stack. */
    public int stackSlices() {
        return stackSlices;
    }

    /** Stack mode: span of focus, diopters, centred on the current focus. */
    public float stackSpanD() {
        return stackSpanD;
    }

    /** Photo mode: what the shutter saves now (PhotoFormat; RAW and HDR only where the camera captures RAW). */
    /** Whether RAW's photo is sharpened (the Sharpen chip). */
    public boolean sharpen() {
        return sharpen;
    }

    public int photoFormat() {
        return PhotoFormat.effective(photoFormat, rawAvailable);
    }

    /** Whether this camera takes RAW bursts (the activity, when the camera is configured). */
    public void setRawAvailable(boolean ok) {
        rawAvailable = ok;
        updateModeUi();
    }

    private android.content.SharedPreferences stackPrefs() {
        return getContext().getSharedPreferences("stack", Context.MODE_PRIVATE);
    }

    /** Measure logic from the scale/measurement work; makes the Measure mode available. */
    public void setMeasureEngine(MeasureEngine e) {
        measure.setEngine(e);
        setModeAvailable(Mode.MEASURE, e != null);
    }

    /** The in-app calibration behind Measure mode's "Calibrate scale" panel (G-UX-18); null hides the control. */
    public void setCalibrationHost(CalibrationHost h) {
        measure.setCalibrationHost(h);
    }

    /** Measure mode's calibration panel, docked in place of the mode strip and the shutter row while it is open. */
    private View dockedPanel;

    private void dockPanel(View p, boolean open) {
        if (open) {
            if (p.getParent() != null) ((ViewGroup) p.getParent()).removeView(p);
            dockedPanel = p;
            addDockedPanel();
        } else {
            if (p.getParent() != null) ((ViewGroup) p.getParent()).removeView(p);
            dockedPanel = null;
            modes.setVisibility(VISIBLE);
            controls.setVisibility(VISIBLE);
            fitImageAreaToDock();
        }
    }

    private void addDockedPanel() {
        if (dockedPanel == null) return;
        int g = Style.dp(getContext(), 8);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(landscape ? Style.dp(getContext(), 360) : -1, -2);
        lp.setMargins(g, g, g, g);
        dock.addView(dockedPanel, lp);
        modes.setVisibility(GONE);
        controls.setVisibility(GONE);
    }

    /** Focus search running (white box) or focus locked (amber box, haptic). */
    public void focusSearching() {
        gestures.showReticle(false, 6000);
        setStatus(getContext().getString(R.string.focus_searching), true);
    }

    public void focusLocked(boolean found) {
        gestures.showReticle(found, found ? 1200 : 0);
        if (found) Haptics.focusLock(this);
    }

    private void updateModeUi() {
        Mode m = modes.selected();
        boolean ok = modes.isAvailable(m);
        Context c = getContext();
        notYet.setVisibility(ok ? GONE : VISIBLE);
        if (!ok) {
            notYetTitle.setText(m.label + " · " + c.getString(R.string.not_yet));
            notYetBody.setText(m.hint);
        }
        measure.setVisibility(m == Mode.MEASURE && measure.hasEngine() ? VISIBLE : GONE);
        if (m != Mode.MEASURE) measure.closePanel();
        sheet.showStack(ok && m == Mode.STACK, stackSlices, stackSpanD);
        int fmt = photoFormat();
        sheet.showFormat(ok && m == Mode.PHOTO, fmt, rawAvailable, sharpen);
        boolean canShoot = ok && (m == Mode.LIVE || m == Mode.PHOTO || m == Mode.SURFACE || m == Mode.STACK
                || m == Mode.STITCH || m == Mode.SUPER_RES);
        shutter.setEnabled(canShoot);
        shutter.setFocusFirst(m == Mode.PHOTO && fmt == PhotoFormat.PHOTO);
        shutter.setContentDescription(c.getString(!canShoot ? R.string.shutter_desc_disabled
                : m == Mode.PHOTO ? (fmt == PhotoFormat.RAW ? R.string.shutter_desc_raw
                : fmt == PhotoFormat.HDR ? R.string.shutter_desc_hdr : R.string.shutter_desc_focus)
                : m == Mode.SURFACE ? R.string.shutter_desc_surface
                : m == Mode.STACK ? R.string.shutter_desc_stack : m == Mode.STITCH ? R.string.shutter_desc_stitch
                : m == Mode.SUPER_RES ? R.string.shutter_desc_superres : R.string.shutter_desc));
        // not over a running capture's progress (RAW mode reconfigures the camera, which lands here)
        if (canShoot && cameraReady && !busy) setStatus(c.getString(m == Mode.PHOTO && fmt == PhotoFormat.RAW
                ? R.string.photo_raw_hint : m == Mode.PHOTO && fmt == PhotoFormat.HDR ? R.string.photo_hdr_hint : m.hint), true);
    }

    /** Selects a mode as a tap on its tab would (an intent's mode). */
    public void selectMode(Mode m) {
        modes.select(m);
        updateModeUi();
    }

    /** Stitch mode's guide: the tiles taken and the next one; null hides it. */
    public void setStitchState(StitchOverlay.State s) {
        stitch.setState(s);
        int n = 0;
        if (s != null) for (boolean t : s.taken) if (t) n++;
        shutter.setProgress(s == null || s.taken.length == 0 ? Float.NaN : n / (float) s.taken.length);  // tiles taken
    }

    /** The share done of the running capture, when its length is known (Stack and Surface slices); NaN: unknown. */
    public void setProgress(float fraction) {
        shutter.setProgress(fraction);
    }

    /** View used for haptic feedback from outside (the activity). */
    public View hapticView() {
        return shutter;
    }

}
