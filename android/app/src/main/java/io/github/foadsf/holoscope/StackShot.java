package io.github.foadsf.holoscope;

import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Stack mode: full-resolution photos at the focus distances of a {@link io.github.foadsf.holoscope.ui.StackPlan}, each
 * once the lens has settled (FocusStack.settleAt), at the exposure and ISO held from the live view, OIS off; every
 * photo goes into the shared depth-from-focus merge ({@link DepthFromFocus}, core topo_dff) while the next is taken,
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
    }

    private static final long PHOTO_TIMEOUT_MS = 8000;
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
        final CameraController.Controls c = cam.controls;
        final Report rep = host.report();
        final boolean afAuto = c.afAuto, aeAuto = c.aeAuto, ois = c.ois;
        final float focus = c.focusDiopters;
        final long exposure = c.exposureNs;
        final int iso = c.iso;
        final long t0 = SystemClock.elapsedRealtimeNanos();
        final int n = plan.length, mid = n / 2;
        float[] fl = cam.characteristics() == null ? null
                : cam.characteristics().get(android.hardware.camera2.CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
        final double focalM = fl != null && fl.length > 0 ? fl[0] / 1000.0 : 0;
        // Every slice at one exposure: the live view's, held (AE would change brightness between slices).
        TotalCaptureResult last = cam.lastResult();
        Long e = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer s = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
        if (c.aeAuto && e != null && s != null) {
            c.aeAuto = false;
            c.exposureNs = e;
            c.iso = s;
        }
        c.ois = false;
        ExecutorService merge = Executors.newSingleThreadExecutor();
        DepthFromFocus dff = null;
        CameraController.Photo ref = null;
        String warning = null;
        JSONArray req = new JSONArray(), got = new JSONArray(), settled = new JSONArray(), settleMs = new JSONArray(),
                photoMs = new JSONArray(), scales = new JSONArray();
        Future<?> pending = null;
        try {
            rep.param("stack_slices", n).param("stack_lo_d", plan[0]).param("stack_hi_d", plan[n - 1])
                    .param("exposure_us", c.aeAuto ? -1 : c.exposureNs / 1000.0).param("iso", c.aeAuto ? -1 : c.iso)
                    .param("ois", false);
            for (int i = 0; i < n && host.running(); i++) {
                host.progress(i, n, false);
                FocusStack.Settle st = FocusStack.settleAt(cam, plan[i]);
                req.put(Float.valueOf(plan[i]));
                got.put(st.focusD == null ? JSONObject.NULL : st.focusD);
                settled.put(st.settled);
                settleMs.put(st.ms);
                long tp = SystemClock.elapsedRealtimeNanos();
                CameraController.Photo p = takePhoto(cam);
                photoMs.put((SystemClock.elapsedRealtimeNanos() - tp) / 1e6);
                if (p.nv21 == null) throw new IllegalStateException("this camera delivers JPEG photos only");
                if (dff == null) {
                    dff = new DepthFromFocus(p.width, p.height);
                }
                if (i == mid) ref = p;
                final DepthFromFocus d = dff;
                final double fd = plan[i];
                // Breathing: the slice's magnification against the reference (middle) slice, thin lens.
                final double scale = focalM > 0 ? DepthFromFocus.breathingScale(plan[i], plan[mid], focalM) : 1.0;
                scales.put(scale);
                final byte[] nv21 = p.nv21;
                if (i != mid) p.nv21 = null;  // the merge holds the pixels now; keep only the reference's
                if (pending != null) pending.get();  // slices go in one at a time, in focus order
                pending = merge.submit(() -> {
                    d.addSliceNv21(nv21, fd, scale);
                    return null;
                });
            }
            if (!host.running()) return;
            host.progress(n, n, true);
            if (pending != null) pending.get();
            long tm = SystemClock.elapsedRealtimeNanos();
            DepthFromFocus.Result r = dff.finish();
            if (r.aifVu == null) throw new IllegalStateException("merge returned no colour");
            CameraController.Photo out = new CameraController.Photo();
            out.width = ref.width;
            out.height = ref.height;
            out.nv21 = new byte[r.aif.length + r.aifVu.length];
            System.arraycopy(r.aif, 0, out.nv21, 0, r.aif.length);
            System.arraycopy(r.aifVu, 0, out.nv21, r.aif.length, r.aifVu.length);
            out.header = ref.header;
            out.result = ref.result;
            out.shutterNs = t0;
            out.imageNs = ref.imageNs;
            rep.timing("merge_ms", (SystemClock.elapsedRealtimeNanos() - tm) / 1e6);
            int[] used = new int[n];
            for (byte b : r.index) used[b & 0xFF]++;
            JSONArray share = new JSONArray();
            for (int u : used) share.put(Math.round(1000.0 * u / r.index.length) / 1000.0);
            rep.put("stack", new JSONObject().put("focus_d_requested", req).put("focus_d_result", got)
                    .put("settled", settled).put("settle_ms", settleMs).put("photo_ms", photoMs)
                    .put("breathing_scale", scales).put("reference_slice", mid).put("pixel_share", share)
                    .put("merge", "core topo_dff all-in-focus with chroma (DepthFromFocus)"));
            rep.timing("capture_ms", (tm - t0) / 1e6);
            host.save(out);
            rep.timing("stack_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        } catch (Exception ex) {
            warning = "stack: " + (ex.getCause() != null ? ex.getCause() : ex);
        } finally {
            merge.shutdownNow();
            if (dff != null) dff.close();
            c.afAuto = afAuto;
            c.focusDiopters = focus;
            c.aeAuto = aeAuto;
            c.exposureNs = exposure;
            c.iso = iso;
            c.ois = ois;
            cam.applyControls();
        }
        host.end(warning == null ? "ok" : "failed", warning);
    }

    /** One still at the current controls, blocking up to PHOTO_TIMEOUT_MS. */
    private static CameraController.Photo takePhoto(CameraController cam) throws Exception {
        CountDownLatch l = new CountDownLatch(1);
        AtomicReference<CameraController.Photo> got = new AtomicReference<>();
        AtomicReference<String> fail = new AtomicReference<>();
        cam.takePhoto(new CameraController.PhotoCallback() {
            @Override
            public void onPhoto(CameraController.Photo p) {
                got.set(p);
                l.countDown();
            }

            @Override
            public void onFailed(String reason) {
                fail.set(reason);
                l.countDown();
            }
        });
        if (!l.await(PHOTO_TIMEOUT_MS, TimeUnit.MILLISECONDS)) throw new IllegalStateException("photo: no result");
        if (got.get() == null) throw new IllegalStateException("photo: " + fail.get());
        return got.get();
    }
}
