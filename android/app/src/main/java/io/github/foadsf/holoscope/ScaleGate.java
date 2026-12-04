package io.github.foadsf.holoscope;

import android.hardware.camera2.CaptureResult;

import java.util.Locale;

/**
 * G-SCALE-0 (docs/GATES.md): whether a scale may be shown or recorded at this focus. One decision for the live readout,
 * the scale bar, the Measure engine and a photo's metadata; the twin mirrors it (twin_app.scale_gate_reason).
 */
final class ScaleGate {
    /** How far the "≈" thin-lens scale may stray from the calibrated focus settings, diopters. */
    static final double THIN_LENS_MARGIN_D = 1.0;

    private ScaleGate() {
    }

    /**
     * Null when a scale may be shown, else a short reason.
     *
     * @param focusD            reported focus distance, diopters (NaN when the result has none)
     * @param afManual          autofocus is off: the focus is where the app put it
     * @param afState           CONTROL_AF_STATE of the result, or null
     * @param calibratedD       focus settings with a calibrated plane distance for this camera (empty: uncalibrated)
     * @param calibratedScale   the plane's distance came from one of them (Calibration.apply matched it)
     * @param minFocusD         LENS_INFO_MINIMUM_FOCUS_DISTANCE (0: fixed focus)
     * @param focusUncalibrated LENS_INFO_FOCUS_DISTANCE_CALIBRATION is UNCALIBRATED
     */
    static String reason(double focusD, boolean afManual, Integer afState, double[] calibratedD, boolean calibratedScale,
                         double minFocusD, boolean focusUncalibrated) {
        if (!(focusD > 0) || Double.isInfinite(focusD)) return "focus at infinity or unknown";
        if (!afManual && (afState == null || (afState != CaptureResult.CONTROL_AF_STATE_FOCUSED_LOCKED
                && afState != CaptureResult.CONTROL_AF_STATE_PASSIVE_FOCUSED)))
            return "autofocus not locked";
        if (calibratedD != null && calibratedD.length > 0) {
            if (calibratedScale) return null;
            double lo = Double.POSITIVE_INFINITY, hi = Double.NEGATIVE_INFINITY;
            for (double d : calibratedD) {
                lo = Math.min(lo, d);
                hi = Math.max(hi, d);
            }
            if (focusD < lo - THIN_LENS_MARGIN_D || focusD > hi + THIN_LENS_MARGIN_D)
                return String.format(Locale.US, "focus %.2f D is outside the calibrated %.2f–%.2f D", focusD, lo, hi);
            return null;
        }
        if (focusUncalibrated) return "the lens's focus distances are uncalibrated";
        if (minFocusD > 0 && focusD > minFocusD * 1.05)
            return String.format(Locale.US, "focus %.2f D is beyond the lens's closest %.2f D", focusD, minFocusD);
        return null;
    }
}
