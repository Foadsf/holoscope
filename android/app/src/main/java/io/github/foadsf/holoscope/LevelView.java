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
 */
final class LevelView extends View {
    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG), bubble = new Paint(Paint.ANTI_ALIAS_FLAG),
            text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private float bx, by, tilt = Float.NaN;

    LevelView(Context c) {
        super(c);
        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(3f);
        ring.setColor(0xCCFFFFFF);
        text.setColor(Color.WHITE);
        text.setTextSize(30f);
        text.setShadowLayer(3f, 0, 0, Color.BLACK);
    }

    /** Gravity in screen axes (x right, y down) as a unit vector's horizontal part, and the tilt in degrees. */
    void set(double sx, double sy, double tiltDeg) {
        bx = (float) sx;
        by = (float) sy;
        tilt = (float) tiltDeg;
        invalidate();
    }

    @Override
    protected void onDraw(Canvas c) {
        if (Float.isNaN(tilt)) return;
        float r = Math.min(getWidth(), getHeight()) * 0.5f - 6f;
        float cx = getWidth() * 0.5f, cy = getHeight() * 0.5f;
        c.drawCircle(cx, cy, r, ring);
        c.drawCircle(cx, cy, r * 0.1f, ring);  // 1 degree (the rim is 10 degrees)
        float k = r / (float) Math.sin(Math.toRadians(10));  // 10 degrees reaches the rim
        float px = cx + Math.max(-r, Math.min(r, bx * k)), py = cy + Math.max(-r, Math.min(r, by * k));
        bubble.setColor(tilt <= 1f ? 0xDD33DD55 : tilt <= 5f ? 0xDDFFBB33 : 0xDDFF4444);
        c.drawCircle(px, py, r * 0.15f, bubble);
        c.drawText(String.format(java.util.Locale.US, "%.1f°", tilt), 4f, getHeight() - 6f, text);
    }
}
