package io.github.foadsf.holoscope;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

import io.github.foadsf.holoscope.ui.Style;

/**
 * Scale bar over the live view: a "nice" length (1, 2 or 5 × 10^k µm) about a fifth of the picture's width, drawn
 * from the object pixel size and how many screen pixels one preview pixel covers. "≈" marks an uncalibrated scale.
 * Drawn bottom-left inside the view's padding (the screen pads it clear of the controls) on a dark pill, so it reads on
 * a white card as well as on a dark sample. Its content description carries the length for TalkBack.
 */
final class ScaleBarView extends View {
    private final Paint bar = new Paint(Paint.ANTI_ALIAS_FLAG), text = new Paint(Paint.ANTI_ALIAS_FLAG),
            pill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF r = new RectF();
    private double umPerScreenPx = Double.NaN;
    private boolean approximate = true;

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

    void set(double umPerScreenPx, boolean approximate) {
        if (umPerScreenPx == this.umPerScreenPx && approximate == this.approximate) return;
        this.umPerScreenPx = umPerScreenPx;
        this.approximate = approximate;
        postInvalidate();
    }

    private String label() {
        if (Double.isNaN(umPerScreenPx) || umPerScreenPx <= 0) return null;
        double um = ScaleModel.niceBarUm(availableWidth() * 0.2 * umPerScreenPx);
        return (approximate ? "≈ " : "") + ScaleModel.format(um);
    }

    private int availableWidth() {
        return Math.max(1, getWidth() - getPaddingLeft() - getPaddingRight());
    }

    @Override
    protected void onDraw(Canvas c) {
        String lbl = label();
        if (lbl == null) {
            setContentDescription(null);
            return;
        }
        double um = ScaleModel.niceBarUm(availableWidth() * 0.2 * umPerScreenPx);
        float len = (float) (um / umPerScreenPx);
        float d = getResources().getDisplayMetrics().density;
        float pad = 10 * d, x0 = getPaddingLeft() + 12 * d + pad, yBar = getHeight() - getPaddingBottom() - 12 * d - pad;
        float tw = text.measureText(lbl), th = text.getTextSize();
        float yText = yBar - 8 * d;
        r.set(x0 - pad, yText - th - pad * 0.5f, x0 + Math.max(len, tw) + pad, yBar + bar.getStrokeWidth() + pad);
        c.drawRoundRect(r, 12 * d, 12 * d, pill);
        c.drawLine(x0, yBar, x0 + len, yBar, bar);
        // end ticks
        c.drawLine(x0, yBar - 5 * d, x0, yBar + 2 * d, bar);
        c.drawLine(x0 + len, yBar - 5 * d, x0 + len, yBar + 2 * d, bar);
        c.drawText(lbl, x0, yText, text);
        String desc = "Scale bar " + lbl;
        if (!desc.contentEquals(getContentDescription() == null ? "" : getContentDescription()))
            setContentDescription(desc);
    }
}
