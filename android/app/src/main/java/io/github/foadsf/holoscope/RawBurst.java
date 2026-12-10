package io.github.foadsf.holoscope;

import android.content.Intent;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.media.Image;
import android.os.SystemClock;
import android.util.Log;
import android.util.Range;
import android.util.Size;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * Action raw_burst: a burst of full-resolution RAW16 frames at a fixed exposure, ISO and focus (or an exposure
 * bracket), each frame written as a DNG with its capture result's metadata, then merged in the core with the
 * calibrated noise model (merged DNG per group).
 *
 * <pre>
 * --es action raw_burst [--ei frames 8] [--ei exposure_us E --ei iso I] [--ef focus_d D] [--es ev -2,0,2]
 *     [--ei copies 2] [--es groups 0-7,8-15] [--ei ref 0] [--ez dng true] [--ez merge true] [--ez align true]
 *     [--ez torch false]
 * </pre>
 * Without exposure_us/iso the auto exposure's current values are held; without focus_d the current focus is held.
 * With ev the burst is the bracket (exposure x 2^ev, same ISO) repeated `copies` times, one merge per copy with the
 * 0 EV frame (or the middle one) as reference.
 */
final class RawBurst {
    private static final String TAG = "holoscope.raw";

    /** One captured frame: what was asked, what the result reported, and where its pixels are. */
    static final class Frame {
        int index, slot;
        long tNs, exposureNs, frameDurationNs, requestedExposureNs, frameNumber, skewNs;
        int iso, requestedIso, lensState = -1;
        float focusD = Float.NaN;
        boolean torchRequested, torchReported;
        float[] black;
        String blackSource;
        TotalCaptureResult result;
        final double[] stats = new double[8];
        String dng;
        double shakeLivePx = Double.NaN, shakePx = Double.NaN, shakeExtentPx = Double.NaN;

        JSONObject json() throws JSONException {
            JSONObject j = new JSONObject().put("index", index).put("t_ns", tNs).put("frame_number", frameNumber)
                    .put("exposure_ns", exposureNs).put("requested_exposure_ns", requestedExposureNs)
                    .put("iso", iso).put("requested_iso", requestedIso).put("frame_duration_ns", frameDurationNs).put("skew_ns", skewNs)
                    .put("focus_d", Float.isNaN(focusD) ? JSONObject.NULL : focusD).put("lens_state", lensState)
                    .put("torch_requested", torchRequested).put("torch_reported", torchReported)
                    .put("black", new JSONArray(new double[]{black[0], black[1], black[2], black[3]}))
                    .put("black_source", blackSource)
                    .put("mean_above_black", new JSONArray(new double[]{stats[0], stats[1], stats[2], stats[3]}))
                    .put("clipped_fraction", stats[4]).put("min", stats[6]).put("max", stats[7]);
            if (dng != null) j.put("dng", dng);
            j.put("shake_live_px", Double.isNaN(shakeLivePx) ? JSONObject.NULL : shakeLivePx)
                    .put("shake_px", Double.isNaN(shakePx) ? JSONObject.NULL : shakePx)
                    .put("shake_extent_px", Double.isNaN(shakeExtentPx) ? JSONObject.NULL : shakeExtentPx);
            return j;
        }
    }

    interface Captured {
        void onCaptured(long burst, Size size, List<Frame> frames, boolean settled, String primeNote);

        void onFailed(String why);
    }

    /**
     * Switches the camera to RAW mode, captures specs into a new native burst (frames copied as they arrive) and
     * calls back on the camera thread. The caller owns the burst handle (NativeRaw.burstFree).
     */
    static void capture(CameraController cam, List<CameraController.FrameSpec> specs, Captured cb) {
        capture(cam, specs, null, cb);
    }

    /** crop: {x, y, w, h} in raw pixels (even, inside the frame) or null for the whole frame. */
    static void capture(CameraController cam, List<CameraController.FrameSpec> specs, int[] crop, Captured cb) {
        if (!specs.isEmpty()) cam.holdForBurst(specs.get(0));
        // the shutter fires once the live view streams RAW (as with RAW mode switched on in the UI); the wait is in
        // configure_ms, and the frames in flight then count
                cam.setRawMode(true, () -> cam.whenRawFlowing(() -> {
            final Size full = cam.rawSize();
            if (!cam.rawActive() || full == null || !NativeRaw.LOADED) {
                cb.onFailed(!NativeRaw.LOADED ? "no native library" : "camera has no RAW stream (" + cam.notes() + ")");
                return;
            }
            final int[] c = crop == null ? new int[]{0, 0, full.getWidth(), full.getHeight()} : crop;
            if (c[0] < 0 || c[1] < 0 || c[2] < 4 || c[3] < 4 || c[0] + c[2] > full.getWidth()
                    || c[1] + c[3] > full.getHeight() || ((c[0] | c[1] | c[2] | c[3]) & 1) != 0) {
                cb.onFailed("crop must be even and inside " + full);
                return;
            }
            final Size s = new Size(c[2], c[3]);
            Integer wl = cam.characteristics().get(CameraCharacteristics.SENSOR_INFO_WHITE_LEVEL);
            final long b = NativeRaw.burstNew(s.getWidth(), s.getHeight(), wl == null ? 1023 : wl);
            if (b == 0) {
                cb.onFailed("native burst allocation failed");
                return;
            }
            final List<Frame> frames = new ArrayList<>();
            final boolean[] settled = {false};
            final String[] note = {""};
            cam.rawBurst(specs, new CameraController.RawSink() {
                @Override
                public void onPrimed(boolean ok, String n) {
                    settled[0] = ok;
                    note[0] = note[0].isEmpty() ? n : n + "; " + note[0];  // keeps the restart reasons
                }

                @Override
                public void onFrame(int index, Image img, TotalCaptureResult res) {
                    Frame f = new Frame();
                    f.index = index;
                    f.result = res;
                    f.black = DngPack.blackLevel(cam.characteristics(), res);
                    f.blackSource = DngPack.blackSource(res);
                    Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP), e = res.get(CaptureResult.SENSOR_EXPOSURE_TIME),
                            fdur = res.get(CaptureResult.SENSOR_FRAME_DURATION);
                    Integer iso = res.get(CaptureResult.SENSOR_SENSITIVITY), ls = res.get(CaptureResult.LENS_STATE),
                            fm = res.get(CaptureResult.FLASH_MODE);
                    Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
                    f.tNs = ts == null ? img.getTimestamp() : ts;
                    f.exposureNs = e == null ? 0 : e;
                    f.frameDurationNs = fdur == null ? 0 : fdur;
                    f.iso = iso == null ? 0 : iso;
                    f.lensState = ls == null ? -1 : ls;
                    f.focusD = fd == null ? Float.NaN : fd;
                    f.frameNumber = res.getFrameNumber();
                    Long skew = android.os.Build.VERSION.SDK_INT >= 23
                            ? res.get(CaptureResult.SENSOR_ROLLING_SHUTTER_SKEW) : null;
                    f.skewNs = skew == null ? 0 : skew;
                    CameraController.FrameSpec sp = specs.get(Math.min(index, specs.size() - 1));
                    f.requestedExposureNs = cam.appliedExposure(sp.exposureNs);
                    f.requestedIso = cam.appliedIso(sp.iso);
                    f.torchRequested = sp.torch;
                    f.torchReported = fm != null && fm == CaptureResult.FLASH_MODE_TORCH;
                    Image.Plane p = img.getPlanes()[0];
                    f.slot = NativeRaw.burstAdd(b, p.getBuffer(), p.getRowStride(), c[0], c[1], f.black,
                            f.exposureNs / 1e9, f.iso);
                    ShakeModel.Blur live = cam.blurOf(res, cam.gyroOffsetNs);
                    f.shakeLivePx = live == null ? Double.NaN : live.rmsPx;
                    if (f.slot < 0) throw new IllegalStateException("burstAdd " + f.slot);
                    frames.add(f);
                }

                @Override
                public void onRestart(String why) {
                    // the frames kept so far are not consecutive with what follows: free them and start over
                    for (Frame f : frames) NativeRaw.burstDrop(b, f.slot);
                    frames.clear();
                    note[0] = (note[0].isEmpty() ? "" : note[0] + "; ") + "restarted: " + why;
                }

                @Override
                public void onDone() {
                    // statistics here, not per frame: the camera thread only copies rows while the burst runs
                    for (Frame f : frames) NativeRaw.burstFrameStats(b, f.slot, f.stats);
                    java.util.Collections.sort(frames, (x, y) -> Integer.compare(x.index, y.index));
                    cb.onCaptured(b, s, frames, settled[0], note[0]);
                }

                @Override
                public void onFailed(String why) {
                    NativeRaw.burstFree(b);
                    cb.onFailed(why);
                }
            });
        }, 2000));
    }

    /** Calibrated noise model of this camera, or null: {shot_per_iso, read_per_iso2, read_floor}. */
    static double[] loadNoise(File dir, String cameraId, JSONObject[] meta) {
        File f = new File(dir, "noise_model_cam" + cameraId + ".json");
        if (!f.isFile()) return null;
        try {
            byte[] b = new byte[(int) f.length()];
            try (java.io.FileInputStream in = new java.io.FileInputStream(f)) {
                int off = 0;
                while (off < b.length) {
                    int r = in.read(b, off, b.length - off);
                    if (r < 0) break;
                    off += r;
                }
            }
            JSONObject j = new JSONObject(new String(b, "UTF-8"));
            JSONObject m = j.getJSONObject("model");
            if (meta != null) meta[0] = j;
            return new double[]{m.getDouble("shot_per_iso"), m.getDouble("read_per_iso2"), m.getDouble("read_floor")};
        } catch (Exception e) {
            Log.w(TAG, "noise model unreadable", e);
            return null;
        }
    }

    static double[] noiseAt(double[] model, int iso) {
        return model == null ? null : new double[]{model[0] * iso, model[1] * iso * iso + model[2]};
    }

    // ---------------------------------------------------------------- the action

    private final CaptureActions.Host host;
    private final String runId;
    private final Intent it;

    RawBurst(CaptureActions.Host host, String runId, Intent it) {
        this.host = host;
        this.runId = runId;
        this.it = it;
    }

    /**
     * The "groups" extra ("0-7,8-15", or single frames "3"): each segment is one inclusive frame range. Null when
     * malformed (a non-number, a backwards range, an extra "-"), so the caller can fail the run instead of throwing
     * NumberFormatException / NegativeArraySizeException on the UI thread (AN-2). Pure; unit-tested.
     */
    static List<int[]> parseGroups(String gx) {
        List<int[]> out = new ArrayList<>();
        for (String g : gx.split(",")) {
            String s = g.trim();
            int dash = s.indexOf('-');
            String aS = dash < 0 ? s : s.substring(0, dash);
            String zS = dash < 0 ? s : s.substring(dash + 1);
            if (aS.isEmpty() || zS.isEmpty() || zS.indexOf('-') >= 0) return null;
            int a, z;
            try {
                a = Integer.parseInt(aS);
                z = Integer.parseInt(zS);
            } catch (NumberFormatException e) {
                return null;
            }
            if (a < 0 || z < a) return null;
            int[] idx = new int[z - a + 1];
            for (int i = 0; i < idx.length; i++) idx[i] = a + i;
            out.add(idx);
        }
        return out.isEmpty() ? null : out;
    }

    void start() {
        host.begin(runId, "raw_burst");
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        if (!cam.supportsRaw()) {
            rep.warn("camera " + cam.cameraId() + " has no RAW capability with manual sensor control");
            host.finishRun(runId, "failed");
            return;
        }
        TotalCaptureResult last = cam.lastResult();
        Long aeE = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer aeIso = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
        Float lastFd = last == null ? null : last.get(CaptureResult.LENS_FOCUS_DISTANCE);
        double eUs = CaptureActions.num(it, "exposure_us", -1), isoX = CaptureActions.num(it, "iso", -1);
        final long heldNs;
        final int heldIso;
        final String expSource;
        if (eUs > 0 && isoX > 0) {
            heldNs = (long) (eUs * 1000);
            heldIso = (int) isoX;
            expSource = "requested";
        } else if (aeE != null && aeIso != null) {
            heldNs = aeE;
            heldIso = aeIso;
            expSource = "auto_exposure_held";
        } else {
            rep.warn("no exposure given and none reported by auto exposure");
            host.finishRun(runId, "failed");
            return;
        }
        double fdX = CaptureActions.num(it, "focus_d", -1);
        final float focus = fdX >= 0 ? (float) fdX : lastFd != null ? lastFd : Float.NaN;
        final double[] ev = CaptureActions.list(it, "ev", null);
        final int copies = Math.max(1, (int) CaptureActions.num(it, "copies", 1));
        final int nFrames = ev != null ? ev.length * copies : Math.max(1, (int) CaptureActions.num(it, "frames", 8));
        // a held auto exposure longer than the burst can apply: trade exposure for ISO at equal EV (BurstExposure)
        double maxEv = 0;
        if (ev != null) {
            maxEv = Double.NEGATIVE_INFINITY;
            for (double v : ev) maxEv = Math.max(maxEv, v);
        }
        Range<Integer> isoR = cam.isoRange();
        final long capNs = BurstExposure.capNs(cam.rawMinFrameNs(), cam.controls.flickerHz);
        final BurstExposure fit = "auto_exposure_held".equals(expSource)
                ? BurstExposure.fit(heldNs, heldIso, maxEv, capNs,
                isoR == null ? heldIso : isoR.getLower(), isoR == null ? Integer.MAX_VALUE : isoR.getUpper())
                : null;
        final long expNs = fit != null ? fit.exposureNs : heldNs;
        final int iso = fit != null ? fit.iso : heldIso;
        final boolean capped = fit != null && fit.capped;
        final boolean torch = CaptureActions.bool(it, "torch", false);
        final boolean writeDng = CaptureActions.bool(it, "dng", true);
        final boolean doMerge = CaptureActions.bool(it, "merge", true);
        final boolean align = CaptureActions.bool(it, "align", true);
        final double[] cropX = CaptureActions.list(it, "crop", null);
        final int[] crop = cropX == null || cropX.length != 4 ? null : new int[]{((int) cropX[0]) & ~1,
                ((int) cropX[1]) & ~1, ((int) cropX[2]) & ~1, ((int) cropX[3]) & ~1};
        final int lucky = Math.max(0, (int) CaptureActions.num(it, "lucky", 0));
        preview = CaptureActions.bool(it, "preview", false);
        photo = CaptureActions.bool(it, "photo", false);  // RAW from Photo: the merge is the photo itself
        sharpenOn = CaptureActions.bool(it, "sharpen", true);
        if (preview) userControls = snapshot(cam.controls);
        hdr = ev != null;
        previewLabel = hdr ? "HDR" : "RAW";
        loadShakeOffset(host.outDir(), cam);
        List<CameraController.FrameSpec> specs = new ArrayList<>();
        for (int k = 0; k < nFrames; k++) {
            double f = ev != null ? Math.pow(2, ev[k % ev.length]) : 1;
            specs.add(new CameraController.FrameSpec(Math.round(expNs * f), iso, focus, torch));
        }
        final List<int[]> groups = new ArrayList<>();
        final List<Integer> refs = new ArrayList<>();
        String gx = it == null ? null : it.getStringExtra("groups");
        if (gx != null && !gx.trim().isEmpty()) {
            List<int[]> parsed = parseGroups(gx);
            if (parsed == null) {  // AN-2: a malformed groups extra fails the run, it does not crash the activity
                rep.warn("malformed groups \"" + gx + "\": expected comma-separated ranges like 0-7,8-15");
                host.finishRun(runId, "failed");
                return;
            }
            for (int[] idx : parsed) {
                groups.add(idx);
                refs.add(Math.min(idx.length - 1, Math.max(0, (int) CaptureActions.num(it, "ref", 0))));
            }
        } else if (ev != null) {
            int zero = 0;
            double best = Double.MAX_VALUE;
            for (int i = 0; i < ev.length; i++)
                if (Math.abs(ev[i]) < best) {
                    best = Math.abs(ev[i]);
                    zero = i;
                }
            for (int c = 0; c < copies; c++) {
                int[] idx = new int[ev.length];
                for (int i = 0; i < ev.length; i++) idx[i] = c * ev.length + i;
                groups.add(idx);
                refs.add(zero);
            }
        } else if (lucky == 0) {
            int[] idx = new int[nFrames];
            for (int i = 0; i < nFrames; i++) idx[i] = i;
            groups.add(idx);
            refs.add(Math.min(nFrames - 1, Math.max(0, (int) CaptureActions.num(it, "ref", 0))));
        }
        rep.param("crop", crop == null ? null : new JSONArray(java.util.Arrays.asList(crop[0], crop[1], crop[2], crop[3])))
                .param("lucky", lucky).param("gyro_offset_ns", cam.gyroOffsetNs);
        rep.param("frames", nFrames).param("exposure_us", expNs / 1000.0).param("iso", iso)
                .param("exposure_source", expSource).param("focus_d", Float.isNaN(focus) ? null : focus)
                .param("ev", ev == null ? null : new JSONArray(toList(ev))).param("copies", copies)
                .param("torch", torch).param("dng", writeDng).param("merge", doMerge).param("align", align)
                .param("flicker_hz", cam.controls.flickerHz).param("preview", preview);
        rep.param("requested_exposure_us", heldNs / 1000.0).param("requested_iso", heldIso)
                .param("exposure_capped", capped)
                .param("exposure_cap_us", fit == null ? null : capNs / 1000.0)
                .param("ev_lost_to_iso_clamp", fit == null ? null : fit.evLost);
        if (capped) previewLabel += " (exposure capped, ISO raised)";
        if (preview) host.progress(previewLabel + ": taking " + nFrames + (hdr ? " exposures…" : " frames…"));
        else host.setStatus("RAW burst…");
        final Size rs = crop != null ? new Size(crop[2], crop[3]) : cam.rawSize();
        if (doMerge && rs != null && NativeRaw.LOADED) {
            int nMax = 0;
            for (int[] g : groups) nMax = Math.max(nMax, g.length);
            if (nMax > 1) startMergePrepare(rs.getWidth(), rs.getHeight(), nMax);
        }
        final long t0 = SystemClock.elapsedRealtimeNanos();
        capture(cam, specs, crop, new Captured() {
            @Override
            public void onCaptured(long b, Size size, List<Frame> frames, boolean settled, String note) {
                rep.timing("burst_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
                // G-TIME-4: "shutter" is the burst request with RAW mode on; switching RAW mode on is configure_ms
                long sh = cam.burstShutterNs;
                rep.timing("configure_ms", (sh - t0) / 1e6)
                        .timing("shutter_to_submit_ms", (cam.burstSubmitNs - sh) / 1e6)
                        .timing("shutter_to_last_frame_ms", (cam.burstLastFrameNs - sh) / 1e6);
                if (preview) host.progress(previewLabel + ": merging " + frames.size() + " frames…");
                new Thread(() -> {
                    shake(frames, lucky, groups, refs);
                    finish(b, size, frames, settled, note, groups, refs, writeDng, doMerge, align);
                }, "raw-burst").start();
            }

            @Override
            public void onFailed(String why) {
                host.ui(() -> {
                    rep.warn("burst: " + why);
                    restoreUserControls(cam);
                    cam.setRawMode(false, () -> host.ui(() -> host.finishRun(runId, "failed")));
                });
            }
        });
    }

    private static List<Double> toList(double[] a) {
        List<Double> l = new ArrayList<>();
        for (double v : a) l.add(v);
        return l;
    }

    // set by the UI (Photo settings, RAW or HDR): the merged DNG gets a rendered preview photo for the gallery
    private boolean preview, hdr, previewFailed, photo, sharpenOn;
    // the controls as the user had them before a UI shot: the burst holds its first frame's manual settings
    // (CameraController.holdForBurst, AE and AF off), and a shot from the shutter hands the camera back as it was
    private CameraController.Controls userControls;

    static CameraController.Controls snapshot(CameraController.Controls c) {
        CameraController.Controls s = new CameraController.Controls();
        s.afAuto = c.afAuto;
        s.focusDiopters = c.focusDiopters;
        s.aeAuto = c.aeAuto;
        s.exposureNs = c.exposureNs;
        s.iso = c.iso;
        s.torch = c.torch;
        return s;
    }

    /** Puts back what snapshot() kept (before RAW mode ends, so the restored live view uses them). */
    static void restore(CameraController.Controls c, CameraController.Controls s) {
        c.afAuto = s.afAuto;
        c.focusDiopters = s.focusDiopters;
        c.aeAuto = s.aeAuto;
        c.exposureNs = s.exposureNs;
        c.iso = s.iso;
        c.torch = s.torch;
    }

    private void restoreUserControls(CameraController cam) {
        if (userControls == null) return;
        restore(cam.controls, userControls);
        host.report(runId).param("controls_restored", true);
    }
    private String previewLabel = "RAW";
    private Thread dngThread;
    private volatile double dngMs = Double.NaN;
    // the GPU merge's buffers and kernels, readied while RAW mode switches on (NativeRaw.mergePrepare)
    private Thread prepThread;
    private volatile String prepResult;
    private volatile double prepMs = Double.NaN;
    private volatile long prepEndNs;

    private void startMergePrepare(int w, int h, int n) {
        prepThread = new Thread(() -> {
            // below the camera's threads: it allocates and touches ~0.5 GB while RAW mode switches on
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
            long t = SystemClock.elapsedRealtimeNanos();
            prepResult = NativeRaw.mergePrepare(w, h, n);
            prepEndNs = SystemClock.elapsedRealtimeNanos();
            prepMs = (prepEndNs - t) / 1e6;
        }, "merge-prepare");
        prepThread.start();
    }

    private void joinMergePrepare(Report rep, long shutterNs) throws JSONException {
        Thread t = prepThread;
        prepThread = null;
        if (t == null) return;
        try {
            t.join();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        rep.put("merge_prepare", new JSONObject().put("result", prepResult == null ? JSONObject.NULL : prepResult)
                .put("ms", prepMs).put("end_after_shutter_ms", shutterNs > 0 ? (prepEndNs - shutterNs) / 1e6 : JSONObject.NULL));
    }
    private final List<String> dngErrors = java.util.Collections.synchronizedList(new ArrayList<String>());

    /** Waits for the DNG writer; false when a DNG failed (reported as warnings). */
    private boolean joinDng() {
        Thread t = dngThread;
        dngThread = null;
        if (t != null) {
            try {
                t.join();
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                host.report(runId).warn("interrupted while writing DNGs");
                return false;
            }
        }
        if (!Double.isNaN(dngMs)) host.report(runId).timing("dng_ms", dngMs);
        for (String w : dngErrors) host.report(runId).warn(w);
        boolean ok = dngErrors.isEmpty();
        dngErrors.clear();
        return ok;
    }

    /** Loads the measured gyro clock offset (shake_cal_cam&lt;id&gt;.json, written from G-SHAKE-1) into the camera. */
    static void loadShakeOffset(File dir, CameraController cam) {
        File f = new File(dir, "shake_cal_cam" + cam.cameraId() + ".json");
        if (!f.isFile()) return;
        try (java.io.FileInputStream in = new java.io.FileInputStream(f)) {
            byte[] b = new byte[(int) f.length()];
            int off = 0;
            while (off < b.length) {
                int r = in.read(b, off, b.length - off);
                if (r < 0) break;
                off += r;
            }
            cam.gyroOffsetNs = new JSONObject(new String(b, 0, off, "UTF-8")).getLong("gyro_offset_ns");
        } catch (Exception e) {
            Log.w(TAG, "shake calibration unreadable", e);
        }
    }

    /**
     * After the burst: each frame's predicted blur with the gyro samples now complete, the gyro samples themselves
     * (gyro_&lt;run&gt;.csv, for the host's offset measurement), and with lucky = k the merge group of the k frames
     * of least predicted blur, referenced to the least.
     */
    private void shake(List<Frame> frames, int lucky, List<int[]> groups, List<Integer> refs) {
        CameraController cam = host.cam();
        Report rep = host.report(runId);
        if (frames.isEmpty()) return;
        // the gyro trails the camera by tens of ms: wait until it covers the last exposure
        long end = frames.get(frames.size() - 1).tNs + 50_000_000L + frames.get(frames.size() - 1).exposureNs;
        for (int i = 0; i < 20 && cam.gyroNewest() < end; i++) SystemClock.sleep(25);
        for (Frame f : frames) {
            ShakeModel.Blur bl = cam.blurOf(f.result, cam.gyroOffsetNs);
            if (bl != null) {
                f.shakePx = bl.rmsPx;
                f.shakeExtentPx = bl.extentPx;
            }
        }
        try {
            GyroRing.Samples s = cam.gyroWindow(frames.get(0).tNs - 200_000_000L, end + 200_000_000L);
            if (s != null && s.n > 0) {
                String name = "gyro_" + runId + ".csv";
                StringBuilder sb = new StringBuilder("t_ns,wx,wy,wz\n");
                for (int i = 0; i < s.n; i++)
                    sb.append(s.t[i]).append(',').append(s.x[i]).append(',').append(s.y[i]).append(',').append(s.z[i])
                            .append('\n');
                Report.writeAtomic(new File(host.outDir(), name), sb.toString().getBytes("UTF-8"));
                rep.file("gyro", name);
            } else {
                rep.warn("no gyroscope samples over the burst");
            }
            rep.put("shake_model", new JSONObject().put("focal_px", Plane.json(cam.focalPx()))  // NaN: null (#87)
                    .put("sensor_orientation", cam.sensorOrientation()).put("gyro_offset_ns", cam.gyroOffsetNs)
                    .put("blur", "RMS radius of the gyro image path over the middle row's exposure (ShakeModel)"));
        } catch (Exception e) {
            rep.warn("gyro dump: " + e);
        }
        if (lucky > 0) {
            List<Frame> order = new ArrayList<>(frames);
            java.util.Collections.sort(order, (a, c) -> Double.compare(
                    Double.isNaN(a.shakePx) ? Double.MAX_VALUE : a.shakePx, Double.isNaN(c.shakePx) ? Double.MAX_VALUE : c.shakePx));
            int k = Math.min(lucky, order.size());
            int[] idx = new int[k];
            for (int i = 0; i < k; i++) idx[i] = frames.indexOf(order.get(i));
            groups.add(idx);
            refs.add(0);
            try {
                rep.put("lucky", new JSONObject().put("k", k).put("picked", idx[0]).put("group", new JSONArray(idx))
                        .put("picked_shake_px", Double.isNaN(order.get(0).shakePx) ? JSONObject.NULL : order.get(0).shakePx));
            } catch (Exception ignored) {
            }
        }
    }

    private void finish(long b, Size size, List<Frame> frames, boolean settled, String note, List<int[]> groups,
                        List<Integer> refs, boolean writeDng, boolean doMerge, boolean align) {
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        String status = "ok";
        JSONObject raw = new JSONObject();
        try {
            final CameraCharacteristics cc = cam.characteristics();
            JSONObject[] nmMeta = {null};
            double[] model = loadNoise(host.outDir(), cam.cameraId(), nmMeta);
            Integer cfa = cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT);
            Integer wl = cc.get(CameraCharacteristics.SENSOR_INFO_WHITE_LEVEL);
            Integer tsrc = cc.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE);
            Integer so = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
            android.graphics.Rect act = cc.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
            raw.put("camera", cam.cameraId()).put("size", new JSONArray(new int[]{size.getWidth(), size.getHeight()}))
                    .put("full_size", act == null ? JSONObject.NULL : new JSONArray(new int[]{act.width(), act.height()}))
                    .put("cfa", cfa == null ? JSONObject.NULL : cfa).put("white_level", wl == null ? JSONObject.NULL : wl)
                    .put("min_frame_duration_ns", cam.rawMinFrameNs())
                    .put("timestamp_source", tsrc != null && tsrc == CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME
                            ? "realtime" : "unknown")
                    .put("orientation", DngPack.orientation(so == null ? 0 : so))
                    .put("orientation_basis", "sensor orientation, device in its natural orientation")
                    .put("primed", settled).put("prime_note", note)
                    .put("burst_request", "repeating burst").put("raw_prepared", cam.rawPrepared)
                    .put("raw_prepare_ms", Double.isNaN(cam.rawPrepareMs) ? JSONObject.NULL : cam.rawPrepareMs)
                    .put("warmup_frames", cam.lastBurstWarmup).put("restarts", cam.lastBurstRestarts);
            JSONArray steps = new JSONArray();
            for (int i = 1; i < frames.size(); i++) steps.put(frames.get(i).tNs - frames.get(i - 1).tNs);
            raw.put("timestamp_steps_ns", steps);
            rep.put("raw", raw);
            // The frame DNGs are written while the merge runs: file I/O against CPU, and both only read the frames.
            if (writeDng) {
                final long tD = SystemClock.elapsedRealtimeNanos();
                final double[] dm = model;
                dngThread = new Thread(() -> {
                    for (Frame f : frames) {
                        String name = "raw_" + runId + "_" + String.format(java.util.Locale.US, "%02d", f.index) + ".dng";
                        DngPack p = DngPack.of(cc, f.result, size.getWidth(), size.getHeight(), f.black,
                                noiseAt(dm, f.iso), description(f, "frame"));
                        int rc = NativeRaw.burstFrameDng(b, f.slot, new File(host.outDir(), name).getPath(), p.num, p.str);
                        if (rc != 0) dngErrors.add("dng " + name + " failed " + rc);
                        else f.dng = name;
                    }
                    dngMs = (SystemClock.elapsedRealtimeNanos() - tD) / 1e6;  // the report is not thread-safe
                }, "raw-dng");
                dngThread.start();
            }
            rep.put("noise_model", model == null ? JSONObject.NULL : nmMeta[0]);
            if (model == null) rep.warn("no calibrated noise model for camera " + cam.cameraId()
                    + " (run action noise_cal): the merge uses a unit model");
            joinMergePrepare(rep, cam.burstShutterNs);
            if (doMerge && frames.size() > 1) {
                JSONArray mj = new JSONArray();
                long tM = SystemClock.elapsedRealtimeNanos();
                for (int g = 0; g < groups.size() && g < 8; g++) {
                    int[] idx = groups.get(g);
                    int[] slots = new int[idx.length];
                    boolean ok = true;
                    for (int k = 0; k < idx.length; k++) {
                        if (idx[k] < 0 || idx[k] >= frames.size()) ok = false;
                        else slots[k] = frames.get(idx[k]).slot;
                    }
                    if (!ok) {
                        rep.warn("merge group " + g + " names a frame that was not captured");
                        status = "failed";
                        continue;
                    }
                    int refPos = refs.get(g);
                    Frame ref = frames.get(idx[refPos]);
                    double[] st = new double[8];
                    int[] offs = new int[2 * idx.length];
                    double[] nm = model == null ? new double[]{0, 0, 0} : model;
                    int rc = NativeRaw.burstMerge(b, g, slots, refPos, nm, align, st, offs);
                    JSONObject m = new JSONObject().put("group", g).put("frames", new JSONArray(idx))
                            .put("ref", idx[refPos]).put("rc", rc).put("mean_weight", st[0])
                            .put("rejected_fraction", st[1]).put("clipped_out", (long) st[2])
                            .put("noise_model", st[3] > 0 ? "unit" : "calibrated").put("tiles", new JSONArray(new double[]{st[4], st[5]}))
                            .put("ms", st[6]);
                    JSONArray oj = new JSONArray();
                    for (int k = 0; k < idx.length; k++) oj.put(new JSONArray(new int[]{offs[2 * k], offs[2 * k + 1]}));
                    m.put("offsets_raw", oj);
                    // where the merge ran (the CPU and Vulkan paths give the same bits) and its stages
                    double[] t8 = new double[8];
                    String why = rc == 0 ? NativeRaw.burstMergeInfo(b, g, t8) : null;
                    if (why != null) {
                        m.put("backend", t8[0] > 0 ? "vulkan" : "cpu").put("cpu_why", why.isEmpty() ? JSONObject.NULL : why)
                                .put("stage_ms", new JSONObject().put("grey", t8[1]).put("align", t8[2])
                                        .put("global", t8[3]).put("weights", t8[4]).put("merge", t8[5])
                                        .put("gpu", t8[6]).put("gpu_io", t8[7]));
                    }
                    if (rc == 0) {
                        // samples: round(v * scale + offset); the merged range is the shortest exposure's clip level
                        double gmin = 1, ref_e = ref.exposureNs * (double) ref.iso;
                        float bmin = Float.MAX_VALUE;
                        for (int k : idx) {
                            Frame f = frames.get(k);
                            if (ref_e > 0 && f.exposureNs * (double) f.iso > 0) gmin = Math.min(gmin, f.exposureNs * (double) f.iso / ref_e);
                            for (float bl : f.black) bmin = Math.min(bmin, bl);
                        }
                        double white = wl == null ? 1023 : wl, offset = 256;
                        double clip = (white - bmin) / gmin;
                        double scale = Math.min(16.0, (65535.0 - offset) / clip);
                        String name = "merged_" + runId + "_g" + g + ".dng";
                        DngPack p = DngPack.of(cc, ref.result, size.getWidth(), size.getHeight(), ref.black,
                                null, description(ref, "merge of " + idx.length + " frames, ref " + idx[refPos]));
                        // the merged noise is the model scaled by the samples' scale and reduced by the merge: not
                        // known per sample, so the merged DNG carries no NoiseProfile
                        p.num[75] = 0;
                        int rc2 = NativeRaw.burstMergedDng(b, g, new File(host.outDir(), name).getPath(), p.num, p.str,
                                scale, offset);
                        m.put("scale", scale).put("offset", offset).put("clip_level", clip);
                        if (rc2 == 0) {
                            m.put("dng", name);
                            if (preview && g == 0) {
                                host.progress(previewLabel + ": rendering the preview…");
                                m.put("preview", preview(b, g, cc, ref, wl == null ? 1023 : wl, name, idx.length));
                            }
                        } else {
                            rep.warn("merged dng failed " + rc2);
                            status = "failed";
                        }
                    } else {
                        status = "failed";
                    }
                    mj.put(m);
                }
                rep.timing("merge_ms", (SystemClock.elapsedRealtimeNanos() - tM) / 1e6);
                rep.put("merge", mj);
            }
            if (preview && (previewFailed || !rep.files.has("png"))) {
                if (!previewFailed) rep.warn("no preview: nothing was merged");
                status = "failed";
            }
        } catch (Exception e) {
            Log.e(TAG, "raw burst", e);
            rep.warn("raw burst: " + e);
            status = "failed";
        } finally {
            if (!joinDng()) status = "failed";  // before the burst is freed: the DNG thread reads its frames
            NativeRaw.burstFree(b);
        }
        try {
            JSONArray fj = new JSONArray();
            for (Frame f : frames) fj.put(f.json());
            raw.put("frames", fj);
        } catch (Exception e) {
            rep.warn("frames report: " + e);
            status = "failed";
        }
        if (cam.burstShutterNs > 0)
            rep.timing("shutter_to_saved_ms", (SystemClock.elapsedRealtimeNanos() - cam.burstShutterNs) / 1e6);
        final String fs = status;
        restoreUserControls(cam);
        cam.setRawMode(false, () -> host.ui(() -> host.finishRun(runId, fs)));
    }

    /**
     * The merged DNG rendered for the gallery (core raw_render, half resolution): photo_&lt;run&gt;_raw.png or _hdr.png,
     * white-balanced and colour-corrected with the reference frame's capture result, its iTXt naming the DNG it shows.
     * Returns the report's preview entry; a failed preview is a warning and fails the run.
     */
    private JSONObject preview(long b, int slot, CameraCharacteristics cc, Frame ref, int white, String dng, int n)
            throws JSONException {
        Report rep = host.report(runId);
        Integer cfa = cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT);
        double[] gains = null, ccm = null;
        String gainsSrc = "none", ccmSrc = "identity";
        android.hardware.camera2.params.RggbChannelVector gv = ref.result.get(CaptureResult.COLOR_CORRECTION_GAINS);
        if (gv != null) {
            gains = new double[]{gv.getRed(), gv.getGreenEven(), gv.getGreenOdd(), gv.getBlue()};
            gainsSrc = "color_correction_gains";
        } else {
            android.util.Rational[] nc = ref.result.get(CaptureResult.SENSOR_NEUTRAL_COLOR_POINT);
            if (nc != null && nc.length == 3)
                gains = gainsFromNeutral(nc[0].doubleValue(), nc[1].doubleValue(), nc[2].doubleValue());
            if (gains != null) gainsSrc = "sensor_neutral_color_point";
        }
        if (gains == null) gains = new double[]{1, 1, 1, 1};
        android.hardware.camera2.params.ColorSpaceTransform ct = ref.result.get(CaptureResult.COLOR_CORRECTION_TRANSFORM);
        if (ct != null) {
            ccm = new double[9];
            for (int r = 0; r < 3; r++)
                for (int c = 0; c < 3; c++) ccm[3 * r + c] = ct.getElement(c, r).doubleValue();
            ccmSrc = "color_correction_transform";
        } else {
            ccm = new double[]{1, 0, 0, 0, 1, 0, 0, 0, 1};
        }
        double black = (ref.black[0] + ref.black[1] + ref.black[2] + ref.black[3]) / 4.0;
        double whiteDn = white - black;
        if (!hdr && photo) return photo(b, slot, ref, cfa, gains, gainsSrc, ccm, ccmSrc, whiteDn, dng, n);
        String name = "photo_" + runId + (hdr ? "_hdr" : "_raw") + ".png";
        JSONObject render = new JSONObject().put("cfa", cfa == null ? JSONObject.NULL : cfa)
                .put("gains", new JSONArray(gains)).put("gains_source", gainsSrc).put("ccm", new JSONArray(ccm))
                .put("ccm_source", ccmSrc).put("white_dn", whiteDn).put("half_resolution", true)
                .put("tone", hdr ? "extended Reinhard on luminance up to the merge's clip level" : "clip at the reference's white");
        JSONObject meta = new JSONObject().put("schema", "holoscope.preview/1").put("run_id", runId)
                .put("camera", host.cam().cameraId()).put("what", (hdr ? "HDR" : "RAW") + " merge of " + n
                        + " frames, rendered preview of the DNG").put("dng", dng).put("render", render);
        double[] o4 = new double[4];
        int rc = cfa == null || cfa > 3 ? -1 : NativeRaw.burstMergedPreview(b, slot, cfa, gains, ccm, whiteDn, hdr,
                new File(host.outDir(), name).getPath(), new String[]{"holoscope", meta.toString()}, o4);
        render.put("rc", rc).put("compress", o4[0]).put("render_ms", o4[1]).put("png_ms", o4[2]);
        if (rc != 0) {
            rep.warn("preview failed " + rc + (cfa == null || cfa > 3 ? " (no Bayer layout)" : ""));
            previewFailed = true;
            return render;
        }
        rep.file("png", name);
        return render.put("png", name);
    }

    /**
     * A RAW shot from Photo: the merge rendered at full resolution as the shot's photo, photo_&lt;run&gt;.png (core
     * sharpen.hpp, MHC demosaic), its luminance sharpened against the lens blur measured at this focus distance
     * (Psf) unless the user turned sharpening off or none was measured near this focus. The DNG is not changed.
     */
    private JSONObject photo(long b, int slot, Frame ref, Integer cfa, double[] gains, String gainsSrc, double[] ccm,
                             String ccmSrc, double whiteDn, String dng, int n) throws JSONException {
        Report rep = host.report(runId);
        CameraController cam = host.cam();
        String name = "photo_" + runId + ".png";
        JSONObject sh = new JSONObject().put("requested", sharpenOn);
        double sigma = 0;
        if (sharpenOn) {
            Psf psf = Psf.lookup(psfTable(cam), android.os.Build.MODEL, cam.cameraId(), ref.focusD);
            if (psf != null) {
                sigma = psf.sigmaPx;
                sh.put("sigma_px", psf.sigmaPx).put("psf_focus_d", psf.focusD).put("psf_source", psf.source)
                        .put("target_sigma_px", 0.8 * psf.sigmaPx);
            } else {
                sh.put("not_sharpened", "no blur measured within " + Psf.MAX_DIOPTERS + " D of "
                        + (Float.isNaN(ref.focusD) ? "an unknown focus" : String.format(java.util.Locale.US,
                        "%.2f D", ref.focusD)));
            }
        }
        sh.put("applied", sigma > 0);
        JSONObject render = new JSONObject().put("cfa", cfa == null ? JSONObject.NULL : cfa)
                .put("gains", new JSONArray(gains)).put("gains_source", gainsSrc).put("ccm", new JSONArray(ccm))
                .put("ccm_source", ccmSrc).put("white_dn", whiteDn).put("full_resolution", true)
                .put("demosaic", "malvar-he-cutler").put("tone", "clip at the reference's white").put("sharpen", sh);
        JSONObject meta = new JSONObject().put("schema", "holoscope.raw-photo/1").put("run_id", runId)
                .put("camera", cam.cameraId()).put("what", "RAW merge of " + n + " frames"
                        + (sigma > 0 ? ", sharpened against the measured lens blur" : "")).put("dng", dng)
                .put("source", rep.source()).put("render", render);
        host.progress(previewLabel + (sigma > 0 ? ": sharpening the photo…" : ": rendering the photo…"));
        double[] info = new double[11];
        int rc = cfa == null || cfa > 3 ? -1 : NativeRaw.burstMergedPhoto(b, slot, cfa, gains, ccm, whiteDn, sigma,
                new File(host.outDir(), name).getPath(), new String[]{"holoscope", meta.toString()}, info);
        render.put("rc", rc).put("demosaic_ms", info[7]).put("srgb_ms", info[9]).put("png_ms", info[10]);
        if (sigma > 0) {
            sh.put("noise_power", info[0]).put("prior_amplitude", info[1]).put("c", info[2])
                    .put("weights", new JSONArray(new double[]{info[3], info[4], info[5], info[6]}))
                    .put("sharpen_ms", info[8]);
            rep.timing("sharpen_ms", info[8]);
        }
        rep.timing("photo_render_ms", info[7] + info[8] + info[9] + info[10]);
        if (rc != 0) {
            rep.warn("photo failed " + rc + (cfa == null || cfa > 3 ? " (no Bayer layout)" : ""));
            previewFailed = true;
            return render;
        }
        rep.file("png", name);
        return render.put("png", name);
    }

    /** The blur table: psf.json in the app's folder if there is one, else the app's own (assets/psf.json). */
    private String psfTable(CameraController cam) {
        File f = new File(host.outDir(), "psf.json");
        try {
            try (java.io.InputStream in = f.isFile() && f.length() < (1 << 20) ? new java.io.FileInputStream(f)
                    : cam.context().getAssets().open("psf.json")) {
                java.io.ByteArrayOutputStream o = new java.io.ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                for (int k; (k = in.read(buf)) > 0; ) o.write(buf, 0, k);
                return new String(o.toByteArray(), java.nio.charset.StandardCharsets.UTF_8);
            }
        } catch (java.io.IOException e) {
            Log.w(TAG, "psf table unreadable", e);
            return null;
        }
    }
    /** White-balance gains (R, G even, G odd, B) from the neutral colour point: green over each channel. Pure. */
    static double[] gainsFromNeutral(double r, double g, double b) {
        if (!(r > 0) || !(g > 0) || !(b > 0)) return null;
        return new double[]{g / r, 1, 1, g / b};
    }

    private String description(Frame f, String what) {
        try {
            return new JSONObject().put("schema", "holoscope.dng/1").put("run_id", runId).put("what", what)
                    .put("index", f.index).put("t_ns", f.tNs).put("frame_number", f.frameNumber)
                    .put("focus_d", Float.isNaN(f.focusD) ? JSONObject.NULL : f.focusD)
                    .put("frame_duration_ns", f.frameDurationNs).put("black_source", f.blackSource).toString();
        } catch (JSONException e) {
            return "";
        }
    }
}
