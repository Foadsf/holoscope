package io.github.foadsf.holoscope;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Per-camera calibration kept on the phone (SharedPreferences "calibration", one JSON value per camera id):
 * the lens (focal length in px at a reference image width, k1, k2) fitted from a ruler photo, and plane distances
 * measured on a truth length at given focus settings. A height applies to a photo taken within FOCUS_MATCH_D of
 * its focus setting (G-SCALE-1: "at that setting").
 */
final class Calibration {
    static final double FOCUS_MATCH_D = 0.02;

    /** A calibrated plane distance at focus a applies at focus b: the one test, for apply, addHeight and ScaleGate. */
    static boolean focusMatches(double a, double b) {
        return Math.abs(a - b) <= FOCUS_MATCH_D;
    }
    private final SharedPreferences prefs;

    Calibration(Context c) {
        prefs = c.getSharedPreferences("calibration", Context.MODE_PRIVATE);
    }

    JSONObject get(String cameraId) {
        try {
            return new JSONObject(prefs.getString(cameraId, "{}"));
        } catch (JSONException e) {
            return new JSONObject();
        }
    }

    void put(String cameraId, JSONObject j) {
        prefs.edit().putString(cameraId, j.toString()).apply();
    }

    void reset(String cameraId) {
        prefs.edit().remove(cameraId).apply();
    }

    void setLens(String cameraId, double fPx, int width, double k1, double k2, String runId) throws JSONException {
        JSONObject j = get(cameraId);
        j.put("lens", new JSONObject().put("f_px", fPx).put("width", width).put("k1", k1).put("k2", k2)
                .put("run_id", runId));
        put(cameraId, j);
    }

    void addHeight(String cameraId, double focusDiopters, double heightMm, String runId) throws JSONException {
        addHeight(cameraId, focusDiopters, heightMm, runId, null);
    }

    /**
     * As above; extra (may be null) adds fields to the stored entry, such as the gravity_ref of an in-app calibration
     * (G-SCALE-4), which G-SCALE-3 then checks at every capture.
     */
    void addHeight(String cameraId, double focusDiopters, double heightMm, String runId, JSONObject extra)
            throws JSONException {
        JSONObject j = get(cameraId);
        JSONArray hs = j.optJSONArray("heights");
        JSONArray out = new JSONArray();
        if (hs != null)
            for (int i = 0; i < hs.length(); i++) {
                JSONObject h = hs.getJSONObject(i);
                if (!focusMatches(h.getDouble("focus_d"), focusDiopters)) out.put(h);
            }
        JSONObject e = new JSONObject().put("focus_d", focusDiopters).put("height_mm", heightMm).put("run_id", runId);
        if (extra != null)
            for (java.util.Iterator<String> k = extra.keys(); k.hasNext(); ) {
                String key = k.next();
                e.put(key, extra.get(key));
            }
        out.put(e);
        j.put("heights", out);
        put(cameraId, j);
    }

    /**
     * The plane normal fitted from the image of a calibration photo (holoscope.calib.fit_pose), with the gravity
     * direction that photo recorded; both unit vectors in the camera frame.
     */
    void setPose(String cameraId, double[] normal, double[] gravityRef, String runId) throws JSONException {
        JSONObject j = get(cameraId);
        j.put("pose", new JSONObject().put("normal", arr(unit(normal))).put("gravity_ref", arr(unit(gravityRef)))
                .put("run_id", runId));
        put(cameraId, j);
    }

    /** The focus settings (diopters) with a calibrated plane distance for this camera; empty when none. */
    double[] heightsD(String cameraId) throws JSONException {
        JSONArray hs = get(cameraId).optJSONArray("heights");
        double[] d = new double[hs == null ? 0 : hs.length()];
        for (int i = 0; i < d.length; i++) d[i] = hs.getJSONObject(i).getDouble("focus_d");
        return d;
    }

    /**
     * Applies the stored lens; the stored plane normal, turned by however gravity has turned in the camera frame
     * since its calibration photo, unless the phone has tilted beyond POSE_STALE_DEG (applyPose); and, if one matches
     * the focus setting, the stored plane distance. Without a stored or a valid normal the plane stays gravity-normal.
     */
    void apply(String cameraId, Plane p, int width, double focusDiopters) throws JSONException {
        JSONObject j = get(cameraId);
        JSONObject lens = j.optJSONObject("lens");
        if (lens != null) {
            p.f = p.lensFocalPx(lens.getDouble("f_px"), lens.getDouble("width"), width);
            p.k1 = lens.getDouble("k1");
            p.k2 = lens.getDouble("k2");
        }
        JSONObject pose = j.optJSONObject("pose");
        if (pose != null) applyPose(p, vec(pose.getJSONArray("normal")), vec(pose.getJSONArray("gravity_ref")));
        JSONArray hs = j.optJSONArray("heights");
        if (hs != null)
            for (int i = 0; i < hs.length(); i++) {
                JSONObject h = hs.getJSONObject(i);
                if (focusMatches(h.getDouble("focus_d"), focusDiopters)) applyHeight(p, h);
            }
    }

    /**
     * G-SCALE-4: above this stored spread a height measured on the gravity-normal plane does not reach CALIBRATED;
     * the unmodelled card tilt shows as the drags' spread there (G-SCALE-1's 0.5 % length tolerance).
     */
    static final double GRAVITY_SPREAD_MAX = 0.005;

    /** Why a "gravity" height with this stored spread cannot be CALIBRATED, or null (also when no spread is stored). */
    static String gravitySpreadLimit(double spread) {
        return spread > GRAVITY_SPREAD_MAX + InAppCalibration.EPS
                ? String.format(java.util.Locale.US, "calibration spread %.2f %% over %.1f %% on the gravity plane",
                100 * spread, 100 * GRAVITY_SPREAD_MAX) : null;
    }

    /**
     * Applies a stored height that matches the focus setting, after the pose (applyPose). G-SCALE-4: a height applies
     * only on the plane model it was measured on (its plane_from). A "gravity" height takes the gravity-normal plane
     * whatever image pose is stored (that pose stays stored, unused for this height) and is checked against its own
     * gravity_ref and its spread; an "image" height needs the image plane in use. A height without plane_from (a
     * computer calibration) applies as before. The height used is recorded in p.heightUsed.
     */
    static void applyHeight(Plane p, JSONObject h) throws JSONException {
        p.heightMm = h.getDouble("height_mm");
        String from = h.optString("plane_from", "");
        double spread = h.optDouble("spread", Double.NaN);
        p.heightUsed = new JSONObject().put("run_id", h.opt("run_id")).put("focus_d", h.getDouble("focus_d"))
                .put("plane_from", from.isEmpty() ? JSONObject.NULL : from).put("spread", Plane.json(spread));
        JSONArray gr = h.optJSONArray("gravity_ref");
        if ("gravity".equals(from)) {
            p.fromImage = false;
            p.poseStale = null;
            p.poseMovedDeg = Double.NaN;
            p.source = "ruler_calibration";
            if (p.gravityDown == null) {
                p.calLimit = "no gravity at capture to check the calibration's pose";
                return;
            }
            p.down = p.gravityDown;
            if (gr != null) heightStale(p, vec(gr));
            p.calLimit = gravitySpreadLimit(spread);
            return;
        }
        p.source = p.fromImage ? "image_calibration" : "ruler_calibration";
        if ("image".equals(from) && !p.fromImage && p.poseStale == null)
            p.calLimit = "calibrated on the image plane, and no image pose applies";
        if (gr != null) heightStale(p, vec(gr));
    }

    /**
     * G-SCALE-3 (docs/GATES.md): beyond this angle between the current gravity and the gravity a stored pose was
     * fitted with, degrees, the phone has tilted and the pose no longer describes the card: it is stale.
     */
    static final double POSE_STALE_DEG = 0.5;

    /** The reason a stored pose is stale after gravity turned by movedDeg, or null while it still applies. */
    static String poseStale(double movedDeg) {
        return movedDeg > POSE_STALE_DEG
                ? String.format(java.util.Locale.US, "pose stale: moved %.2f°", movedDeg) : null;
    }

    /**
     * A stored plane normal n (camera frame) fitted with gravity g0: unless stale (poseStale), the plane takes n turned
     * as gravity turned since. A stale pose leaves the plane gravity-normal and records why. Without gravity at
     * capture nothing is checked and the pose is not applied.
     */
    static void applyPose(Plane p, double[] n, double[] g0) {
        if (p.gravityDown == null) return;
        double[] g1 = unit(p.gravityDown);
        g0 = unit(g0);
        p.poseMovedDeg = Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, dot(g0, g1)))));
        p.poseStale = poseStale(p.poseMovedDeg);
        if (p.poseStale != null) return;
        p.down = rotateLike(g0, g1, unit(n));
        p.fromImage = true;
    }

    /**
     * G-SCALE-3 for a plane distance measured with gravity g0 (an in-app calibration, G-SCALE-4): it belongs to the
     * phone's pose then, so beyond POSE_STALE_DEG it is stale like a pose (the first reason found is kept). Without
     * gravity at capture nothing is checked.
     */
    static void heightStale(Plane p, double[] g0) {
        if (p.gravityDown == null) return;
        double moved = Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, dot(unit(g0), unit(p.gravityDown))))));
        if (Double.isNaN(p.poseMovedDeg)) p.poseMovedDeg = moved;
        if (p.poseStale == null) p.poseStale = poseStale(moved);
    }

    /** n turned by the smallest rotation that takes unit vector a to unit vector b (Rodrigues). */
    static double[] rotateLike(double[] a, double[] b, double[] n) {
        double[] v = cross(a, b);
        double c = dot(a, b);
        if (c <= -1 + 1e-12) return new double[]{-n[0], -n[1], -n[2]};
        double[] vn = cross(v, n);
        double k = dot(v, n) / (1 + c);
        return new double[]{n[0] * c + vn[0] + v[0] * k, n[1] * c + vn[1] + v[1] * k, n[2] * c + vn[2] + v[2] * k};
    }

    static double dot(double[] a, double[] b) {
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    }

    static double[] cross(double[] a, double[] b) {
        return new double[]{a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
    }

    static double[] unit(double[] a) {
        double n = Math.sqrt(dot(a, a));
        if (!(n > 0)) throw new IllegalArgumentException("zero vector");
        return new double[]{a[0] / n, a[1] / n, a[2] / n};
    }

    private static JSONArray arr(double[] a) throws JSONException {
        return new JSONArray().put(a[0]).put(a[1]).put(a[2]);
    }

    private static double[] vec(JSONArray a) throws JSONException {
        return new double[]{a.getDouble(0), a.getDouble(1), a.getDouble(2)};
    }
}
