package io.github.foadsf.holoscope;

import android.hardware.camera2.CaptureResult;

import java.util.Locale;

/**
 * G-SCALE-0 (docs/GATES.md): what a scale may be used for at this focus. One decision for the live readout, the scale
 * bar, the Measure engine and a photo's metadata; the twin mirrors it (twin_app.scale_gate).
 */
final class ScaleGate {
    /**
     * CALIBRATED: a calibrated plane distance applies here (everything may use the scale). APPROX: only the thin-lens
     * scale, shown live as a marked guide, never a measurement. UNKNOWN: nothing.
     */
    enum Tier { CALIBRATED, APPROX, UNKNOWN }

    /** The tier and, below CALIBRATED, why. */
    static final class Verdict {
        final Tier tier;
        final String reason;

        Verdict(Tier tier, String reason) {
            this.tier = tier;
            this.reason = reason;
        }
    }

    /** How far the "≈" guide may stray from the calibrated focus settings, diopters; its error there is unmeasured. */
    static final double THIN_LENS_MARGIN_D = 1.0;

    private ScaleGate() {
    }

    /**
     * @param focusD            reported focus distance, diopters (NaN when the result has none)
     * @param afManual          autofocus is off: the focus is where the app put it
     * @param afState           CONTROL_AF_STATE of the result, or null
     * @param calibratedD       focus settings with a calibrated plane distance for this camera (empty: uncalibrated)
     * @param minFocusD         LENS_INFO_MINIMUM_FOCUS_DISTANCE (0: fixed focus)
     * @param focusUncalibrated LENS_INFO_FOCUS_DISTANCE_CALIBRATION is UNCALIBRATED
     */
    static Verdict decide(double focusD, boolean afManual, Integer afState, double[] calibratedD, double minFocusD,
                          boolean focusUncalibrated) {
        return decide(focusD, afManual, afState, calibratedD, minFocusD, focusUncalibrated, null);
    }

    /**
     * As above, with G-SCALE-3 and G-SCALE-4: poseStale (Plane.demoteReason), when not null, says the calibrated plane
     * distance does not apply as calibrated (the pose it belongs to is stale, or its plane model's limit), so the
     * scale is at most APPROX, with that reason.
     */
    static Verdict decide(double focusD, boolean afManual, Integer afState, double[] calibratedD, double minFocusD,
                          boolean focusUncalibrated, String poseStale) {
        Verdict v = decideFocus(focusD, afManual, afState, calibratedD, minFocusD, focusUncalibrated);
        return v.tier == Tier.CALIBRATED && poseStale != null ? approx("approximate only: " + poseStale) : v;
    }

    private static Verdict decideFocus(double focusD, boolean afManual, Integer afState, double[] calibratedD,
                                       double minFocusD, boolean focusUncalibrated) {
        if (!(focusD > 0) || Double.isInfinite(focusD)) return unknown("focus at infinity or unknown");
        if (!afManual && (afState == null || (afState != CaptureResult.CONTROL_AF_STATE_FOCUSED_LOCKED
                && afState != CaptureResult.CONTROL_AF_STATE_PASSIVE_FOCUSED)))
            return unknown("autofocus not locked");
        if (calibratedD != null && calibratedD.length > 0) {
            double lo = Double.POSITIVE_INFINITY, hi = Double.NEGATIVE_INFINITY;
            for (double d : calibratedD) {
                if (Calibration.focusMatches(d, focusD)) return new Verdict(Tier.CALIBRATED, null);
                lo = Math.min(lo, d);
                hi = Math.max(hi, d);
            }
            if (focusD < lo - THIN_LENS_MARGIN_D || focusD > hi + THIN_LENS_MARGIN_D)
                return unknown(String.format(Locale.US, "focus %.2f D is outside the calibrated %.2f–%.2f D", focusD,
                        lo, hi));
            return approx(String.format(Locale.US, "approximate only: no calibration at %.2f D", focusD));
        }
        if (focusUncalibrated) return unknown("the lens's focus distances are uncalibrated");
        if (minFocusD > 0 && focusD > minFocusD * 1.05)
            return unknown(String.format(Locale.US, "focus %.2f D is beyond the lens's closest %.2f D", focusD,
                    minFocusD));
        return approx("approximate only: this camera is not calibrated");
    }

    private static Verdict unknown(String why) {
        return new Verdict(Tier.UNKNOWN, why);
    }

    private static Verdict approx(String why) {
        return new Verdict(Tier.APPROX, why);
    }
}
