package io.github.foadsf.holoscope;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * The object-plane model of one image (core measure.hpp; docs/MEASURE.md): radial distortion, focal length in px,
 * gravity in the camera frame and the plane's distance along gravity. Every computation goes through the core's C ABI,
 * so the app, the host tools and the tests use the same arithmetic.
 */
final class Plane {
    double k1, k2, cx, cy, norm, f, heightMm;
    double[] down = {0, 0, 1};
    /** Gravity in the camera frame from the accelerometer, or null; down is this unless a stored pose applies. */
    double[] gravityDown;
    /** The plane normal came from a calibration photo's image (Calibration.setPose), turned with gravity. */
    boolean fromImage;
    /** Angle gravity has turned in the camera frame since that calibration photo, degrees (NaN without a pose). */
    double poseMovedDeg = Double.NaN;
    /** Why a stored pose was not used (G-SCALE-3: "pose stale: moved X°"), or null. */
    String poseStale;
    /** Why the calibrated height used cannot be CALIBRATED on this plane model (G-SCALE-4), or null. */
    String calLimit;
    /** The stored height used (Calibration.applyHeight: run_id, focus_d, plane_from, spread), or null. */
    org.json.JSONObject heightUsed;

    /** Why the calibrated height used is not confirmed sharp here (G-SCALE-0 (d), FocusCheck.limit), or null. */
    String sharpLimit;
    /** The focus check that applied to the calibrated height used (FocusCheck.Result.toJson), or null. */
    org.json.JSONObject focusCheck;

    /** The reason a calibrated scale is at most APPROX here (ScaleGate.decide), or null: the pose first. */
    String demoteReason() {
        return poseStale != null ? poseStale : calLimit != null ? calLimit : sharpLimit;
    }

    /** The reported focus distance this model was made at, diopters (NaN when unknown). */
    double focusD = Double.NaN;
    String source = "focus_model";  // or "ruler_calibration" (gravity normal), "image_calibration" (image normal)
    /** Why no scale may be shown or recorded for this image (ScaleGate, G-SCALE-0), or null when one may. */
    ScaleGate.Verdict scale = new ScaleGate.Verdict(ScaleGate.Tier.UNKNOWN, "not decided");

    /** G-SCALE-0: a measurement (photo um_per_px, plane distance, Measure length) may use this model. */
    boolean calibratedScale() {
        return scale.tier == ScaleGate.Tier.CALIBRATED;
    }
    /** Stream px per active-array px, and the array's width, when the stream's field on the sensor is known (forField). */
    double streamScale = Double.NaN;
    int arrayW;

    /**
     * The part of the active array (px) a w x h stream shows: the crop region ({left, top, width, height} in
     * active-array px; the whole array when null) cut to the stream's aspect about its centre, as Camera2 fits every
     * output into the crop region. Returns {left, top, width, height}.
     */
    static double[] streamField(int[] crop, int activeW, int activeH, int w, int h) {
        double l = 0, t = 0, cw = activeW, ch = activeH;
        if (crop != null && crop[2] > 0 && crop[3] > 0) {
            l = crop[0];
            t = crop[1];
            cw = crop[2];
            ch = crop[3];
        }
        double a = w / (double) h;
        if (cw / ch > a) {
            double nw = ch * a;
            l += (cw - nw) / 2;
            cw = nw;
        } else {
            double nh = cw / a;
            t += (ch - nh) / 2;
            ch = nh;
        }
        return new double[]{l, t, cw, ch};
    }

    /**
     * The plane geometry of a w x h stream that shows {@code field} (streamField) of an activeW x activeH array whose
     * focal length is fArrayPx array px: principal point and distortion centre at the array's centre, distortion
     * normalised by the array's half-diagonal (as on the full-field calibration photo), all in this stream's px. A
     * zoom crop thus scales the focal length and the distortion radius alike. With no crop and the array's aspect it
     * is forImage(w, h, fArrayPx * w / activeW).
     */
    static Plane forField(int w, int h, double[] field, int activeW, int activeH, double fArrayPx) {
        Plane p = new Plane();
        double s = w / field[2];
        p.streamScale = s;
        p.arrayW = activeW;
        p.cx = (activeW / 2.0 - field[0]) * s - 0.5;
        p.cy = (activeH / 2.0 - field[1]) * s - 0.5;
        p.norm = 0.5 * Math.hypot(activeW, activeH) * s;
        p.f = fArrayPx * s;
        return p;
    }

    /**
     * Focal length in this plane's px of a lens calibrated as fCal px on a full-field photo wCal px wide: through the
     * stream's field when known, else (no field: an old caller) by width alone, which ignores any zoom crop.
     */
    double lensFocalPx(double fCal, double wCal, int width) {
        return !Double.isNaN(streamScale) && arrayW > 0 ? fCal * arrayW / wCal * streamScale : fCal * width / wCal;
    }

    static Plane forImage(int w, int h, double fPx) {
        Plane p = new Plane();
        p.cx = (w - 1) / 2.0;
        p.cy = (h - 1) / 2.0;
        p.norm = 0.5 * Math.hypot(w, h);
        p.f = fPx;
        return p;
    }

    double[] params() {
        return new double[]{k1, k2, cx, cy, norm, f, down[0], down[1], down[2], heightMm};
    }

    /** Plane mm of image points (x, y interleaved); null without the native library. */
    double[] map(double... xy) {
        return Native.LOADED ? Native.planeMap(params(), xy) : null;
    }

    /** distance() as if the plane were at plane distance h (mm): lengths scale with it; null-safe like map(). */
    double distanceAtHeight(double h, double x0, double y0, double x1, double y1) {
        if (!Native.LOADED) return Double.NaN;
        double[] a = params();
        a[9] = h;
        double[] q = Native.planeMap(a, new double[]{x0, y0, x1, y1});
        return q == null ? Double.NaN : Math.hypot(q[2] - q[0], q[3] - q[1]);
    }

    double distance(double x0, double y0, double x1, double y1) {
        double[] q = map(x0, y0, x1, y1);
        return q == null ? Double.NaN : Math.hypot(q[2] - q[0], q[3] - q[1]);
    }

    /** Object size of one pixel at (x, y), micrometres, along the image x and y axes. */
    double[] umPerPx(double x, double y) {
        return new double[]{500 * distance(x - 1, y, x + 1, y), 500 * distance(x, y - 1, x, y + 1)};
    }

    double tiltDeg() {
        double n = Math.sqrt(down[0] * down[0] + down[1] * down[1] + down[2] * down[2]);
        return Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, down[2] / n))));
    }

    /**
     * Thin-lens defaults when nothing is calibrated: focal length v / pitch with v the image distance at the reported
     * focus, and the plane at the focus distance u along the optical axis, i.e. u * cos(tilt) along gravity. Reported
     * focus distances carry the lens's calibration bias, so this scale is marked approximate.
     */
    static double thinLensFocalPx(double focalMm, double pitchUm, double focusDiopters) {
        double v = focusDiopters > 0 ? 1.0 / (1.0 / focalMm - focusDiopters / 1000.0) : focalMm;
        if (!(v > 0) || Double.isInfinite(v)) v = focalMm;
        return v * 1000.0 / pitchUm;
    }

    /** Unknown values (no focal length, focus at infinity: no plane distance) are JSON null; JSON has no NaN. */
    JSONObject toJson() throws JSONException {
        return new JSONObject().put("k1", k1).put("k2", k2).put("cx", cx).put("cy", cy).put("norm", norm)
                .put("f", json(f)).put("down", new JSONArray().put(json(down[0])).put(json(down[1])).put(json(down[2])))
                .put("height_mm", json(calibratedScale() ? heightMm : Double.NaN));  // G-SCALE-0: measured only
    }

    static Object json(double v) {
        return Double.isNaN(v) || Double.isInfinite(v) ? JSONObject.NULL : (Object) v;
    }
}
