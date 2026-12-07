package io.github.foadsf.holoscope;

import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/**
 * Stack mode: full-resolution photos at the focus distances of a {@link io.github.foadsf.holoscope.ui.StackPlan}, each
 * once the lens has settled, at the exposure and ISO held from the live view, OIS off (StackCapture, shared with
 * Surface mode); every photo goes into the shared depth-from-focus merge ({@link DepthFromFocus}, core topo_dff) while
 * the next is taken,
 * and the all-in-focus result is saved as a photo (PhotoSaver), with the middle slice's capture result as its
 * reference: the merge maps every slice onto that slice's grid, so its scale is the result's scale.
 */
final class StackShot {
    /** What the activity gives the stack: the camera and run state, and where progress and the end go. */
    interface Host {
        CameraController cam();

        Report report();

        /** Saves the result (the activity's PhotoSaver call, with its device, gravity and calibration). */
        void save(CameraController.Photo p) throws Exception;

        /** Progress text, on any thread. */
        void progress(int done, int total, boolean merging);

        /** The run ends with this status; any thread. */
        void end(String status, String warning);

        /** False once the run was ended from outside (timeout, camera lost). */
        boolean running();

        /** The run's cancel/commit gate (issue #124). */
        RunGate gate();
    }

    private final Host host;
    private final float[] plan;

    StackShot(Host host, float[] plan) {
        this.host = host;
        this.plan = plan;
    }

    void start() {
        new Thread(this::run, "stack").start();
    }

    private void run() {
        final CameraController cam = host.cam();
        final Report rep = host.report();
        final long t0 = SystemClock.elapsedRealtimeNanos();
        final int n = plan.length, mid = n / 2;
        final double flMm = cam.focalMm();  // the lens as the live view reports it now (#113 part 3)
        final double focalM = flMm > 0 ? flMm / 1000.0 : 0;
        final ExecutorService merge = Executors.newSingleThreadExecutor();
        final DepthFromFocus[] dff = {null};
        final CameraController.Photo[] ref = {null};
        final JSONArray req = new JSONArray(), got = new JSONArray(), settled = new JSONArray(),
                scales = new JSONArray();
        final List<Future<?>> pending = new ArrayList<>();
        String warning = null;
        final RunGate gate = host.gate();
        boolean cancelled = false;
        try {
            rep.param("stack_slices", n).param("stack_lo_d", plan[0]).param("stack_hi_d", plan[n - 1])
                    .param("ois", false).param("exposure", "held from the live view");
            host.progress(0, n, false);
            // The shared focus-stack capture (also Surface mode's), stills from the photo stream; each slice goes to
            // the merge on its own thread while the next is taken, in focus order.
            int delivered = StackCapture.run(cam, plan[0], plan[n - 1], n, true, gate,
                    (i, y, w, h, requested, reported, ok, still) -> {
                        if (dff[0] == null) dff[0] = new DepthFromFocus(w, h);
                        if (i == mid) ref[0] = still;
                        final double scale = focalM > 0
                                ? DepthFromFocus.breathingScale(requested, plan[mid], focalM) : 1.0;
                        req.put(Float.valueOf(requested));
                        got.put(reported == null ? JSONObject.NULL : reported);
                        settled.put(ok);
                        scales.put(Double.valueOf(scale));
                        final DepthFromFocus d = dff[0];
                        final double fd = requested;  // requested focus: strictly ascending, as the merge needs
                        pending.add(merge.submit(() -> {
                            d.addSliceNv21(y, fd, scale);
                            return null;
                        }));
                        if (still != null && i != mid) still.nv21 = null;
                        host.progress(Math.min(i + 1, n - 1), n, false);
                    });
            if (!host.running()) return;
            if (gate.cancelled()) {
                cancelled = true;
                return;
            }
            if (delivered < n) throw new IllegalStateException("only " + delivered + " of " + n + " photos arrived");
            host.progress(n, n, true);
            long tm = SystemClock.elapsedRealtimeNanos();
            for (Future<?> p : pending) p.get();
            DepthFromFocus.Result r = dff[0].finish();
            if (r.aifVu == null) throw new IllegalStateException("merge returned no colour");
            CameraController.Photo out = new CameraController.Photo();
            out.width = r.width;
            out.height = r.height;
            out.nv21 = new byte[r.aif.length + r.aifVu.length];
            System.arraycopy(r.aif, 0, out.nv21, 0, r.aif.length);
            System.arraycopy(r.aifVu, 0, out.nv21, r.aif.length, r.aifVu.length);
            out.header = ref[0].header;
            out.result = ref[0].result;
            out.shutterNs = t0;
            out.imageNs = ref[0].imageNs;
            rep.timing("merge_wait_ms", (SystemClock.elapsedRealtimeNanos() - tm) / 1e6);
            int[] used = new int[n];
            for (byte b : r.index) used[b & 0xFF]++;
            JSONArray share = new JSONArray();
            for (int u : used) share.put(Math.round(1000.0 * u / r.index.length) / 1000.0);
            rep.put("stack", new JSONObject().put("focus_d_requested", req).put("focus_d_result", got)
                    .put("settled", settled).put("breathing_scale", scales).put("reference_slice", mid)
                    .put("pixel_share", share).put("size", r.width + "x" + r.height)
                    .put("merge", "core topo_dff all-in-focus with chroma (DepthFromFocus)"));
            rep.timing("capture_ms", (tm - t0) / 1e6);
            if (!gate.commit()) {  // cancelled during the merge: nothing is written
                cancelled = true;
                return;
            }
            host.save(out);
            rep.timing("stack_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        } catch (Exception ex) {
            warning = "stack: " + (ex.getCause() != null ? ex.getCause() : ex);
        } finally {
            merge.shutdownNow();  // native add_slice ignores the interrupt: close() waits for it on dff's lock
            if (dff[0] != null) dff[0].close();
            if (cancelled) host.end("cancelled", null);
        }
        host.end(warning == null ? "ok" : "failed", warning);
    }
}