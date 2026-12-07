package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Paint;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.util.TypedValue;
import android.view.View;
import android.widget.TextView;

/**
 * Design tokens of the microscope UI: one dark palette for optics work (no bright surfaces next to the image, amber
 * accent that keeps contrast in a dim room), text sizes and touch-target sizes. Every text size and colour the UI
 * sets comes from here; {@code UiStyleTest} checks that sizes are at least 12 sp and that every text/background pair
 * reaches a WCAG contrast of 4.5 : 1 even when a translucent surface lies over a white image.
 */
public final class Style {
    private Style() {
    }

    // ------------------------------------------------------------------ colours (ARGB)
    /** Behind the preview and in the gallery. */
    public static final int BG = 0xFF06090D;
    /** Translucent surface for bars, chips and the settings sheet over the live image. */
    public static final int SURFACE = 0xE60B1016;
    /** Raised surface (selected chip background when not accent, gallery tiles). */
    public static final int SURFACE_HI = 0xF21A222C;
    public static final int TEXT = 0xFFF2F5F7;
    public static final int TEXT_DIM = 0xFFAEB8C2;
    public static final int TEXT_DISABLED = 0xFF8C96A0;
    /** Amber: selection, active toggles, the focus reticle. */
    public static final int ACCENT = 0xFFFFC247;
    /** Text drawn on an accent background. */
    public static final int ON_ACCENT = 0xFF14100A;
    /** Steady / moving / shaking colours of the shake meter (with a text label, never colour alone). */
    public static final int OK = 0xFF5BD68A;
    public static final int WARN = 0xFFFFC247;
    public static final int BAD = 0xFFFF6B6B;
    public static final int OUTLINE = 0x66FFFFFF;
    public static final int RIPPLE = 0x40FFFFFF;

    /** Text/background pairs the UI draws; checked by UiStyleTest (backgrounds composited over white and black). */
    public static final int[][] TEXT_PAIRS = {
            {TEXT, SURFACE}, {TEXT_DIM, SURFACE}, {TEXT_DISABLED, SURFACE}, {ACCENT, SURFACE},
            {OK, SURFACE}, {BAD, SURFACE},
            {TEXT, SURFACE_HI}, {TEXT_DIM, SURFACE_HI}, {TEXT_DISABLED, SURFACE_HI}, {ON_ACCENT, ACCENT},
            {TEXT, BG}, {TEXT_DIM, BG},
    };

    // ------------------------------------------------------------------ marks over the live image
    /** The level's ring and the focus gauge's track. */
    public static final int OVERLAY_LINE = 0xCCFFFFFF;
    public static final int STITCH_NEXT = 0xFFFFC107;
    public static final int STITCH_LOST = 0xFFFF5252;
    public static final int LEVEL_OK = 0xDD33DD55, LEVEL_NEAR = 0xDDFFBB33, LEVEL_OFF = 0xDDFF4444;
    /** Drawn under each mark, wider by HALO_DP on each side; 0: none. */
    public static final int OVERLAY_HALO = 0xAA000000;  // as MeasureOverlay's line halo
    public static final float HALO_DP = 1.5f;
    /**
     * Lines and dots drawn straight on the live image (level ring and bubble, focus brackets, tap ring and gauge, stitch
     * frame); checked by UiStyleTest to stand out at 3 : 1 (WCAG 1.4.11) over a white and a black image.
     */
    public static final int[] OVERLAY_MARKS = {TEXT, ACCENT, STITCH_NEXT, STITCH_LOST, LEVEL_OK, LEVEL_NEAR,
            LEVEL_OFF, OVERLAY_LINE};

    // ------------------------------------------------------------------ type scale (sp)
    public static final float TEXT_CAPTION_SP = 12f;
    public static final float TEXT_LABEL_SP = 14f;
    public static final float TEXT_READOUT_SP = 14f;
    public static final float TEXT_TITLE_SP = 16f;
    public static final float TEXT_SCALE_SP = 15f;
    public static final float[] TEXT_SIZES_SP = {TEXT_CAPTION_SP, TEXT_LABEL_SP, TEXT_READOUT_SP, TEXT_TITLE_SP,
            TEXT_SCALE_SP};

    // ------------------------------------------------------------------ sizes (dp)
    public static final int TOUCH_DP = 48;
    public static final int SHUTTER_DP = 76;
    public static final int SIDE_BUTTON_DP = 56;
    public static final int CORNER_DP = 14;
    public static final int GAP_DP = 8;

    public static int dp(Context c, float v) {
        return Math.round(v * c.getResources().getDisplayMetrics().density);
    }

    public static void text(TextView v, float sp, int color) {
        v.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        v.setTextColor(color);
        v.setIncludeFontPadding(false);
    }

    public static GradientDrawable rounded(Context c, int color, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(c, radiusDp));
        return g;
    }

    /** A rounded surface with a touch ripple. */
    public static RippleDrawable pressable(Context c, int color, float radiusDp) {
        GradientDrawable mask = rounded(c, 0xFFFFFFFF, radiusDp);
        return new RippleDrawable(ColorStateList.valueOf(RIPPLE), rounded(c, color, radiusDp), mask);
    }

    /**
     * Gives v a {@link #pressable} background of this colour. A view that has one already keeps it and only its fill
     * changes: a new drawable on each state change dropped the ripple of the tap that made the change (issue #123).
     */
    public static void setPressable(View v, int color, float radiusDp) {
        android.graphics.drawable.Drawable b = v.getBackground();
        if (b instanceof RippleDrawable && ((RippleDrawable) b).getNumberOfLayers() > 0
                && ((RippleDrawable) b).getDrawable(0) instanceof GradientDrawable) {
            ((GradientDrawable) ((RippleDrawable) b).getDrawable(0)).setColor(color);
            return;
        }
        v.setBackground(pressable(v.getContext(), color, radiusDp));
    }

    // ------------------------------------------------------------------ WCAG 2.x (also used by the unit test)

    /** Relative luminance of an opaque sRGB colour. */
    public static double luminance(int argb) {
        double r = lin(((argb >> 16) & 255) / 255.0), g = lin(((argb >> 8) & 255) / 255.0), b = lin((argb & 255) / 255.0);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    }

    private static double lin(double c) {
        return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    }

    /** {@code top} drawn with its alpha over an opaque {@code under}. */
    public static int over(int top, int under) {
        double a = ((top >>> 24) & 255) / 255.0;
        int r = (int) Math.round(((top >> 16) & 255) * a + ((under >> 16) & 255) * (1 - a));
        int g = (int) Math.round(((top >> 8) & 255) * a + ((under >> 8) & 255) * (1 - a));
        int b = (int) Math.round((top & 255) * a + (under & 255) * (1 - a));
        return 0xFF000000 | (r << 16) | (g << 8) | b;
    }

    public static double contrast(int a, int b) {
        double la = luminance(a), lb = luminance(b);
        return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
    }

    /**
     * Sets halo to draw under mark: the same paint in {@link #OVERLAY_HALO}, at fade (0..1) of its alpha, and for a
     * stroke {@link #HALO_DP} wider on each side. A filled dot's halo is drawn HALO_DP larger in radius by the caller.
     */
    public static void haloFor(Paint mark, Paint halo, float density, float fade) {
        halo.set(mark);
        halo.clearShadowLayer();
        halo.setColor(OVERLAY_HALO);
        halo.setAlpha(Math.round((OVERLAY_HALO >>> 24) * fade));
        if (mark.getStyle() != Paint.Style.FILL) halo.setStrokeWidth(mark.getStrokeWidth() + 2 * HALO_DP * density);
    }

    /**
     * How well a mark stands out from an opaque image: against the image itself, or, with a halo, the halo against the
     * image and the mark against the halo, whichever is weaker (both edges must be seen).
     */
    public static double markContrast(int mark, int halo, int image) {
        double bare = contrast(over(mark, image), image);
        int h = over(halo, image);
        return Math.max(bare, Math.min(contrast(h, image), contrast(over(mark, h), h)));
    }

    /** Worst contrast of text on a possibly translucent background lying over a white or a black image. */
    public static double worstContrast(int text, int bg) {
        return Math.min(contrast(over(text, over(bg, 0xFFFFFFFF)), over(bg, 0xFFFFFFFF)),
                contrast(over(text, over(bg, 0xFF000000)), over(bg, 0xFF000000)));
    }
}
