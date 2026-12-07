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
    /** Fine focus steps under the Focus slider (issue #126): the slider cannot set a calibrated focus to 0.02 D. */
    final Chip farther, nearer;
    /** Stack mode only: how many photos and over what span of focus (StackPlan); shown while Stack is selected. */
    final ValueSlider stackSlices, stackRange;

    /** Photo mode only: what the shutter saves (PhotoFormat), shown while Photo is selected. */
    final Chip fmtPhoto, fmtRaw, fmtHdr, sharpen;
    private final WrapLayout formats;

    interface FormatListener {
        void onPhotoFormat(int format);
    }

    interface StackListener {
        void onStackSlices(float fraction);

        void onStackRange(float fraction);
    }

    ControlSheet(Context c, MicroscopeScreen.Listener l, StackListener sl, FormatListener fl) {
        super(c);
        setFillViewport(false);
        setBackground(Style.rounded(c, Style.SURFACE, 20));
        setVerticalScrollBarEnabled(false);
        LinearLayout col = new LinearLayout(c);
        col.setOrientation(LinearLayout.VERTICAL);
        int p = Style.dp(c, 12);
        col.setPadding(p, p, p, p);

        formats = new WrapLayout(c, Style.dp(c, Style.GAP_DP));
        fmtPhoto = new Chip(c, c.getString(R.string.format_photo), true);
        fmtRaw = new Chip(c, c.getString(R.string.format_raw), true);
        fmtHdr = new Chip(c, c.getString(R.string.format_hdr), true);
        Chip[] fc = {fmtPhoto, fmtRaw, fmtHdr};
        for (int i = 0; i < fc.length; i++) {
            final int f = i;
            fc[i].setDescName(c.getString(R.string.format_desc, fc[i].label()));
            fc[i].setOnClickListener(v -> fl.onPhotoFormat(f));
            formats.addView(fc[i]);
        }
        sharpen = new Chip(c, c.getString(R.string.sharpen), true);
        sharpen.setOnClickListener(v -> fl.onPhotoFormat(PhotoFormat.TOGGLE_SHARPEN));
        formats.addView(sharpen);
        formats.setVisibility(GONE);
        LinearLayout.LayoutParams flp = new LinearLayout.LayoutParams(-1, -2);
        flp.bottomMargin = Style.dp(c, 8);
        col.addView(formats, flp);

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
        farther = new Chip(c, c.getString(R.string.focus_farther), false);
        farther.setDescName(c.getString(R.string.focus_farther_desc));
        farther.setOnClickListener(v -> l.onFocusNudge(-1));
        nearer = new Chip(c, c.getString(R.string.focus_nearer), false);
        nearer.setDescName(c.getString(R.string.focus_nearer_desc));
        nearer.setOnClickListener(v -> l.onFocusNudge(+1));
        LinearLayout nudge = new LinearLayout(c);
        nudge.setGravity(android.view.Gravity.END);
        nudge.addView(farther);
        LinearLayout.LayoutParams np = new LinearLayout.LayoutParams(-2, -2);
        np.leftMargin = Style.dp(c, Style.GAP_DP);
        nudge.addView(nearer, np);
        for (ValueSlider s : new ValueSlider[]{stackSlices, stackRange, focus, exposure, iso, zoom}) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = Style.dp(c, 4);
            col.addView(s, lp);
            if (s == focus) col.addView(nudge, new LinearLayout.LayoutParams(-1, -2));
        }
        addView(col, new LayoutParams(-1, -2));
    }

    /** The format row: shown in Photo mode; RAW and HDR enabled only where the camera captures RAW. */
    void showFormat(boolean on, int format, boolean rawOk, boolean sharpenOn) {
        formats.setVisibility(on ? VISIBLE : GONE);
        fmtPhoto.setOn(format == PhotoFormat.PHOTO);
        fmtRaw.setOn(format == PhotoFormat.RAW);
        fmtHdr.setOn(format == PhotoFormat.HDR);
        fmtRaw.setEnabled(rawOk);
        fmtHdr.setEnabled(rawOk);
        sharpen.setOn(sharpenOn);
        sharpen.setEnabled(format == PhotoFormat.RAW);  // it acts on RAW's photo only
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
