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
    String source = "focus_model";  // or "ruler_calibration" (gravity normal), "image_calibration" (image normal)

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
                .put("height_mm", json(heightMm));
    }

    static Object json(double v) {
        return Double.isNaN(v) || Double.isInfinite(v) ? JSONObject.NULL : (Object) v;
    }
}
