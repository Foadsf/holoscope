package io.github.foadsf.holoscope;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Locale;

/**
 * G-SCALE-0 (d) (docs/GATES.md): at a manual focus, a calibrated scale needs the specimen sharp at the calibrated
 * setting. A bracket of focus steps around D_cal, scored like the focus search, puts the specimen's best focus within
 * SHARP_TOL · D_cal of it or not (a least-squares parabola over the bracket). Pure logic; the twin mirrors it (twin_app.focus_check).
 */
final class FocusCheck {
    /** The scale error equals the relative focus (diopter) error; CALIBRATED claims G-SCALE-1's 0.5 %. */
    static final double SHARP_TOL = 0.005;
    /** Half the bracket, diopters. */
    static final double HALF_RANGE_D = 0.30;
    /** Steps across the bracket, ends included (0.06 D apart). */
    static final int STEPS = 11;
    /** The fitted fall over half the bracket must be at least this many residual RMS: a peak, not noise. */
    static final double NOISE_FACTOR = 3;
    /** Kept steps the check needs: a step without a settled frame is dropped (FocusSearch.settled). */
    static final int MIN_STEPS = 9;

    private FocusCheck() {
    }

    /** One check: where it was made, what it found. */
    static final class Result {
        final String cameraId;
        final double dCal, focusD, peakD, tolD, fitA, fitRms;
        /** Device-frame gravity (accelerometer mean) at the check, or null. */
        final double[] accel;
        final float[] steps;
        final double[] scores;
        final boolean pass;
        final String reason;

        Result(String cameraId, double dCal, double focusD, double[] accel, float[] steps, double[] scores,
               double peakD, double fitA, double fitRms, boolean pass, String reason) {
            this.fitA = fitA;
            this.fitRms = fitRms;
            this.cameraId = cameraId;
            this.dCal = dCal;
            this.focusD = focusD;
            this.accel = accel;
            this.steps = steps;
            this.scores = scores;
            this.peakD = peakD;
            this.tolD = SHARP_TOL * dCal;
            this.pass = pass;
            this.reason = reason;
        }

        double offsetD() {
            return peakD - dCal;
        }

        JSONObject toJson() throws JSONException {
            JSONArray s = new JSONArray(), v = new JSONArray();
            for (int i = 0; i < steps.length && i < scores.length; i++) {
                s.put(steps[i]);
                v.put(scores[i]);
            }
            return new JSONObject().put("d_cal", dCal).put("focus_d", focusD).put("peak_d", Plane.json(peakD))
                    .put("offset_d", Plane.json(offsetD())).put("tol_d", tolD).put("fit_a", Plane.json(fitA))
                    .put("fit_rms", Plane.json(fitRms)).put("steps", s).put("scores", v)
                    .put("pass", pass).put("reason", reason == null ? JSONObject.NULL : reason);
        }
    }

    /** The bracket around dCal, far to near. */
    static float[] bracket(double dCal) {
        return FocusSearch.steps((float) (dCal - HALF_RANGE_D), (float) (dCal + HALF_RANGE_D), STEPS);
    }

    /**
     * Least-squares parabola y = a x² + b x + c over all samples, x = d − mean(d): {vertex (diopters), a, residual
     * RMS}; NaNs with fewer than three samples or a singular fit.
     */
    static double[] fit(float[] d, double[] y) {
        int n = Math.min(d.length, y.length);
        double[] nan = {Double.NaN, Double.NaN, Double.NaN};
        if (n < 3) return nan;
        double m = 0;
        for (int i = 0; i < n; i++) m += d[i];
        m /= n;
        double s1 = 0, s2 = 0, s3 = 0, s4 = 0, t0 = 0, t1 = 0, t2 = 0;
        for (int i = 0; i < n; i++) {
            double x = d[i] - m, x2 = x * x;
            s1 += x;
            s2 += x2;
            s3 += x2 * x;
            s4 += x2 * x2;
            t0 += y[i];
            t1 += x * y[i];
            t2 += x2 * y[i];
        }
        // normal equations [[s4 s3 s2] [s3 s2 s1] [s2 s1 n]] (a b c) = (t2 t1 t0), by Cramer's rule
        double det = det3(s4, s3, s2, s3, s2, s1, s2, s1, n);
        if (det == 0) return nan;
        double a = det3(t2, s3, s2, t1, s2, s1, t0, s1, n) / det;
        double b = det3(s4, t2, s2, s3, t1, s1, s2, t0, n) / det;
        double c = det3(s4, s3, t2, s3, s2, t1, s2, s1, t0) / det;
        double r2 = 0;
        for (int i = 0; i < n; i++) {
            double x = d[i] - m, e = y[i] - (a * x * x + b * x + c);
            r2 += e * e;
        }
        return new double[]{a == 0 ? Double.NaN : m - b / (2 * a), a, Math.sqrt(r2 / n)};
    }

    private static double det3(double a, double b, double c, double d, double e, double f, double g, double h,
                               double i) {
        return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    }

    /**
     * Judges a bracket's scores: the least-squares parabola over them must open downwards, fall over half the
     * bracket by at least NOISE_FACTOR times its residual RMS, and have its vertex inside the bracket and within
     * SHARP_TOL · dCal. Fewer than MIN_STEPS kept steps is "no focus peak".
     */
    static Result evaluate(String cameraId, double dCal, double focusD, double[] accel, float[] steps,
                           double[] scores) {
        double[] f = fit(steps, scores);
        double peak = f[0], a = f[1], rms = f[2];
        int n = Math.min(steps.length, scores.length);
        String why = null;
        if (n < MIN_STEPS || !(a < 0) || !(peak > steps[0] && peak < steps[n - 1])
                || -a * HALF_RANGE_D * HALF_RANGE_D < NOISE_FACTOR * rms) {
            why = String.format(Locale.US, "no focus peak within ±%.2f D of %.2f D", HALF_RANGE_D, dCal);
            if (!(a < 0)) peak = Double.NaN;
        } else if (Math.abs(peak - dCal) > SHARP_TOL * dCal + InAppCalibration.EPS) {
            why = String.format(Locale.US, "not sharp at %.2f D: best focus %.2f D (%s D, at most ±%.3f D)", dCal,
                    peak, signed(peak - dCal), SHARP_TOL * dCal);
        }
        return new Result(cameraId, dCal, focusD, accel, steps, scores, peak, a, rms, why == null, why);
    }

    private static String signed(double v) {
        return (v < 0 ? "−" : "+") + String.format(Locale.US, "%.3f", Math.abs(v));
    }

    /**
     * Why a calibrated height at dCal may not be CALIBRATED here for want of a check, or null when it may. Autofocus
     * locked needs none (afManual false). A check counts for this camera, at a setting within FOCUS_MATCH_D of the one
     * it was made at and of dCal, while gravity has turned no more than POSE_STALE_DEG since.
     */
    static String limit(Result check, String cameraId, double dCal, double focusD, boolean afManual,
                        double[] accel) {
        if (!afManual) return null;
        String none = String.format(Locale.US, "focus not checked at %.2f D", dCal);
        if (check == null || !check.cameraId.equals(cameraId) || !Calibration.focusMatches(check.dCal, dCal)
                || !Calibration.focusMatches(check.focusD, focusD)) return none;
        if (check.accel != null && accel != null) {
            double moved = Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, cos(check.accel, accel)))));
            if (moved > Calibration.POSE_STALE_DEG)
                return String.format(Locale.US, "focus check stale: moved %.2f° since", moved);
        }
        return check.pass ? null : check.reason;
    }

    private static double cos(double[] a, double[] b) {
        double ab = a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
        double na = Math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]);
        double nb = Math.sqrt(b[0] * b[0] + b[1] * b[1] + b[2] * b[2]);
        return na > 0 && nb > 0 ? ab / (na * nb) : 1;
    }
}
