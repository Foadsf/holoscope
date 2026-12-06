package io.github.foadsf.holoscope;

import android.content.Context;
import android.content.Intent;
import android.hardware.SensorManager;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.os.SystemClock;
import android.util.Size;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Action focus_stack: n analysis frames (luma) at n focus distances evenly spaced from lo to hi diopters, at a held
 * exposure and ISO with AF, AE and OIS off, each taken once the lens reports STATIONARY at the requested distance,
 * into capture_&lt;run&gt;.mcap with the IMU (depth from focus).
 *
 * <pre>
 * --es action focus_stack [--ei n 16] [--ef lo 0] [--ef hi MIN_FOCUS] [--ei per_slice 1]
 *     [--ei exposure_us E --ei iso I] [--ez torch false] [--ez imu true]
 * </pre>
 * The report's stack block lists per slice the requested focus, the focus and lens state of the last result before
 * its frame was taken, and whether it settled (3 consecutive results within 0.05 D and stationary, 1.5 s at most);
 * each frame's own focus and lens state are in its header.
 */
final class FocusStack {
    private static final long SETTLE_TIMEOUT_MS = 1500;
    private static final float TOLERANCE_D = 0.05f;
    private final CaptureActions.Host host;
    private final String runId;
    private final Intent it;
    private final Context ctx;

    FocusStack(Context ctx, CaptureActions.Host host, String runId, Intent it) {
        this.ctx = ctx;
        this.host = host;
        this.runId = runId;
        this.it = it;
    }

    void start() {
        host.begin(runId, "focus_stack");
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        final CameraController.Controls c = cam.controls;
        if (!cam.manualFocus()) {
            rep.warn("this camera has no manual focus");
            host.finishRun(runId, "failed");
            return;
        }
        final int n = Math.max(2, (int) CaptureActions.num(it, "n", 16));
        final int perSlice = Math.max(1, (int) CaptureActions.num(it, "per_slice", 1));
        final float lo = (float) CaptureActions.num(it, "lo", 0);
        final float hi = (float) CaptureActions.num(it, "hi", cam.minFocusDiopters());
        final boolean imu = CaptureActions.bool(it, "imu", true);
        double eUs = CaptureActions.num(it, "exposure_us", -1), iso = CaptureActions.num(it, "iso", -1);
        TotalCaptureResult last = cam.lastResult();
        final boolean savedOis = c.ois;
        c.torch = CaptureActions.bool(it, "torch", false);
        c.ledPeriod = 0;
        c.linearTonemap = false;
        c.ois = false;
        if (eUs > 0 && iso > 0) {
            c.aeAuto = false;
            c.exposureNs = (long) (eUs * 1000);
            c.iso = (int) iso;
        } else {
            Long e = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Integer s = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
            if (e != null && s != null) {
                c.aeAuto = false;
                c.exposureNs = e;
                c.iso = s;
            }
        }
        c.afAuto = false;
        rep.param("n", n).param("lo", lo).param("hi", hi).param("per_slice", perSlice).param("imu", imu)
                .param("exposure_us", c.aeAuto ? -1 : c.exposureNs / 1000.0)
                .param("applied_exposure_us", c.aeAuto ? -1 : cam.appliedExposure(c.exposureNs) / 1000.0)
                .param("iso", c.aeAuto ? -1 : c.iso).param("torch", c.torch).param("ois", false)
                .param("awb", "auto (luma frames)");
        Size s = cam.analysisSize();
        if (s == null) {
            rep.warn("no analysis stream to record");
            c.ois = savedOis;
            host.finishRun(runId, "failed");
            return;
        }
        final String name = "capture_" + runId + ".mcap";
        final Recorder rec;
        try {
            CameraManager cm = (CameraManager) ctx.getSystemService(Context.CAMERA_SERVICE);
            JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
            JSONObject session = new JSONObject().put("schema", "holoscope.session/1").put("mode", "focus_stack")
                    .put("run_id", runId).put("size", s.getWidth() + "x" + s.getHeight())
                    .put("controls", new JSONObject().put("exposure_ns", cam.appliedExposure(c.exposureNs))
                            .put("iso", c.iso).put("lo", lo).put("hi", hi).put("n", n));
            rec = new Recorder(new File(host.outDir(), name).getPath(), dev.toString(), session.toString(), runId);
        } catch (Exception e) {
            rep.warn("recorder: " + e);
            c.ois = savedOis;
            host.finishRun(runId, "failed");
            return;
        }
        if (!rec.isOpen()) {
            rep.warn("capture file could not be opened");
            c.ois = savedOis;
            host.finishRun(runId, "failed");
            return;
        }
        if (imu) rec.startImu((SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE));
        host.setStatus("focus stack…");
        new Thread(() -> run(rec, name, n, perSlice, lo, hi, savedOis), "focus_stack").start();
    }

    /** Where the lens ended up after settleAt: the last result's focus and lens state, settled or not, and how long. */
    static final class Settle {
        Float focusD;
        Integer lensState;
        boolean settled;
        long ms;
    }

    /**
     * Sets manual focus d and waits until 3 consecutive new results report it (within 0.05 D) with the lens
     * stationary, 1.5 s at most. Blocks the calling thread; used by this action and by Stack mode.
     */
    static Settle settleAt(CameraController cam, float d) {
        cam.controls.afAuto = false;
        cam.controls.focusDiopters = d;
        cam.applyControls();
        long ts = SystemClock.elapsedRealtime();
        int good = 0;
        TotalCaptureResult r = null;
        long seen = Long.MIN_VALUE;
        while (good < 3 && SystemClock.elapsedRealtime() - ts < SETTLE_TIMEOUT_MS) {
            SystemClock.sleep(10);
            r = cam.lastResult();
            Long fts = r == null ? null : r.get(CaptureResult.SENSOR_TIMESTAMP);
            if (fts == null || fts == seen) continue;
            seen = fts;
            Float fd = r.get(CaptureResult.LENS_FOCUS_DISTANCE);
            Integer ls = r.get(CaptureResult.LENS_STATE);
            boolean at = fd != null && Math.abs(fd - d) <= TOLERANCE_D
                    && (ls == null || ls == CaptureResult.LENS_STATE_STATIONARY);
            good = at ? good + 1 : 0;
        }
        Settle s = new Settle();
        s.focusD = r == null ? null : r.get(CaptureResult.LENS_FOCUS_DISTANCE);
        s.lensState = r == null ? null : r.get(CaptureResult.LENS_STATE);
        s.settled = good >= 3;
        s.ms = SystemClock.elapsedRealtime() - ts;
        return s;
    }

    private void run(Recorder rec, String name, int n, int perSlice, float lo, float hi, boolean savedOis) {
        final CameraController cam = host.cam();
        final CameraController.Controls c = cam.controls;
        final Report rep = host.report(runId);
        final long t0 = SystemClock.elapsedRealtimeNanos();
        JSONArray req = new JSONArray(), got = new JSONArray(), state = new JSONArray(), settled = new JSONArray(),
                settleMs = new JSONArray();
        boolean ok = true;
        try {
            // slice 0 comes from far focus like the rest (#113 part 4)
            if (n > 0 && lo <= hi && FocusSearch.needsPrewind(lo)) settleAt(cam, FocusSearch.prewindD(lo));
            for (int i = 0; i < n; i++) {
                float d = lo + (hi - lo) * i / (n - 1);
                Settle st = settleAt(cam, d);
                req.put(Float.valueOf(d));
                got.put(st.focusD == null ? JSONObject.NULL : st.focusD);
                state.put(st.lensState == null ? JSONObject.NULL
                        : st.lensState == CaptureResult.LENS_STATE_STATIONARY ? "stationary" : "moving");
                settled.put(st.settled);
                settleMs.put(st.ms);
                CountDownLatch l = new CountDownLatch(1);
                cam.record(rec, perSlice, l::countDown);
                if (!l.await(3, TimeUnit.SECONDS)) {
                    cam.record(null, 0, null);
                    rep.warn("slice " + i + ": no frame within 3 s");
                    ok = false;
                    break;
                }
            }
        } catch (InterruptedException e) {
            ok = false;
            rep.warn("interrupted");
        }
        int[] st = rec.close("\"dropped\":" + cam.recordDropped());
        c.ois = savedOis;
        cam.applyControls();  // settleAt applied OIS off: put it back on the camera too (issue #104)
        String status = ok && st[3] == 0 && st[0] >= n * perSlice ? "ok" : "failed";
        try {
            rep.put("stack", new JSONObject().put("focus_d_requested", req).put("focus_d_result", got)
                    .put("lens_state", state).put("settled", settled).put("settle_ms", settleMs)
                    .put("frames_written", st[0]).put("sensor_events", st[1]).put("write_errors", st[2])
                    .put("close_rc", st[3]).put("file", name)).file("capture", name);
        } catch (Exception e) {
            rep.warn("stack report: " + e);
            status = "failed";
        }
        rep.timing("stack_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        final String fs = status;
        host.ui(() -> host.finishRun(runId, fs));
    }
}
