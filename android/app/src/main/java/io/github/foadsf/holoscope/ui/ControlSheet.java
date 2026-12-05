package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.widget.LinearLayout;
import android.widget.ScrollView;

import io.github.foadsf.holoscope.R;

/**
 * The collapsible settings sheet: toggles (AF/MF, AE/ME, light, peaking, zebra, find focus) and sliders (focus,
 * exposure, ISO, zoom). It scrolls when the screen is short; the screen shows it above the mode strip in portrait and
 * as a side panel in landscape.
 */
final class ControlSheet extends ScrollView {
    final Chip af, ae, light, peaking, zebra, findFocus;
    final ValueSlider focus, exposure, iso, zoom;
    /** Stack mode only: how many photos and over what span of focus (StackPlan); shown while Stack is selected. */
    final ValueSlider stackSlices, stackRange;

    interface StackListener {
        void onStackSlices(float fraction);

        void onStackRange(float fraction);
    }

    ControlSheet(Context c, MicroscopeScreen.Listener l, StackListener sl) {
        super(c);
        setFillViewport(false);
        setBackground(Style.rounded(c, Style.SURFACE, 20));
        setVerticalScrollBarEnabled(false);
        LinearLayout col = new LinearLayout(c);
        col.setOrientation(LinearLayout.VERTICAL);
        int p = Style.dp(c, 12);
        col.setPadding(p, p, p, p);

        WrapLayout chips = new WrapLayout(c, Style.dp(c, Style.GAP_DP));
        af = new Chip(c, c.getString(R.string.af), false);
        ae = new Chip(c, c.getString(R.string.ae), false);
        light = new Chip(c, c.getString(R.string.light), true);
        peaking = new Chip(c, c.getString(R.string.peaking), true);
        zebra = new Chip(c, c.getString(R.string.zebra), true);
        findFocus = new Chip(c, c.getString(R.string.find_focus), false);
        af.setOnClickListener(v -> l.onToggleAf());
        ae.setOnClickListener(v -> l.onToggleAe());
        light.setOnClickListener(v -> l.onToggleLight());
        peaking.setOnClickListener(v -> l.onTogglePeaking());
        zebra.setOnClickListener(v -> l.onToggleZebra());
        findFocus.setOnClickListener(v -> l.onFindFocus());
        for (Chip ch : new Chip[]{af, ae, light, peaking, zebra, findFocus}) chips.addView(ch);
        col.addView(chips, new LinearLayout.LayoutParams(-1, -2));

        focus = new ValueSlider(c, c.getString(R.string.focus), l::onFocusFraction);
        exposure = new ValueSlider(c, c.getString(R.string.exposure), l::onExposureFraction);
        iso = new ValueSlider(c, c.getString(R.string.iso), l::onIsoFraction);
        zoom = new ValueSlider(c, c.getString(R.string.zoom), l::onZoomFraction);
        stackSlices = new ValueSlider(c, c.getString(R.string.stack_slices), sl::onStackSlices);
        stackRange = new ValueSlider(c, c.getString(R.string.stack_range), sl::onStackRange);
        stackSlices.setVisibility(GONE);
        stackRange.setVisibility(GONE);
        for (ValueSlider s : new ValueSlider[]{stackSlices, stackRange, focus, exposure, iso, zoom}) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = Style.dp(c, 4);
            col.addView(s, lp);
        }
        addView(col, new LayoutParams(-1, -2));
    }

    void showStack(boolean on, int slices, float spanD) {
        stackSlices.setVisibility(on ? VISIBLE : GONE);
        stackRange.setVisibility(on ? VISIBLE : GONE);
        stackSlices.show(StackPlan.slicesFraction(slices), String.valueOf(slices));
        stackRange.show(StackPlan.spanFraction(spanD), String.format(java.util.Locale.US, "±%.1f D", spanD / 2f));
    }

    void setAf(boolean auto) {
        Context c = getContext();
        af.setText(c.getString(auto ? R.string.af : R.string.mf));
        af.setDescName(c.getString(R.string.af_desc, c.getString(auto ? R.string.auto : R.string.manual)));
    }

    void setAe(boolean auto) {
        Context c = getContext();
        ae.setText(c.getString(auto ? R.string.ae : R.string.me));
        ae.setDescName(c.getString(R.string.ae_desc, c.getString(auto ? R.string.auto : R.string.manual)));
    }
}
