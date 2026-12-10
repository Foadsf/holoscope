package io.github.foadsf.holoscope;

import android.content.Intent;

import java.io.File;

/**
 * Headless actions of the capture engine (adb: am start ... --es action raw_burst ...). MainActivity hands every
 * action it does not know to run(); the actions report through the same holoscope.report/1 file as the others.
 * The UI reaches the same features through CameraController and these runners.
 */
final class CaptureActions {
    /** What a capture action needs from the activity that owns the camera and the report. */
    interface Host {
        CameraController cam();

        File outDir();

        /** Starts a run: a new Report for (runId, action) becomes current. */
        void begin(String runId, String action);

        /** runId's report while it runs; afterwards a detached one (Report.of), never null (issue #85). */
        Report report(String runId);

        /** Ends run runId with this status and writes its report (call on the UI thread); ignored once it has ended. */
        void finishRun(String runId, String status);

        void setStatus(String s);

        /** A status line that stays until the next one or the run's end (progress of a run the user started). */
        void progress(String s);

        /** Runs r on the UI thread. */
        void ui(Runnable r);

        /** runId's cancel/commit gate while it runs; a fresh one, never cancelled, once it has ended (issue #124). */
        RunGate gate(String runId);

        /** The share done of runId, when its length is known (0..1); NaN: unknown (issue #124). Any thread. */
        void fraction(String runId, float f);
    }

    static final String[] ACTIONS = {"raw_burst", "noise_cal", "record", "led_interleave", "imu_burst", "focus_stack",
            "super_res"};

    private final Host host;

    CaptureActions(Host host) {
        this.host = host;
    }

    /** The activity's host, for UI-started runs that use the same report plumbing (SurfaceMode). */
    Host host() {
        return host;
    }

    static boolean handles(String action) {
        for (String a : ACTIONS) if (a.equals(action)) return true;
        return false;
    }

    /** Runs action if it is a capture-engine action; false otherwise (the caller reports it as unknown). */
    boolean run(String action, String runId, Intent it) {
        switch (action) {
            case "raw_burst":
                new RawBurst(host, runId, it).start();
                return true;
            case "noise_cal":
                new NoiseCal(host, runId, it).start();
                return true;
            case "record":
            case "led_interleave":
            case "imu_burst":
                new CaptureRecord(host.cam().context(), host, runId, action, it).start();
                return true;
            case "focus_stack":
                new FocusStack(host.cam().context(), host, runId, it).start();
                return true;
            case "super_res":
                new SuperRes(host, runId, it).start();
                return true;
            default:
                return false;
        }
    }

    /** A numeric extra given as --ei, --el, --ef, --ed or --es; dflt when absent or unreadable. */
    static double num(Intent it, String key, double dflt) {
        Object v = it == null || it.getExtras() == null ? null : it.getExtras().get(key);
        if (v instanceof Number) return ((Number) v).doubleValue();
        if (v instanceof String) {
            try {
                return Double.parseDouble((String) v);
            } catch (NumberFormatException ignored) {
                return dflt;
            }
        }
        return dflt;
    }

    static boolean bool(Intent it, String key, boolean dflt) {
        Object v = it == null || it.getExtras() == null ? null : it.getExtras().get(key);
        if (v instanceof Boolean) return (Boolean) v;
        if (v instanceof String) return "true".equalsIgnoreCase((String) v) || "1".equals(v);
        return dflt;
    }

    /** "a,b,c" -> doubles; null, empty, or any unparseable element -> dflt (AN-2: a malformed list extra used to
     * throw NumberFormatException on the UI thread and kill the activity). Pure; unit-tested via parseList. */
    static double[] list(Intent it, String key, double[] dflt) {
        return parseList(it == null ? null : it.getStringExtra(key), dflt);
    }

    /** The parsing behind list(), on the raw extra string. */
    static double[] parseList(String s, double[] dflt) {
        if (s == null || s.trim().isEmpty()) return dflt;
        String[] p = s.split(",");
        double[] out = new double[p.length];
        try {
            for (int i = 0; i < p.length; i++) out[i] = Double.parseDouble(p[i].trim());
        } catch (NumberFormatException e) {
            return dflt;
        }
        return out;
    }
}
