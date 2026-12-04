package io.github.foadsf.holoscope;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.view.View;

/**
 * Scale bar over the live view: a "nice" length (1, 2 or 5 × 10^k µm) about a fifth of the picture's width, drawn
 * from the object pixel size and how many screen pixels one preview pixel covers. "≈" marks an uncalibrated scale.
 */
final class ScaleBarView extends View {
    private final Paint bar = new Paint(Paint.ANTI_ALIAS_FLAG), text = new Paint(Paint.ANTI_ALIAS_FLAG),
            shadow = new Paint(Paint.ANTI_ALIAS_FLAG);
    private double umPerScreenPx = Double.NaN;
    private boolean approximate = true;

    ScaleBarView(Context c) {
        super(c);
        bar.setColor(Color.WHITE);
        bar.setStrokeWidth(6 * getResources().getDisplayMetrics().density);
        shadow.setColor(0xAA000000);
        shadow.setStrokeWidth(10 * getResources().getDisplayMetrics().density);
        text.setColor(Color.WHITE);
        text.setTextSize(16 * getResources().getDisplayMetrics().scaledDensity);
        text.setShadowLayer(4, 0, 0, Color.BLACK);
    }

    void set(double umPerScreenPx, boolean approximate) {
        if (umPerScreenPx == this.umPerScreenPx && approximate == this.approximate) return;
        this.umPerScreenPx = umPerScreenPx;
        this.approximate = approximate;
        postInvalidate();
    }

    @Override
    protected void onDraw(Canvas c) {
        if (Double.isNaN(umPerScreenPx) || umPerScreenPx <= 0) return;
        double target = getWidth() * 0.2 * umPerScreenPx;
        double um = ScaleModel.niceBarUm(target);
        float len = (float) (um / umPerScreenPx);
        float d = getResources().getDisplayMetrics().density;
        float x0 = 16 * d, y = getHeight() - 16 * d;
        c.drawLine(x0, y, x0 + len, y, shadow);
        c.drawLine(x0, y, x0 + len, y, bar);
        c.drawText((approximate ? "≈ " : "") + ScaleModel.format(um), x0, y - 12 * d, text);
    }
}
