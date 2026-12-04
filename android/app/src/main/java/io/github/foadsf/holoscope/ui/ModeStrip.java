package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.EnumMap;
import java.util.Map;

import io.github.foadsf.holoscope.R;

/**
 * All seven modes on one strip, every tab on screen at once (no scrolling, so any mode is one tap from Live):
 * horizontal under the preview in portrait, vertical beside the shutter in landscape. Modes that are not built yet
 * stay selectable and are marked "not yet" in their label and content description.
 */
final class ModeStrip extends LinearLayout {
    interface Listener {
        void onMode(Mode m);
    }

    private final Map<Mode, FrameLayout> tabs = new EnumMap<>(Mode.class);
    private final Map<Mode, TextView> labels = new EnumMap<>(Mode.class);
    private final Map<Mode, Boolean> available = new EnumMap<>(Mode.class);
    private Mode selected = Mode.LIVE;

    ModeStrip(Context c, Listener l) {
        super(c);
        for (Mode m : Mode.values()) {
            available.put(m, m.builtIn);
            FrameLayout tab = new FrameLayout(c);
            tab.setClickable(true);
            tab.setFocusable(true);
            tab.setMinimumHeight(Style.dp(c, Style.TOUCH_DP));
            tab.setMinimumWidth(Style.dp(c, Style.TOUCH_DP));
            tab.setOnClickListener(v -> {
                select(m);
                l.onMode(m);
            });
            TextView t = new TextView(c);
            t.setGravity(Gravity.CENTER);
            t.setMaxLines(2);
            t.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            tab.addView(t, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.WRAP_CONTENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
            tabs.put(m, tab);
            labels.put(m, t);
            addView(tab);
        }
        setVertical(false);
        refresh();
    }

    void setVertical(boolean vertical) {
        setOrientation(vertical ? VERTICAL : HORIZONTAL);
        int g = Style.dp(getContext(), 2);
        for (FrameLayout t : tabs.values()) {
            LayoutParams lp = vertical ? new LayoutParams(LayoutParams.MATCH_PARENT, 0, 1)
                    : new LayoutParams(0, LayoutParams.MATCH_PARENT, 1);
            lp.setMargins(g, g, g, g);
            t.setLayoutParams(lp);
            t.setPadding(g, g, g, g);
        }
    }

    void select(Mode m) {
        selected = m;
        refresh();
    }

    Mode selected() {
        return selected;
    }

    void setAvailable(Mode m, boolean on) {
        available.put(m, on);
        refresh();
    }

    boolean isAvailable(Mode m) {
        return Boolean.TRUE.equals(available.get(m));
    }

    private void refresh() {
        Context c = getContext();
        for (Mode m : Mode.values()) {
            FrameLayout tab = tabs.get(m);
            TextView t = labels.get(m);
            boolean sel = m == selected, ok = isAvailable(m);
            tab.setSelected(sel);
            t.setText(ok ? m.label : m.label + "\n" + c.getString(R.string.not_yet));
            Style.text(t, ok ? Style.TEXT_LABEL_SP : Style.TEXT_CAPTION_SP,
                    sel ? Style.ON_ACCENT : ok ? Style.TEXT : Style.TEXT_DIM);
            tab.setBackground(Style.pressable(c, sel ? Style.ACCENT : 0x00000000, 12));
            tab.setContentDescription(ok ? c.getString(R.string.mode_desc, m.label)
                    : c.getString(R.string.not_yet_desc, m.label));
        }
    }
}
