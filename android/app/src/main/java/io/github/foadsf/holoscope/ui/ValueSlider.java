package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.os.Build;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

/**
 * One settings row: name, a 48 dp tall slider over 0..1, and the current value. The value text and the slider's
 * accessibility description follow the camera's result, not the requested setting, so the row shows what the camera
 * actually did.
 */
public final class ValueSlider extends LinearLayout {
    public interface OnSlide {
        void onSlide(float fraction);
    }

    private static final int MAX = 1000;
    private final TextView name, value;
    private final SeekBar bar;
    private final String label;
    private boolean tracking;

    public ValueSlider(Context c, String label, OnSlide l) {
        super(c);
        this.label = label;
        setOrientation(HORIZONTAL);
        setGravity(Gravity.CENTER_VERTICAL);
        name = new TextView(c);
        name.setText(label);
        Style.text(name, Style.TEXT_LABEL_SP, Style.TEXT);
        addView(box(c, name, Gravity.START | Gravity.CENTER_VERTICAL), new LayoutParams(Style.dp(c, 84),
                LayoutParams.WRAP_CONTENT));
        bar = new SeekBar(c);
        bar.setMax(MAX);
        bar.setContentDescription(label);
        bar.setProgressTintList(ColorStateList.valueOf(Style.ACCENT));
        bar.setThumbTintList(ColorStateList.valueOf(Style.ACCENT));
        bar.setProgressBackgroundTintList(ColorStateList.valueOf(Style.OUTLINE));
        bar.setMinimumHeight(Style.dp(c, Style.TOUCH_DP));
        bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar s, int p, boolean fromUser) {
                if (fromUser) l.onSlide(p / (float) MAX);
            }

            @Override
            public void onStartTrackingTouch(SeekBar s) {
                tracking = true;
            }

            @Override
            public void onStopTrackingTouch(SeekBar s) {
                tracking = false;
            }
        });
        addView(bar, new LayoutParams(0, Style.dp(c, Style.TOUCH_DP), 1));
        value = new TextView(c);
        Style.text(value, Style.TEXT_READOUT_SP, Style.TEXT_DIM);
        addView(box(c, value, Gravity.END | Gravity.CENTER_VERTICAL), new LayoutParams(Style.dp(c, 84),
                LayoutParams.WRAP_CONTENT));
    }

    /** A fixed-width cell holding a text view that wraps its glyphs (rows stay aligned; text bounds stay tight). */
    private static FrameLayout box(Context c, TextView t, int gravity) {
        FrameLayout f = new FrameLayout(c);
        f.addView(t, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT, gravity));
        return f;
    }

    /** Shows the camera's value; moves the thumb unless the user is dragging it. */
    public void show(float fraction, String text) {
        if (!tracking && !Float.isNaN(fraction)) bar.setProgress(Math.round(Math.max(0, Math.min(1, fraction)) * MAX));
        if (!text.contentEquals(value.getText())) {
            value.setText(text);
            if (Build.VERSION.SDK_INT >= 30) bar.setStateDescription(text);
            else bar.setContentDescription(label + ", " + text);
        }
    }

    @Override
    public void setEnabled(boolean enabled) {
        super.setEnabled(enabled);
        bar.setEnabled(enabled);
        name.setTextColor(enabled ? Style.TEXT : Style.TEXT_DISABLED);
        value.setTextColor(enabled ? Style.TEXT_DIM : Style.TEXT_DISABLED);
    }

    public boolean isTracking() {
        return tracking;
    }
}
