package io.github.foadsf.holoscope;

import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * G-SCALE-4 (docs/GATES.md): whether drags on a ruler in view, each with its entered length, make a calibrated plane
 * distance. Pure arithmetic over what the live plane model measured; the twin mirrors it (twin_app.in_app_calibration).
 */
final class InAppCalibration {
    static final int MIN_DRAGS = 3;
    static final double MIN_SEGMENT_PX = 300;
    /** (max - min) / median of the drags' plane distances. */
    static final double CAL_AGREE = 0.010;
    /** |median / thin-lens plane distance - 1|. */
    static final double CAL_PRIOR = 0.20;
    static final double EPS = 1e-12;

    private InAppCalibration() {
    }

    /** One drag: its entered length, its length on the plane model at unit plane distance, its length in stream px. */
    static final class Drag {
        final double lengthMm, unitMm, px, focusD;

        Drag(double lengthMm, double unitMm, double px, double focusD) {
            this.lengthMm = lengthMm;
            this.unitMm = unitMm;
            this.px = px;
            this.focusD = focusD;
        }
    }

    static final class Result {
        boolean accepted;
        /** Which condition refused it; null when accepted. */
        String reason;
        double heightMm = Double.NaN, spread = Double.NaN, focusD = Double.NaN;
        double[] heights = new double[0];
    }

    /**
     * @param afManual     autofocus is off for every drag
     * @param thinHeightMm thin-lens plane distance at the drags' focus (1000 / D * cos tilt)
     */
    static Result evaluate(List<Drag> drags, boolean afManual, double thinHeightMm) {
        Result r = new Result();
        if (drags.size() < MIN_DRAGS) return refuse(r, String.format(Locale.US, "needs at least %d drags, got %d",
                MIN_DRAGS, drags.size()));
        if (!afManual) return refuse(r, "needs a manual focus (autofocus is on)");
        r.focusD = drags.get(0).focusD;
        double[] h = new double[drags.size()];
        boolean twoLengths = false;
        for (int i = 0; i < h.length; i++) {
            Drag d = drags.get(i);
            if (!Calibration.focusMatches(d.focusD, r.focusD))
                return refuse(r, String.format(Locale.US, "drags at more than one focus setting (%.2f and %.2f D)",
                        r.focusD, d.focusD));
            if (!(d.px >= MIN_SEGMENT_PX))
                return refuse(r, String.format(Locale.US, "drag %d is %.0f px; each needs at least %.0f px", i + 1,
                        d.px, MIN_SEGMENT_PX));
            if (!(d.lengthMm > 0) || !(d.unitMm > 0))
                return refuse(r, String.format(Locale.US, "drag %d has no length on the plane", i + 1));
            if (Math.abs(d.lengthMm - drags.get(0).lengthMm) > 1e-9 * d.lengthMm) twoLengths = true;
            h[i] = d.lengthMm / d.unitMm;
        }
        r.heights = h;
        if (!twoLengths) return refuse(r, "needs at least two different lengths");
        double[] s = h.clone();
        Arrays.sort(s);
        double median = s.length % 2 == 1 ? s[s.length / 2] : 0.5 * (s[s.length / 2 - 1] + s[s.length / 2]);
        r.spread = (s[s.length - 1] - s[0]) / median;
        r.heightMm = median;
        if (r.spread > CAL_AGREE + EPS)
            return refuse(r, String.format(Locale.US, "the drags disagree by %.2f %% (at most %.1f %%): check the "
                    + "lengths entered", 100 * r.spread, 100 * CAL_AGREE));
        if (!(thinHeightMm > 0)) return refuse(r, "no thin-lens plane distance to check against");
        double off = median / thinHeightMm - 1;
        if (Math.abs(off) > CAL_PRIOR + EPS)
            return refuse(r, String.format(Locale.US, "the plane distance %.1f mm is %+.0f %% from the thin lens's "
                    + "%.1f mm (at most %.0f %%): check the units", median, 100 * off, thinHeightMm, 100 * CAL_PRIOR));
        r.accepted = true;
        return r;
    }

    /**
     * The drags as measured now, each at the focus it was added at (focusesD[i]); null keeps the measured focus, as
     * for a scripted calibration, whose drags are all taken at once (issue #127).
     */
    static List<Drag> atFocus(List<Drag> measured, double[] focusesD) {
        if (focusesD == null) return measured;
        List<Drag> out = new java.util.ArrayList<>(measured.size());
        for (int i = 0; i < measured.size(); i++) {
            Drag d = measured.get(i);
            double f = i < focusesD.length && !Double.isNaN(focusesD[i]) ? focusesD[i] : d.focusD;
            out.add(new Drag(d.lengthMm, d.unitMm, d.px, f));
        }
        return out;
    }

    private static Result refuse(Result r, String why) {
        r.accepted = false;
        r.reason = why;
        return r;
    }
}
