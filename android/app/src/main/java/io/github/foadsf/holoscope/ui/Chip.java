package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.TextView;

import io.github.foadsf.holoscope.R;

/**
 * A 48 dp toggle or action chip: amber when on, dim when disabled; its content description says its state. The
 * clickable chip is a container around a text view that wraps its glyphs, so accessibility tools see one labelled
 * target and the text's own bounds hug the text.
 */
public final class Chip extends FrameLayout {
    private final TextView label;
    private final boolean toggle;
    private boolean on, badge;
    private String descName;

    public Chip(Context c, String text, boolean toggle) {
        super(c);
        this.toggle = toggle;
        this.descName = text;
        label = new TextView(c);
        label.setText(text);
        label.setSingleLine(true);
        label.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        addView(label, new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.CENTER));
        setMinimumHeight(Style.dp(c, Style.TOUCH_DP));
        setMinimumWidth(Style.dp(c, 64));
        int ph = Style.dp(c, 16);
        setPadding(ph, 0, ph, 0);
        setClickable(true);
        setFocusable(true);
        refresh();
    }

    public String label() {
        return label.getText().toString();
    }

    public void setText(CharSequence t) {
        label.setText(t);
    }

    /** Name used in the content description ("Peaking, on" for a toggle; the whole text for an action). */
    public void setDescName(String name) {
        descName = name;
        refresh();
    }

    public void setOn(boolean on) {
        if (this.on == on) return;
        this.on = on;
        refresh();
    }

    /** Amber like an active toggle, for a state shown on an action chip (e.g. a pinned orientation). */
    public void setBadge(boolean b) {
        if (badge == b) return;
        badge = b;
        refresh();
    }

    public boolean isOn() {
        return on;
    }

    @Override
    public void setEnabled(boolean enabled) {
        super.setEnabled(enabled);
        refresh();
    }

    private void refresh() {
        Context c = getContext();
        boolean lit = (toggle && on || badge) && isEnabled();
        setBackground(Style.pressable(c, lit ? Style.ACCENT : Style.SURFACE_HI, 24));
        Style.text(label, Style.TEXT_LABEL_SP, !isEnabled() ? Style.TEXT_DISABLED : lit ? Style.ON_ACCENT : Style.TEXT);
        if (toggle) {
            setContentDescription(c.getString(R.string.toggle_desc, descName, c.getString(on ? R.string.on : R.string.off)));
            setSelected(on);
        } else if (descName != null) {
            setContentDescription(descName);
        }
    }
}
