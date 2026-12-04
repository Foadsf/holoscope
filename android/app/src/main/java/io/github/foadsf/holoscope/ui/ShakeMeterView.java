package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import io.github.foadsf.holoscope.R;

/**
 * Shake meter fed with the gyroscope's peak |ω| over the last half second: five bars on a log scale from 0.005 to
 * 0.5 rad/s plus a word (Steady / Moving / Shaking), so the state never rests on colour alone. At the phone-only
 * object pixel of about 31 µm and 100 mm working distance, 0.02 rad/s already smears a 10 ms exposure by ~0.6 px.
 */
public final class ShakeMeterView extends LinearLayout {
    /** Below this the picture is steady enough for a sharp photo at typical exposures. */
    public static final float STEADY_RAD_S = 0.02f;
    public static final float SHAKING_RAD_S = 0.15f;
    private final Bars bars;
    private final TextView word;
    private float omega = Float.NaN;

    public ShakeMeterView(Context c) {
        super(c);
        setOrientation(HORIZONTAL);
        setGravity(Gravity.CENTER_VERTICAL);
        bars = new Bars(c);
        addView(bars, new LayoutParams(Style.dp(c, 26), Style.dp(c, 16)));
        word = new TextView(c);
        Style.text(word, Style.TEXT_READOUT_SP, Style.TEXT);
        LayoutParams lp = new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT);
        lp.leftMargin = Style.dp(c, 6);
        addView(word, lp);
        set(Float.NaN);
    }

    /** Peak angular rate in rad/s, NaN without a gyroscope. */
    public void set(float radPerS) {
        boolean nan = Float.isNaN(radPerS);
        if (nan && Float.isNaN(omega) && word.getText().length() > 0) return;
        if (!nan && !Float.isNaN(omega) && Math.abs(radPerS - omega) < 0.002f) return;
        omega = radPerS;
        setVisibility(nan ? GONE : VISIBLE);
        if (nan) return;
        int s = level(radPerS);
        Context c = getContext();
        String w = c.getString(s == 0 ? R.string.steady : s == 1 ? R.string.moving : R.string.shaking);
        word.setText(w);
        word.setTextColor(s == 0 ? Style.OK : s == 1 ? Style.WARN : Style.BAD);
        setContentDescription(c.getString(R.string.shake_desc, w));
        bars.invalidate();
    }

    static int level(float w) {
        return w < STEADY_RAD_S ? 0 : w < SHAKING_RAD_S ? 1 : 2;
    }

    /** Number of lit bars (0..5) for |ω| on a log scale 0.005..0.5 rad/s. */
    static int lit(float w) {
        if (!(w > 0.005f)) return 0;
        double f = Math.log10(w / 0.005) / 2.0;  // two decades
        return (int) Math.max(1, Math.min(5, Math.ceil(f * 5)));
    }

    private final class Bars extends View {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF r = new RectF();

        Bars(Context c) {
            super(c);
        }

        @Override
        protected void onDraw(Canvas c) {
            int n = lit(omega), s = level(omega);
            float w = getWidth() / 5f, gap = w * 0.25f, h = getHeight();
            for (int i = 0; i < 5; i++) {
                float bh = h * (0.35f + 0.65f * i / 4f);
                r.set(i * w, h - bh, (i + 1) * w - gap, h);
                p.setColor(i < n ? (s == 0 ? Style.OK : s == 1 ? Style.WARN : Style.BAD) : Style.OUTLINE);
                c.drawRoundRect(r, gap, gap, p);
            }
        }
    }
}
