package io.github.foadsf.holoscope;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Rect;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.os.SystemClock;
import android.util.SizeF;

import org.json.JSONObject;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.Locale;

/**
 * Surface mode: the shutter takes a focus stack around the current focus from the analysis stream (StackCapture),
 * runs depth from focus in the core (DepthFromFocus), removes the plane and saves, for the gallery,
 * photo_&lt;run&gt;_aif.png (all-in-focus) and photo_&lt;run&gt;_height.png (colour height map with its scale bar,
 * units, Ra/Rq over the map and the gate status), plus surface_&lt;run&gt;.bin for the region picker
 * (ui.SurfaceActivity). The report is report_&lt;run&gt;.json, action "surface".
 */
public final class SurfaceMode {
    /** Hole fill: radius in cells and the measured neighbours a hole needs (of 24 in a 5 x 5 box). */
    static final int FILL_R = 2, FILL_MIN = 8;
    /**
     * Surface's depth-from-focus geometry (Stack mode keeps the defaults): a 49 x 49 px focus box, a centroid over
     * +-8 slices (+-1 D at SurfacePlan.STEP_D) and a half-peak fit threshold. Chosen on the old bench's training pair
     * tdffc/tdffd (every 2nd slice, 0.12 D, as the app takes them) over stride {4, 8, 16} x box radius {6, 12, 24} x
     * half-window {4, 6, 8} x threshold {1/3, 1/2}: valid cells 7 % -> 23 % per stack, and the pair's RMS depth
     * difference over cells valid in both 0.66 -> 0.08 D. The best values sit at the sweep's edge; not extended.
     */
    static final int WINDOW_R = 24, FIT_HALF = 8;
    static final double THRESHOLD = 0.5;
    static final double COC_PX = 2.0;
    static final int MIN_SLICES = 5;
    /** Below this share of cells with a depth the map says it is sparse. */
    static final double SPARSE = 0.20;

    /** On screen and in every saved map: depth from focus has not passed its repeatability gates. */
    public static final String GATE_NOTE = "Not validated: depth-from-focus repeatability gates G-TOPO-DFF-1 and "
            + "G-TOPO-DFF-1b FAIL on the bench (0.57 mm RMS between two stacks against 0.49 mm; 20 % of cells "
            + "reported against 30 %). Cells without a single focus peak are not removed on the phone.";

    public interface Done {
        /** On the UI thread after the run's report is written; heightPng null when nothing was saved. */
        void done(String status, String runId, File heightPng, String message);
    }

    private SurfaceMode() {
    }

    /** Thrown when the gate refuses the commit: the run was cancelled before it wrote a file. */
    private static final class CancelledException extends Exception {
    }

    static void start(CaptureActions.Host host, String runId, Done cb) {
        host.begin(runId, "surface");
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        if (!cam.manualFocus() || cam.analysisSize() == null || !Native.LOADED) {
            rep.warn(!cam.manualFocus() ? "this camera has no manual focus" : cam.analysisSize() == null
                    ? "no analysis stream" : "native library missing");
            host.finishRun(runId, "failed");
            cb.done("failed", runId, null, "Surface needs manual focus and the analysis stream");
            return;
        }
        // Centre the stack on the scene: a focus search over the lens's whole range first (as Photo mode's shutter
        // does), else the focus in use.
        final float max = cam.minFocusDiopters();
        host.setStatus("surface: finding focus…");
        cam.focusSearch(0f, max, SEARCH_STEPS, (peak, steps, scores) -> {
            if (cam.analysisSize() == null) {  // closed or lost during the search (issue #86): end the run here
                rep.warn("camera closed during the focus search");
                host.ui(() -> {
                    host.finishRun(runId, "failed");
                    cb.done("failed", runId, null, "surface: camera closed during the focus search");
                });
                return;
            }
            if (host.gate(runId).cancelled()) {  // cancelled during the search (issue #124): no stack
                host.ui(() -> {
                    host.finishRun(runId, "cancelled");
                    cb.done("cancelled", runId, null, CANCELLED);
                });
                return;
            }
            TotalCaptureResult last = cam.lastResult();
            Float now = last == null ? null : last.get(CaptureResult.LENS_FOCUS_DISTANCE);
            float centre = !Double.isNaN(peak) ? (float) peak : now != null ? now : cam.controls.focusDiopters;
            rep.param("focus_search_peak", Double.isNaN(peak) ? "none" : peak).param("centre", centre);
            if (Double.isNaN(peak)) rep.warn("no focus peak found: the stack is centred on the focus in use");
            // the stack spans the scene's focus span from the search's tiles (SurfacePlan), not a fixed ±1.5 D
            SurfacePlan plan = SurfacePlan.of(steps, cam.lastSearchTiles(), centre, max);
            try {
                org.json.JSONArray tp = new org.json.JSONArray();
                for (double p : plan.tilePeaks) tp.put(Double.isNaN(p) ? JSONObject.NULL : p);
                rep.put("plan", new JSONObject().put("tiles_with_peak", plan.tilesWithPeak).put("tile_peaks_d", tp)
                        .put("lo", plan.lo).put("hi", plan.hi).put("n", plan.n));
            } catch (org.json.JSONException ignored) {
            }
            String m = String.format(Locale.US, "surface: %d slices %.2f–%.2f D, hold still…", plan.n, plan.lo,
                    plan.hi);
            host.ui(() -> host.setStatus(m));
            new Thread(() -> run(host, runId, plan.lo, plan.hi, plan.n, cb), "surface").start();
        });
    }

    static final int SEARCH_STEPS = 21;
    /** The status line after a cancel: nothing of the run is saved but its report. */
    static final String CANCELLED = "Surface cancelled; nothing saved";

    /**
     * The map's coverage line: measured and filled shares apart, e.g. "Sparse: 17.7 % measured, 3.7 % filled (...)".
     * "Sparse" below SPARSE measured; null when the map is not sparse and nothing was filled.
     */
    static String coverageLine(int validCells, int filledCells, int cells) {
        double measured = validCells / (double) Math.max(1, cells), filled = filledCells / (double) Math.max(1, cells);
        if (measured >= SPARSE && filledCells == 0) return null;
        String s = String.format(Locale.US, "%s: %.1f %% measured, %.1f %% filled", measured < SPARSE ? "Sparse"
                : "Coverage", 100 * measured, 100 * filled);
        return filledCells > 0 ? s + " (filled cells dimmed: not measured, not in the limits or Ra/Rq)." : s + ".";
    }

    /** Cells per flag bit (topo_dff.hpp): why cells have no depth. */
    /**
     * The report's "surface" object. With fewer than 3 cells with a depth, lo, hi, ra and rq are NaN: they are written as
     * null (JSONObject refuses NaN, which threw before the report's surface and files were written; issue #87).
     */
    static JSONObject surfaceJson(SurfaceMap map, SurfaceMap.Roughness all, double noiseFloor, JSONObject flags)
            throws org.json.JSONException {
        return new JSONObject().put("grid", map.gw + "x" + map.gh).put("valid_cells", map.validCells)
                .put("filled_cells", map.filledCells)
                .put("shown_fraction", (map.validCells + map.filledCells) / (double) (map.gw * map.gh))
                .put("valid_fraction", map.validCells / (double) (map.gw * map.gh)).put("unit", map.unit())
                .put("lo", Plane.json(map.lo)).put("hi", Plane.json(map.hi)).put("ra", Plane.json(all.ra))
                .put("rq", Plane.json(all.rq)).put("noise_floor", Plane.json(noiseFloor)).put("flags", flags)
                .put("gate", GATE_NOTE);
    }

    /**
     * Whether the shutter's Surface run opens its result screen: only with a height map and the phone unlocked. The
     * main screen shows over the lock screen and the result screen does not, so on a locked phone opening it would hide
     * the app behind the lock screen and close the camera.
     */
    static boolean opensResult(boolean hasHeightMap, boolean keyguardLocked) {
        return hasHeightMap && !keyguardLocked;
    }

    static JSONObject flagCounts(byte[] flags) throws org.json.JSONException {
        int[] c = new int[4];
        for (byte b : flags)
            for (int k = 0; k < 4; k++) if ((b & (1 << k)) != 0) c[k]++;
        return new JSONObject().put("valid", c[0]).put("edge_peak", c[1]).put("low_contrast", c[2])
                .put("bad_fit", c[3]).put("cells", flags.length);
    }


    /** Ends a run whose camera closed before the stack started, the way run()'s tail ends a failed run (AN-8). */
    private static void endClosed(CaptureActions.Host host, String runId, Done cb, String msg) {
        host.report(runId).warn(msg);
        host.ui(() -> {
            host.finishRun(runId, "failed");
            cb.done("failed", runId, null, msg);
        });
    }

    private static void run(CaptureActions.Host host, String runId, float lo, float hi, int n, Done cb) {
        final Report rep = host.report(runId);
        final CameraController cam = host.cam();
        final long t0 = SystemClock.elapsedRealtimeNanos();
        CameraCharacteristics ch = cam.characteristics();
        if (ch == null) {  // AN-8: closed after the focus search's analysisSize() check; end cleanly as "camera closed"
            endClosed(host, runId, cb, "surface: camera closed before the stack");
            return;
        }
        float[] fls = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
        float[] aps = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);
        SizeF phys = ch.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        Integer cal = ch.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
        final boolean calibrated = cal != null && cal == CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_CALIBRATED;
        // the lens as the newest frame reports it (a zoom lens or a variable aperture), else as listed (#113 part 3)
        TotalCaptureResult lr = cam.lastResult();
        final double f = CameraController.lensValue(lr == null ? null : lr.get(CaptureResult.LENS_FOCAL_LENGTH), fls,
                4.3) * 1e-3;
        final double fNum = CameraController.lensValue(lr == null ? null : lr.get(CaptureResult.LENS_APERTURE), aps, 1.7);
        // Full-resolution stills where the photo stream is NV21: at the analysis size (640 px) one depth of field
        // spans about 3 D, the whole stack, and almost no cell finds a peak (phone run 2026-12-05 12:09, 1.3 %).
        final boolean photo = cam.photoSize() != null && !cam.photoIsJpeg();
        final android.util.Size src = photo ? cam.photoSize() : cam.analysisSize();
        if (src == null) {  // AN-8: same close, between the search callback and here
            endClosed(host, runId, cb, "surface: camera closed before the stack");
            return;
        }
        final int aw = src.getWidth();
        final double pixelM = phys != null ? phys.getWidth() * 1e-3 / aw : 1.4e-6 * 4032.0 / aw;
        final double ref = 0.5 * (lo + hi);
        double[] planned = new double[n];
        for (int i = 0; i < n; i++) planned[i] = lo + (hi - lo) * i / (n - 1);
        final double dof = DepthFromFocus.dofDiopters(ref, f, fNum, pixelM, COC_PX);
        // the depth-of-field window (DepthFromFocus.fitHalf) for analysis-size slices; FIT_HALF for full stills
        final int fitHalf = photo ? FIT_HALF : DepthFromFocus.fitHalf(planned, dof);
        final int windowR = photo ? WINDOW_R : DepthFromFocus.WINDOW_R;
        final double threshold = photo ? THRESHOLD : DepthFromFocus.THRESHOLD;
        final DepthFromFocus[] dff = new DepthFromFocus[1];
        final double[] prev = {Double.NEGATIVE_INFINITY};
        final int[] used = {0}, skipped = {0}, unsettled = {0};
        String status = "failed", msg;
        File heightPng = null;
        try {
            final RunGate gate = host.gate(runId);
            host.fraction(runId, 0f);
            int got = StackCapture.run(cam, lo, hi, n, photo, gate, (i, y, w, h, req, reported, settled, still) -> {
                host.fraction(runId, (i + 1) / (float) n);  // slices taken
                double d = reported != null ? reported : req;
                if (!settled) unsettled[0]++;
                if (d <= prev[0]) {  // repeated or backwards: the lens did not move (end stop), as load_stack drops
                    skipped[0]++;
                    return;
                }
                prev[0] = d;
                if (dff[0] == null)
                    dff[0] = new DepthFromFocus(w, h, DepthFromFocus.STRIDE, windowR, fitHalf, threshold);
                if (still != null) dff[0].addSliceNv21(y, d, DepthFromFocus.breathingScale(d, ref, f));  // colour
                else dff[0].addSlice(y, w, d, DepthFromFocus.breathingScale(d, ref, f));
                used[0]++;
            });
            host.fraction(runId, Float.NaN);  // depth from focus: its length is not known
            rep.param("lo", lo).param("hi", hi).param("n", n).param("fit_half", fitHalf).param("window_r", windowR)
                    .param("threshold", threshold).param("dof_d", dof)
                    .param("focus_calibration", cal == null ? "unknown" : cal == 2 ? "calibrated" : cal == 1
                            ? "approximate" : "uncalibrated").param("slices_from", (photo ? "photo " : "analysis ") + aw + "x" + src.getHeight());
            rep.put("slices", new JSONObject().put("delivered", got).put("used", used[0]).put("skipped", skipped[0])
                    .put("unsettled", unsettled[0]));
            rep.timing("capture_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
            if (gate.cancelled()) {
                status = "cancelled";
                msg = CANCELLED;
                if (dff[0] != null) dff[0].close();
            } else if (dff[0] == null || used[0] < MIN_SLICES) {
                msg = "too few slices: " + used[0] + " of " + n;
                rep.warn(msg);
            } else {
                long t1 = SystemClock.elapsedRealtimeNanos();
                DepthFromFocus.Result res = dff[0].finish();
                boolean[] valid = new boolean[res.depthD.length];
                for (int i = 0; i < valid.length; i++) valid[i] = res.valid(i);
                // The map is turned upright (the preview's turn at the natural orientation) so that its scale bar and
                // text read; the gallery turns sensor-frame pictures by that turn, so the saved picture is turned back.
                int turn = turn(ch);
                // small holes filled from measured neighbours (1/sigma^2-weighted median), shown dimmed as filled
                boolean[] filled = SurfaceMap.fillHoles(res.depthD, res.sigmaD, valid, res.gridW, res.gridH, FILL_R,
                        FILL_MIN);
                SurfaceMap map = SurfaceMap.from(res.depthD, valid, res.gridW, res.gridH, calibrated, filled)
                        .rotated(turn);
                rep.timing("dff_ms", (SystemClock.elapsedRealtimeNanos() - t1) / 1e6);
                SurfaceMap.Roughness all = map.roughness(0, 0, map.gw, map.gh);
                if (!gate.commit()) throw new CancelledException();  // cancelled during depth from focus: no file
                File dir = host.outDir();
                File aif = new File(dir, "photo_" + runId + "_aif.png");
                heightPng = new File(dir, "photo_" + runId + "_height.png");
                File bin = new File(dir, "surface_" + runId + ".bin");
                // natively, as photos are: a 12 MP ARGB bitmap would take 48 MB; neutral chroma (luma slices)
                byte[] nv21 = java.util.Arrays.copyOf(res.aif, res.width * res.height
                        + 2 * ((res.width + 1) / 2) * ((res.height + 1) / 2));
                if (res.aifVu != null) System.arraycopy(res.aifVu, 0, nv21, res.width * res.height, res.aifVu.length);
                else java.util.Arrays.fill(nv21, res.width * res.height, nv21.length, (byte) 128);  // analysis: grey
                String meta = new JSONObject().put("camera", cam.cameraId()).put("run", runId)
                        .put("kind", "all-in-focus").toString();
                int prc = Native.writePngNv21(aif.getPath(), nv21, res.width, res.height, 0,
                        new String[]{"holoscope", meta}, 1);
                if (prc != 0) throw new IOException("all-in-focus png: " + prc);
                Bitmap up = render(map, res.stride, all, null);

                android.graphics.Matrix back = new android.graphics.Matrix();
                back.postRotate(-turn);
                savePng(Bitmap.createBitmap(up, 0, 0, up.getWidth(), up.getHeight(), back, false), heightPng);
                save(map, res.stride, bin);
                rep.param("turn", turn);
                rep.put("surface", surfaceJson(map, all, res.noiseFloor, flagCounts(res.flags)));
                rep.file("aif", aif.getName()).file("height", heightPng.getName()).file("surface", bin.getName());
                status = map.validCells >= 3 ? "ok" : "failed";
                msg = map.validCells >= 3 ? String.format(Locale.US, "surface: %d%% of cells with a depth",
                        Math.round(100.0 * map.validCells / (map.gw * map.gh))) : "no cell has a depth (texture?)";
                if (map.validCells < 3) rep.warn(msg);
            }
        } catch (CancelledException e) {
            status = "cancelled";
            msg = CANCELLED;
        } catch (Exception e) {
            msg = "surface: " + e;
            rep.warn(msg);
            if (dff[0] != null) dff[0].close();
        }
        rep.timing("surface_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        final String fs = status, fm = msg;
        final File hp = "ok".equals(status) ? heightPng : null;
        host.ui(() -> {
            host.finishRun(runId, fs);
            cb.done(fs, runId, hp, fm);
        });
    }

    /** Clockwise turn from the sensor frame to upright at the natural orientation (ui.PhotoOrientation.turnFor). */
    static int turn(CameraCharacteristics ch) {
        Integer so = ch.get(CameraCharacteristics.SENSOR_ORIENTATION);
        Integer facing = ch.get(CameraCharacteristics.LENS_FACING);
        int s = so == null ? 90 : so;
        return facing != null && facing == CameraCharacteristics.LENS_FACING_FRONT ? (360 - s % 360) % 360
                : ((s % 360) + 360) % 360;
    }

    static void savePng(Bitmap b, File f) throws IOException {
        try (OutputStream o = new FileOutputStream(f)) {
            if (!b.compress(Bitmap.CompressFormat.PNG, 100, o)) throw new IOException("png " + f.getName());
        }
    }

    /** A height (approximate: ≈ µm, ≈ mm from 1000 µm on, from the lens's reported focus) or a relative value. */
    public static String fmt(double v, boolean calibrated) {
        if (Double.isNaN(v)) return "—";
        if (!calibrated) return String.format(Locale.US, "%.3f (relative)", v);
        return Math.abs(v) >= 1000 ? String.format(Locale.US, "≈ %.2f mm", v / 1000)
                : String.format(Locale.US, "≈ %.1f µm", v);
    }

    /** Pixels per cell in render(): the map at least 1080 px wide so the text reads (memory stays ~12 MB). */
    public static int cellPx(SurfaceMap m, int stride) {
        return Math.max(1, (int) Math.ceil(1080.0 / Math.max(1, m.gw)));
    }

    /**
     * The height map (cells drawn as blocks of cellPx), the scale bar under it with its limits and unit, the Ra/Rq of
     * the region (cells; null: the whole map, given as r) and the gate note, each on its own line(s). The region is
     * drawn as a white box.
     */
    public static Bitmap render(SurfaceMap m, int stride, SurfaceMap.Roughness r, Rect region) {
        int k = cellPx(m, stride), w = m.gw * k, h = m.gh * k;
        Bitmap cells = Bitmap.createBitmap(m.argb(), m.gw, m.gh, Bitmap.Config.ARGB_8888);
        float text = w / 36f;
        int pad = Math.round(text / 2), bar = Math.round(text * 1.2f);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setTextSize(text);
        String scale = m.calibrated
                ? "height above the fitted plane, ≈ µm (from the lens's reported focus, not verified)"
                : "relative height above the fitted plane (focus distance not calibrated)";
        String rr = r == null ? "" : String.format(Locale.US, "%s: Ra %s, Rq %s (%d of %d cells with a depth)",
                region == null ? "whole map" : "region", fmt(r.ra, m.calibrated), fmt(r.rq, m.calibrated), r.cells,
                r.total);
        java.util.List<String> lines = new java.util.ArrayList<>();
        lines.add(scale);
        lines.addAll(wrap(rr, p, w - 2 * pad));
        Paint g = new Paint(p);
        g.setTextSize(text * 0.85f);
        g.setColor(0xFFFFB300);
        java.util.List<String> gate = new java.util.ArrayList<>();
        String cov = coverageLine(m.validCells, m.filledCells, m.gw * m.gh);
        if (cov != null) gate.addAll(wrap(cov, g, w - 2 * pad));
        gate.addAll(wrap(GATE_NOTE, g, w - 2 * pad));
        float lh = text * 1.3f, gh = text * 0.85f * 1.3f;
        int legend = Math.round(pad + bar + pad + lh * (1 + lines.size()) + gh * gate.size() + pad);
        Bitmap out = Bitmap.createBitmap(w, h + legend, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(out);
        c.drawColor(Color.BLACK);
        c.drawBitmap(cells, new Rect(0, 0, m.gw, m.gh), new Rect(0, 0, w, h), null);
        if (region != null) {
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(Math.max(2f, k / 2f));
            p.setColor(Color.WHITE);
            c.drawRect(region.left * k, region.top * k, region.right * k, region.bottom * k, p);
            p.setStyle(Paint.Style.FILL);
        }
        int y0 = h + pad;
        for (int x = pad; x < w - pad; x++) {
            p.setColor(SurfaceMap.colour((x - pad) / (double) (w - 2 * pad - 1)));
            c.drawRect(x, y0, x + 1, y0 + bar, p);
        }
        p.setColor(Color.WHITE);
        float ty = y0 + bar + pad + text;
        String loS = fmt(m.lo, m.calibrated), hiS = fmt(m.hi, m.calibrated);
        c.drawText(loS, pad, ty, p);
        c.drawText(hiS, w - pad - p.measureText(hiS), ty, p);
        for (String l : lines) {
            ty += lh;
            c.drawText(l, pad, ty, p);
        }
        ty += pad / 2f;
        for (String l : gate) {
            ty += gh;
            c.drawText(l, pad, ty, g);
        }
        return out;
    }

    /** Words of s in lines no wider than width with paint p. */
    static java.util.List<String> wrap(String s, Paint p, float width) {
        java.util.List<String> out = new java.util.ArrayList<>();
        StringBuilder line = new StringBuilder();
        for (String word : s.split(" ")) {
            String t = line.length() == 0 ? word : line + " " + word;
            if (line.length() > 0 && p.measureText(t) > width) {
                out.add(line.toString());
                line = new StringBuilder(word);
            } else {
                line = new StringBuilder(t);
            }
        }
        if (line.length() > 0) out.add(line.toString());
        return out;
    }

    static void save(SurfaceMap m, int stride, File f) throws IOException {
        try (DataOutputStream o = new DataOutputStream(new java.io.BufferedOutputStream(new FileOutputStream(f)))) {
            o.writeInt(0x53524632);  // "SRF2": SRF1 plus the filled mask
            o.writeInt(m.gw);
            o.writeInt(m.gh);
            o.writeInt(stride);
            o.writeBoolean(m.calibrated);
            o.writeFloat(m.lo);
            o.writeFloat(m.hi);
            o.writeInt(m.validCells);
            for (float v : m.h) o.writeFloat(v);
            for (boolean b : m.filled) o.writeBoolean(b);
        }
    }

    /** Reads what save() wrote; [0] the map, [1] the stride (Integer). */
    public static Object[] load(File f) throws IOException {
        try (DataInputStream in = new DataInputStream(new java.io.BufferedInputStream(new FileInputStream(f)))) {
            int magic = in.readInt();
            if (magic != 0x53524631 && magic != 0x53524632) throw new IOException("not a surface file");
            int gw = in.readInt(), gh = in.readInt(), stride = in.readInt();
            boolean cal = in.readBoolean();
            float lo = in.readFloat(), hi = in.readFloat();
            int valid = in.readInt();
            float[] h = new float[gw * gh];
            for (int i = 0; i < h.length; i++) h[i] = in.readFloat();
            boolean[] filled = new boolean[h.length];
            if (magic == 0x53524632) for (int i = 0; i < h.length; i++) filled[i] = in.readBoolean();
            return new Object[]{SurfaceMap.of(gw, gh, h, cal, lo, hi, valid, filled), stride};
        }
    }
}
