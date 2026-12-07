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
 * All seven modes on one strip, every tab on screen at once (no scrolling, so any mode is one tap from Live, G-UX-2):
 * horizontal under the preview in portrait, vertical beside the shutter in landscape. Modes that are not built yet
 * stay selectable but are visibly disabled and compact: a narrower tab, one dimmed line, "not yet" in the content
 * description, so the working modes get the room. Labels turn in place with the screen's turn.
 */
final class ModeStrip extends LinearLayout {
    interface Listener {
        void onMode(Mode m);
    }

    private final Map<Mode, FrameLayout> tabs = new EnumMap<>(Mode.class);
    private final Map<Mode, TextView> labels = new EnumMap<>(Mode.class);
    private final Map<Mode, Boolean> available = new EnumMap<>(Mode.class);
    private Mode selected = Mode.LIVE;
    private boolean vertical;
    /**
     * Lines the strip needs so every tab is a touch target (G-UX-1, issue #125): one if the strip's length (dp) gives
     * each tab at least 48 dp after its 2 dp margins, else two.
     */
    static int lines(float lengthDp, int tabs) {
        return 1;
    }

    /** Width (or height, vertical) weight of a working mode's tab against a not-yet one's. */
    static final float WORKING_WEIGHT = 1.7f;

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
            tab.setClipChildren(false);
            tab.addView(t, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.WRAP_CONTENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
            tabs.put(m, tab);
            labels.put(m, t);
            addView(tab);
        }
        setClipChildren(false);
        setVertical(false);
        refresh();
    }

    void setVertical(boolean v) {
        vertical = v;
        setOrientation(v ? VERTICAL : HORIZONTAL);
        int g = Style.dp(getContext(), 2);
        for (Mode m : Mode.values()) {
            FrameLayout t = tabs.get(m);
            boolean ok = isAvailable(m);
            // Horizontal: a not-yet tab is as wide as its one-line label (at least a touch target), the working modes
            // share the rest. Vertical: weights, working modes taller.
            LayoutParams lp = v ? new LayoutParams(LayoutParams.MATCH_PARENT, 0, ok ? WORKING_WEIGHT : 1f)
                    : ok ? new LayoutParams(0, LayoutParams.MATCH_PARENT, 1f)
                    : new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.MATCH_PARENT, 0f);
            lp.setMargins(g, g, g, g);
            t.setLayoutParams(lp);
            t.setPadding(g, g, g, g);
        }
    }

    /** Turns every label in place (clockwise degrees), the tabs stay where they are. */
    void setTurn(int turn) {
        for (TextView t : labels.values()) {
            float cur = t.getRotation();
            float d = ((turn - cur) % 360 + 540) % 360 - 180;
            t.animate().rotation(cur + d).setDuration(200).start();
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
        setVertical(vertical);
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
            t.setText(m.label);
            t.setSingleLine(true);
            Style.text(t, ok ? Style.TEXT_LABEL_SP : Style.TEXT_CAPTION_SP,
                    sel ? Style.ON_ACCENT : ok ? Style.TEXT : Style.TEXT_DIM);
            Style.setPressable(tab, sel ? Style.ACCENT : 0x00000000, 12);
            tab.setContentDescription(ok ? c.getString(R.string.mode_desc, m.label)
                    : c.getString(R.string.not_yet_desc, m.label));
        }
    }
}
