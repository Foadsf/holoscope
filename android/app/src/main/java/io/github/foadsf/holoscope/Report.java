package io.github.foadsf.holoscope;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

/**
 * The automation report, schema holoscope.report/1: report_&lt;run_id&gt;.json in the app's output folder, written
 * atomically (.tmp then rename). The twin model (python/holoscope/twin_app.py) writes the same keys.
 */
public final class Report {
    static final String SCHEMA = "holoscope.report/1";
    final JSONObject root = new JSONObject();
    final JSONObject files = new JSONObject();
    final JSONObject params = new JSONObject();
    final JSONObject timings = new JSONObject();
    final JSONArray warnings = new JSONArray();
    final String runId;

    /**
     * current if it is runId's report, else a detached report that is never written: a worker that outlives its run
     * (the camera was lost, the run timed out) writes there instead of into null or into the next run's report
     * (issue #85).
     */
    static Report of(Report current, String runId) {
        return current != null && current.runId.equals(runId) ? current : new Report(runId, "detached");
    }

    Report(String runId, String action) {
        this.runId = runId;
        try {
            root.put("schema", SCHEMA).put("run_id", runId).put("action", action).put("status", "running")
                    .put("app_version", BuildConfigShim.VERSION).put("files", files).put("params", params)
                    .put("timings_ms", timings).put("warnings", warnings).put("source", SOURCE_AUTOMATED);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    Report put(String k, Object v) {
        try {
            root.put(k, v);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return this;
    }

    Report file(String k, String name) {
        try {
            files.put(k, name);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return this;
    }

    Report param(String k, Object v) {
        try {
            params.put(k, v == null ? JSONObject.NULL : v);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return this;
    }

    Report timing(String k, double ms) {
        try {
            timings.put(k, Math.round(ms * 10) / 10.0);
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return this;
    }

    Report warn(String w) {
        warnings.put(w);
        return this;
    }

    Report status(String s) {
        return put("status", s);
    }

    /**
     * Who started the capture: "user" for the shutter in the app, "automated" for an intent (adb, the bench
     * scripts), including a shutter press that an intent armed. The gallery hides automated captures by default.
     */
    /** A report's "source": the one definition, read by the gallery (ui.GalleryActivity) too. */
    public static final String SOURCE_USER = "user", SOURCE_AUTOMATED = "automated";

    Report source(String s) {
        return put("source", s);
    }

    String source() {
        return root.optString("source", SOURCE_AUTOMATED);
    }

    void write(File dir, String runId) throws IOException {
        writeAtomic(new File(dir, "report_" + runId + ".json"), root.toString().getBytes(StandardCharsets.UTF_8));
    }

    static void writeAtomic(File f, byte[] data) throws IOException {
        File tmp = new File(f.getPath() + ".tmp");
        try (FileOutputStream o = new FileOutputStream(tmp)) {
            o.write(data);
            o.getFD().sync();
        }
        if (!tmp.renameTo(f)) {
            if (!f.delete() || !tmp.renameTo(f)) throw new IOException("rename failed: " + f);
        }
    }

    /** Version without depending on generated BuildConfig (kept in step with build.gradle.kts by a unit test). */
    static final class BuildConfigShim {
        static final String VERSION = "0.1.0";
    }
}
