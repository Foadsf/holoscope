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

        Report report();

        /** Ends the current run with this status and writes its report (call on the UI thread). */
        void finishRun(String status);

        void setStatus(String s);

        /** Runs r on the UI thread. */
        void ui(Runnable r);
    }

    static final String[] ACTIONS = {"raw_burst", "noise_cal", "record", "led_interleave", "imu_burst", "focus_stack",
            "light_interleave"};

    private final Host host;

    CaptureActions(Host host) {
        this.host = new Logged(host);
    }

    /** The activity's host, plus what every capture run logs: the ambient light level (report block "ambient"). */
    private static final class Logged implements Host {
        private final Host h;
        private Ambient ambient;

        Logged(Host h) {
            this.h = h;
        }

        @Override
        public CameraController cam() {
            return h.cam();
        }

        @Override
        public File outDir() {
            return h.outDir();
        }

        @Override
        public void begin(String runId, String action) {
            h.begin(runId, action);
            if (ambient != null) ambient.stop();
            ambient = Ambient.start(h.cam() == null ? null : h.cam().context());
        }

        @Override
        public Report report() {
            return h.report();
        }

        @Override
        public void finishRun(String status) {
            Report r = h.report();
            if (ambient != null) {
                org.json.JSONObject a = ambient.stop();
                ambient = null;
                if (r != null) r.put("ambient", a);
            }
            h.finishRun(status);
        }

        @Override
        public void setStatus(String s) {
            h.setStatus(s);
        }

        @Override
        public void ui(Runnable r) {
            h.ui(r);
        }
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
            case "light_interleave":
                new CaptureRecord(host.cam().context(), host, runId, action, it).start();
                return true;
            case "focus_stack":
                new FocusStack(host.cam().context(), host, runId, it).start();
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

    /** "a,b,c" -> doubles; null or empty -> dflt. */
    static double[] list(Intent it, String key, double[] dflt) {
        String s = it == null ? null : it.getStringExtra(key);
        if (s == null || s.trim().isEmpty()) return dflt;
        String[] p = s.split(",");
        double[] out = new double[p.length];
        for (int i = 0; i < p.length; i++) out[i] = Double.parseDouble(p[i].trim());
        return out;
    }
}
