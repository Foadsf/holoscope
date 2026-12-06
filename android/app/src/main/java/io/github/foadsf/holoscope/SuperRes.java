package io.github.foadsf.holoscope;

import android.content.Intent;
import android.graphics.Rect;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.camera2.params.ColorSpaceTransform;
import android.hardware.camera2.params.RggbChannelVector;
import android.os.SystemClock;
import android.util.Log;
import android.util.Size;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Super-res mode (the shutter) and action super_res: a burst of RAW frames at the held exposure and focus, merged by
 * classical multi-frame super-resolution onto a 2x grid in the core (raw_sr.hpp: sub-pixel registration, robust
 * shift-and-add). Saves sr_&lt;run&gt;.png and, for comparison, the reference frame alone upscaled 2x
 * (sr_&lt;run&gt;_single.png); the gallery shows the first and switches to the second.
 * <p>
 * Honest by construction: the core counts the sub-pixel phases the frames sampled. When the frames did not move
 * enough between them (a phone on a stand), the result would be a denoised upscale, not super-resolution: nothing is
 * saved and the screen says why.
 *
 * <pre>
 * --es action super_res [--ei frames 8] [--ei exposure_us E --ei iso I] [--ef focus_d D] [--ez torch T]
 *     [--ez dng false]
 * </pre>
 * Without torch the light stays as it is in the live view; with it the burst sets the torch on or off.
 * dng true also writes every frame as a DNG (raw_&lt;run&gt;_NN.dng), so that the host can recompute the result and
 * its controls (docs/gates/SR.md).
 */
final class SuperRes {
    private static final String TAG = "holoscope.sr";
    /**
     * On (docs/gates/SR.md: G-SR-1 passed; the tab says it needs slight hand motion and that a phone on a stand
     * reports no gain). Available only on a camera with RAW and manual sensor control.
     */
    static final boolean ENABLED = true;
    static final int DEFAULT_FRAMES = 8;
    /** Largest RAW crop (raw px, centred on the view): its 2x result is 3200 x 2400. */
    static final int MAX_CROP_W = 1600, MAX_CROP_H = 1200;

    private final CaptureActions.Host host;
    private final String runId;
    private final Intent it;

    SuperRes(CaptureActions.Host host, String runId, Intent it) {
        this.host = host;
        this.runId = runId;
        this.it = it;
    }

    /** The mode can work on this camera: RAW with manual sensor control, and the native library. */
    static boolean available(CameraController cam) {
        return ENABLED && NativeRaw.LOADED && cam != null && cam.supportsRaw();
    }

    /**
     * The RAW crop {x, y, w, h} (even) for the current view: the zoom's crop region scaled to the RAW size, at most
     * MAX_CROP_W x MAX_CROP_H about its centre.
     */
    static int[] crop(Size raw, Rect active, Rect zoomCrop) {
        double sx = active == null ? 1 : raw.getWidth() / (double) active.width();
        double sy = active == null ? 1 : raw.getHeight() / (double) active.height();
        double cx = raw.getWidth() / 2.0, cy = raw.getHeight() / 2.0, vw = raw.getWidth(), vh = raw.getHeight();
        if (zoomCrop != null && active != null) {
            cx = (zoomCrop.centerX() - active.left) * sx;
            cy = (zoomCrop.centerY() - active.top) * sy;
            vw = zoomCrop.width() * sx;
            vh = zoomCrop.height() * sy;
        }
        double k = Math.min(1.0, Math.min(MAX_CROP_W / vw, MAX_CROP_H / vh));
        int w = ((int) Math.round(vw * k)) & ~1, h = ((int) Math.round(vh * k)) & ~1;
        w = Math.max(64, Math.min(w, raw.getWidth() & ~1));
        h = Math.max(64, Math.min(h, raw.getHeight() & ~1));
        int x = ((int) Math.round(cx - w / 2.0)) & ~1, y = ((int) Math.round(cy - h / 2.0)) & ~1;
        x = Math.max(0, Math.min(x, (raw.getWidth() - w) & ~1));
        y = Math.max(0, Math.min(y, (raw.getHeight() - h) & ~1));
        return new int[]{x, y, w, h};
    }

    void start() {
        host.begin(runId, "super_res");
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        if (!NativeRaw.LOADED || !cam.supportsRaw()) {
            String why = !NativeRaw.LOADED ? "no native library"
                    : "camera " + cam.cameraId() + " has no RAW output with manual sensor control";
            rep.warn(why);
            host.setStatus("Super-res needs RAW frames: " + why);
            host.finishRun(runId, "failed");
            return;
        }
        TotalCaptureResult last = cam.lastResult();
        Long aeE = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer aeIso = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
        Float lastFd = last == null ? null : last.get(CaptureResult.LENS_FOCUS_DISTANCE);
        double eUs = CaptureActions.num(it, "exposure_us", -1), isoX = CaptureActions.num(it, "iso", -1);
        final long expNs;
        final int iso;
        if (eUs > 0 && isoX > 0) {
            expNs = (long) (eUs * 1000);
            iso = (int) isoX;
        } else if (aeE != null && aeIso != null) {
            expNs = aeE;
            iso = aeIso;
        } else {
            rep.warn("no exposure given and none reported by auto exposure");
            host.setStatus("Super-res: no exposure yet, try again in a moment");
            host.finishRun(runId, "failed");
            return;
        }
        double fdX = CaptureActions.num(it, "focus_d", -1);
        final float focus = fdX >= 0 ? (float) fdX : lastFd != null ? lastFd : Float.NaN;
        final int n = Math.max(2, Math.min(16, (int) CaptureActions.num(it, "frames", DEFAULT_FRAMES)));
        final boolean writeDng = CaptureActions.bool(it, "dng", false);
        final boolean torch = CaptureActions.bool(it, "torch", cam.controls.torch);
        Size raw = cam.rawSize();
        Rect active = cam.characteristics().get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
        final int[] crop = crop(raw, active, cam.cropRegion(cam.controls.zoom));
        List<CameraController.FrameSpec> specs = new ArrayList<>();
        for (int k = 0; k < n; k++) specs.add(new CameraController.FrameSpec(expNs, iso, focus, torch));
        try {
            rep.param("frames", n).param("exposure_us", expNs / 1000.0).param("iso", iso)
                    .param("focus_d", Float.isNaN(focus) ? null : focus).param("torch", torch).param("dng", writeDng)
                    .param("crop", new JSONArray(new int[]{crop[0], crop[1], crop[2], crop[3]}))
                    .param("zoom", cam.controls.zoom).param("source", it == null ? "shutter" : "intent");
        } catch (JSONException ignored) {
        }
        host.setStatus(String.format(Locale.US, "Super-res: capturing %d frames…", n));
        final long t0 = SystemClock.elapsedRealtimeNanos();
        RawBurst.capture(cam, specs, crop, new RawBurst.Captured() {
            @Override
            public void onCaptured(long b, Size size, List<RawBurst.Frame> frames, boolean settled, String note) {
                rep.timing("burst_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
                new Thread(() -> finish(b, size, frames, settled, note, crop, writeDng), "super-res").start();
            }

            @Override
            public void onFailed(String why) {
                host.ui(() -> {
                    rep.warn("burst: " + why);
                    host.setStatus("Super-res: the burst failed (" + why + ")");
                    cam.setRawMode(false, () -> host.ui(() -> host.finishRun(runId, "failed")));
                });
            }
        });
    }

    /** White-balance gains {R, G, B} of a capture result (COLOR_CORRECTION_GAINS), or null. */
    static double[] wbGains(CaptureResult r) {
        RggbChannelVector g = r == null ? null : r.get(CaptureResult.COLOR_CORRECTION_GAINS);
        if (g == null) return null;
        return new double[]{g.getRed(), (g.getGreenEven() + g.getGreenOdd()) / 2.0, g.getBlue()};
    }

    /** Colour matrix (row-major, white-balanced camera RGB to linear sRGB) of a capture result, or null. */
    static double[] ccm(CaptureResult r) {
        ColorSpaceTransform t = r == null ? null : r.get(CaptureResult.COLOR_CORRECTION_TRANSFORM);
        if (t == null) return null;
        double[] m = new double[9];
        for (int row = 0; row < 3; row++)
            for (int col = 0; col < 3; col++) m[3 * row + col] = t.getElement(col, row).doubleValue();
        return m;
    }

    private void finish(long b, Size size, List<RawBurst.Frame> frames, boolean settled, String note, int[] crop,
                        boolean writeDng) {
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        String status = "ok";
        String screen;
        final long shutterNs = cam.burstShutterNs;
        try {
            CameraCharacteristics cc = cam.characteristics();
            Integer cfa = cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT);
            JSONObject[] nmMeta = {null};
            double[] model = RawBurst.loadNoise(host.outDir(), cam.cameraId(), nmMeta);
            rep.put("noise_model", model == null ? JSONObject.NULL : nmMeta[0]);
            JSONObject raw = new JSONObject().put("camera", cam.cameraId())
                    .put("size", new JSONArray(new int[]{size.getWidth(), size.getHeight()}))
                    .put("cfa", cfa == null ? JSONObject.NULL : cfa).put("primed", settled).put("prime_note", note);
            if (writeDng) writeDngs(b, size, frames, cc, model);
            JSONArray fj = new JSONArray();
            for (RawBurst.Frame f : frames) fj.put(f.json());
            raw.put("frames", fj);
            rep.put("raw", raw);
            if (frames.size() < 2) throw new IllegalStateException("only " + frames.size() + " frames arrived");
            int[] slots = new int[frames.size()];
            for (int k = 0; k < slots.length; k++) slots[k] = frames.get(k).slot;
            double[] st = new double[16], fr = new double[10 * slots.length];
            // The poller is the only reader of b besides this thread, and it is joined before the finally frees b.
            // The UI runnable gets the value, never b: it can run after burstFree.
            final AtomicBoolean running = new AtomicBoolean(true);
            Thread progress = new Thread(() -> {
                int lastP = -1;
                while (running.get()) {
                    int p = NativeRaw.burstSrProgress(b);
                    if (p != lastP && p >= 0) {
                        lastP = p;
                        final int pct = Math.min(99, Math.max(0, p));
                        host.ui(() -> host.setStatus(String.format(Locale.US, "Super-res: aligning and merging %d %%",
                                pct)));
                    }
                    SystemClock.sleep(300);
                }
            }, "super-res-progress");
            progress.start();
            long tS = SystemClock.elapsedRealtimeNanos();
            int rc;
            try {
                rc = NativeRaw.burstSr(b, slots, 0, cfa == null ? -1 : cfa, model, st, fr);
            } finally {
                running.set(false);
                boolean interrupted = false;
                while (progress.isAlive()) {
                    try {
                        progress.join();
                    } catch (InterruptedException e) {
                        interrupted = true;
                    }
                }
                if (interrupted) Thread.currentThread().interrupt();
            }
            rep.timing("sr_ms", (SystemClock.elapsedRealtimeNanos() - tS) / 1e6);
            if (rc != 0) throw new IllegalStateException("super-resolution failed (" + rc + ")");
            boolean gain = st[0] > 0;
            JSONObject sj = new JSONObject().put("verdict", gain ? "gain" : "no_gain").put("gain_fraction", st[1])
                    .put("points", (int) st[2]).put("hole_fraction", st[3])
                    .put("out_size", new JSONArray(new int[]{(int) st[4], (int) st[5]}))
                    .put("stage_ms", new JSONObject().put("grey", st[6]).put("register", st[7]).put("weights", st[8])
                            .put("gather", st[9]).put("total", st[10]))
                    .put("kernel_sigma_px", new JSONArray(new double[]{st[11], st[12]}))
                    .put("method", "classical: sub-pixel registration (tile Lucas-Kanade, affine per frame), robust "
                            + "Gaussian shift-and-add onto a 2x grid (core raw_sr.hpp); no learned model");
            String[] models = {"identity", "affine", "translation", "global"};
            JSONArray rj = new JSONArray();
            for (int k = 0; k < slots.length; k++) {
                JSONArray a = new JSONArray();
                for (int q = 0; q < 6; q++) a.put(fr[10 * k + q]);
                int mi = (int) fr[10 * k + 6];
                rj.put(new JSONObject().put("frame", frames.get(k).index).put("A", a)
                        .put("model", models[Math.max(0, Math.min(3, mi))]).put("tiles_used", (int) fr[10 * k + 7])
                        .put("resid_rms_px", fr[10 * k + 8]).put("mean_weight", fr[10 * k + 9]));
            }
            sj.put("registration", rj);
            rep.put("super_res", sj);
            RawBurst.Frame ref = frames.get(0);
            if (gain) {
                double[] wb = wbGains(ref.result), m = ccm(ref.result);
                if (wb == null || m == null) {
                    rep.warn("no white balance or colour matrix in the capture result: rendered without them");
                    if (wb == null) wb = new double[]{1, 1, 1};
                    if (m == null) m = new double[]{1, 0, 0, 0, 1, 0, 0, 0, 1};
                }
                String srName = "sr_" + runId + ".png", oneName = "sr_" + runId + "_single.png";
                JSONObject meta = new JSONObject().put("schema", "holoscope.image/1").put("run_id", runId)
                        .put("mode", "super_res").put("camera", cam.cameraId())
                        .put("width", (int) st[4]).put("height", (int) st[5]).put("upscale", 2)
                        .put("raw_crop", new JSONArray(crop)).put("frames", slots.length)
                        .put("verdict", "gain").put("gain_fraction", st[1])
                        .put("comparison", oneName)
                        .put("um_per_px", JSONObject.NULL).put("scale_source", "none")
                        .put("scale_unknown_reason", "super-res images carry no scale yet")
                        .put("exposure_ns", ref.exposureNs).put("iso", ref.iso)
                        .put("focus_diopters", Float.isNaN(ref.focusD) ? JSONObject.NULL : ref.focusD)
                        .put("model", android.os.Build.MODEL).put("app_version", Report.BuildConfigShim.VERSION);
                JSONObject metaOne = new JSONObject(meta.toString()).put("mode", "super_res_single_frame")
                        .put("frames", 1).put("comparison", srName)
                        .put("method", "the reference frame alone: bilinear demosaic, bicubic 2x");
                long tP = SystemClock.elapsedRealtimeNanos();
                double[] g = new double[1];
                // the comparison first: the gallery lists sr_*.png and opens its comparison beside it
                int prc = NativeRaw.burstSrPng(b, null, new File(host.outDir(), oneName).getPath(), wb, m, 0,
                        metaOne.toString(), g);
                if (prc == 0)
                    prc = srPng(b, new File(host.outDir(), srName), new File(host.outDir(), oneName), wb, m, meta);
                rep.timing("png_ms", (SystemClock.elapsedRealtimeNanos() - tP) / 1e6);
                if (prc != 0) throw new IllegalStateException("png write failed (" + prc + ")");
                rep.file("sr_png", srName).file("single_png", oneName).put("render_gain", g[0]);
                screen = String.format(Locale.US, "Super-res saved: 2× from %d frames. Open the gallery to compare "
                        + "with a single frame.", slots.length);
            } else {
                screen = String.format(Locale.US, "Not enough movement between frames for super-resolution "
                        + "(sub-pixel shifts on %.0f %% of the view). Nothing saved. Hold the phone by hand and try "
                        + "again.", 100 * st[1]);
            }
        } catch (Exception e) {
            Log.e(TAG, "super-res", e);
            rep.warn("super_res: " + e);
            status = "failed";
            screen = "Super-res failed: " + e.getMessage();
        } finally {
            NativeRaw.burstFree(b);
        }
        if (shutterNs > 0) rep.timing("shutter_to_saved_ms", (SystemClock.elapsedRealtimeNanos() - shutterNs) / 1e6);
        final String fs = status, msg = screen;
        cam.setRawMode(false, () -> host.ui(() -> {
            host.setStatus(msg);
            host.finishRun(runId, fs);
        }));
    }

    /**
     * Writes the result under a temporary name and renames it, so that the gallery never lists a half-written
     * picture; its comparison is already in place.
     */
    private static int srPng(long b, File dst, File single, double[] wb, double[] m, JSONObject meta) {
        File tmp = new File(dst.getParentFile(), "tmp_" + dst.getName());
        int rc = NativeRaw.burstSrPng(b, tmp.getPath(), null, wb, m, 0, meta.toString(), null);
        if (rc != 0) return rc;
        if (!tmp.renameTo(dst)) return -2;
        return single.isFile() ? 0 : -2;
    }

    private void writeDngs(long b, Size size, List<RawBurst.Frame> frames, CameraCharacteristics cc, double[] model) {
        for (RawBurst.Frame f : frames) {
            String name = "raw_" + runId + "_" + String.format(Locale.US, "%02d", f.index) + ".dng";
            try {
                String desc = new JSONObject().put("schema", "holoscope.dng/1").put("run_id", runId)
                        .put("what", "super_res frame").put("index", f.index).put("t_ns", f.tNs).toString();
                DngPack p = DngPack.of(cc, f.result, size.getWidth(), size.getHeight(), f.black,
                        RawBurst.noiseAt(model, f.iso), desc);
                int rc = NativeRaw.burstFrameDng(b, f.slot, new File(host.outDir(), name).getPath(), p.num, p.str);
                if (rc != 0) host.report(runId).warn("dng " + name + " failed " + rc);
                else f.dng = name;
            } catch (Exception e) {
                host.report(runId).warn("dng " + name + ": " + e);
            }
        }
    }
}
