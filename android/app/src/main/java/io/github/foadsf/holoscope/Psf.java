package io.github.foadsf.holoscope;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * The measured lens blur per phone, camera and focus distance (assets/psf.json, overridden by psf.json in the app's
 * folder): a radially symmetric Gaussian of sigma full-resolution pixels. A shot is sharpened against the entry
 * nearest its focus distance within MAX_DIOPTERS; further away the blur was not measured, and the shot is not
 * sharpened. Pure apart from reading the JSON it is given.
 */
final class Psf {
    /** How far (diopters) from a measured focus distance its blur still stands for the shot's. */
    static final double MAX_DIOPTERS = 0.5;

    final double sigmaPx, focusD;
    final String source;

    private Psf(double sigmaPx, double focusD, String source) {
        this.sigmaPx = sigmaPx;
        this.focusD = focusD;
        this.source = source;
    }

    /** The entry for (model, camera) nearest focusD within MAX_DIOPTERS, or null. */
    static Psf lookup(String json, String model, String camera, double focusD) {
        if (json == null || Double.isNaN(focusD)) return null;
        try {
            JSONArray e = new JSONObject(json).getJSONArray("entries");
            Psf best = null;
            for (int i = 0; i < e.length(); i++) {
                JSONObject o = e.getJSONObject(i);
                if (!o.optString("model").equals(model) || !o.optString("camera").equals(camera)) continue;
                double d = o.getDouble("focus_d"), s = o.getDouble("sigma_px");
                if (!(s > 0) || Math.abs(d - focusD) > MAX_DIOPTERS) continue;
                if (best == null || Math.abs(d - focusD) < Math.abs(best.focusD - focusD))
                    best = new Psf(s, d, o.optString("source"));
            }
            return best;
        } catch (JSONException ex) {
            return null;
        }
    }
}
