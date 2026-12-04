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
        JSONObject j = get(cameraId);
        JSONArray hs = j.optJSONArray("heights");
        JSONArray out = new JSONArray();
        if (hs != null)
            for (int i = 0; i < hs.length(); i++) {
                JSONObject h = hs.getJSONObject(i);
                if (Math.abs(h.getDouble("focus_d") - focusDiopters) > FOCUS_MATCH_D) out.put(h);
            }
        out.put(new JSONObject().put("focus_d", focusDiopters).put("height_mm", heightMm).put("run_id", runId));
        j.put("heights", out);
        put(cameraId, j);
    }

    /** Applies the stored lens and, if one matches the focus setting, the stored plane distance. */
    void apply(String cameraId, Plane p, int width, double focusDiopters) throws JSONException {
        JSONObject j = get(cameraId);
        JSONObject lens = j.optJSONObject("lens");
        if (lens != null) {
            p.f = lens.getDouble("f_px") * width / lens.getDouble("width");
            p.k1 = lens.getDouble("k1");
            p.k2 = lens.getDouble("k2");
        }
        JSONArray hs = j.optJSONArray("heights");
        if (hs != null)
            for (int i = 0; i < hs.length(); i++) {
                JSONObject h = hs.getJSONObject(i);
                if (Math.abs(h.getDouble("focus_d") - focusDiopters) <= FOCUS_MATCH_D) {
                    p.heightMm = h.getDouble("height_mm");
                    p.source = "ruler_calibration";
                }
            }
    }
}
