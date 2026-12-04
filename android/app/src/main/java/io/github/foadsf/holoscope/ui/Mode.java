package io.github.foadsf.holoscope.ui;

import io.github.foadsf.holoscope.R;

/**
 * The capture modes of the mode strip, in strip order. A mode is available only once its feature exists and is wired:
 * the owner of a feature calls {@link MicroscopeScreen#setModeAvailable} when it lands. Until then the tab can be
 * selected and says plainly that the mode is not built yet; the shutter does nothing in it.
 */
public enum Mode {
    LIVE("Live", R.string.mode_live_hint, true),
    PHOTO("Photo", R.string.mode_photo_hint, true),
    STACK("Stack", R.string.mode_stack_hint, false),
    SUPER_RES("Super-res", R.string.mode_superres_hint, false),
    STITCH("Stitch", R.string.mode_stitch_hint, false),
    MEASURE("Measure", R.string.mode_measure_hint, false),
    SURFACE("Surface", R.string.mode_surface_hint, false);

    /** Tab label; also the start of the tab's content description ("Stack mode, not yet available"). */
    public final String label;
    /** One-line description shown when the mode is selected. */
    public final int hint;
    /** Built and wired in this version. */
    final boolean builtIn;

    Mode(String label, int hint, boolean builtIn) {
        this.label = label;
        this.hint = hint;
        this.builtIn = builtIn;
    }
}
