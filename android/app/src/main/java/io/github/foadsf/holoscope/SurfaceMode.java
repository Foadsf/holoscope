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
    /** Slices and span around the current focus: 0.125 D steps over 3 D (about 18 mm at 120 mm). */
    static final int SLICES = 25;
    static final float SPAN_D = 3.0f;
    static final double COC_PX = 2.0;
    static final int MIN_SLICES = 5;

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

    static void start(CaptureActions.Host host, String runId, Done cb) {
        host.begin(runId, "surface");
        final Report rep = host.report();
        final CameraController cam = host.cam();
        if (!cam.manualFocus() || cam.analysisSize() == null || !Native.LOADED) {
            rep.warn(!cam.manualFocus() ? "this camera has no manual focus" : cam.analysisSize() == null
                    ? "no analysis stream" : "native library missing");
            host.finishRun("failed");
            cb.done("failed", runId, null, "Surface needs manual focus and the analysis stream");
            return;
        }
        TotalCaptureResult last = cam.lastResult();
        Float now = last == null ? null : last.get(CaptureResult.LENS_FOCUS_DISTANCE);
        float max = cam.minFocusDiopters();
        float[] r = range(now != null ? now : cam.controls.focusDiopters, max);
        host.setStatus(String.format(Locale.US, "surface: %d slices %.2f–%.2f D…", SLICES, r[0], r[1]));
        new Thread(() -> run(host, runId, r[0], r[1], cb), "surface").start();
    }

    /** SPAN_D around d0, kept inside [0, max] at full width where the lens allows. */
    static float[] range(float d0, float max) {
        float lo = d0 - SPAN_D / 2, hi = d0 + SPAN_D / 2;
        if (lo < 0) {
            hi = Math.min(max, hi - lo);
            lo = 0;
        }
        if (hi > max) {
            lo = Math.max(0, lo - (hi - max));
            hi = max;
        }
        return new float[]{lo, hi};
    }

    private static void run(CaptureActions.Host host, String runId, float lo, float hi, Done cb) {
        final Report rep = host.report();
        final CameraController cam = host.cam();
        final long t0 = SystemClock.elapsedRealtimeNanos();
        CameraCharacteristics ch = cam.characteristics();
        float[] fls = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
        float[] aps = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);
        SizeF phys = ch.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        Integer cal = ch.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
        final boolean calibrated = cal != null && cal == CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_CALIBRATED;
        final double f = fls != null && fls.length > 0 ? fls[0] * 1e-3 : 4.3e-3;
        final double fNum = aps != null && aps.length > 0 ? aps[0] : 1.7;
        final int aw = cam.analysisSize().getWidth();
        final double pixelM = phys != null ? phys.getWidth() * 1e-3 / aw : 1.4e-6 * 4032.0 / aw;
        final double ref = 0.5 * (lo + hi);
        double[] planned = new double[SLICES];
        for (int i = 0; i < SLICES; i++) planned[i] = lo + (hi - lo) * i / (SLICES - 1);
        final double dof = DepthFromFocus.dofDiopters(ref, f, fNum, pixelM, COC_PX);
        final int fitHalf = DepthFromFocus.fitHalf(planned, dof);
        final DepthFromFocus[] dff = new DepthFromFocus[1];
        final double[] prev = {Double.NEGATIVE_INFINITY};
        final int[] used = {0}, skipped = {0}, unsettled = {0};
        String status = "failed", msg;
        File heightPng = null;
        try {
            int got = StackCapture.run(cam, lo, hi, SLICES, (i, y, w, h, req, reported, settled) -> {
                double d = reported != null ? reported : req;
                if (!settled) unsettled[0]++;
                if (d <= prev[0]) {  // repeated or backwards: the lens did not move (end stop), as load_stack drops
                    skipped[0]++;
                    return;
                }
                prev[0] = d;
                if (dff[0] == null) dff[0] = new DepthFromFocus(w, h, fitHalf);
                dff[0].addSlice(y, w, d, DepthFromFocus.breathingScale(d, ref, f));
                used[0]++;
            });
            rep.param("lo", lo).param("hi", hi).param("n", SLICES).param("fit_half", fitHalf).param("dof_d", dof)
                    .param("focus_calibration", cal == null ? "unknown" : cal == 2 ? "calibrated" : cal == 1
                            ? "approximate" : "uncalibrated").param("analysis", aw + "x" + cam.analysisSize().getHeight());
            rep.put("slices", new JSONObject().put("delivered", got).put("used", used[0]).put("skipped", skipped[0])
                    .put("unsettled", unsettled[0]));
            rep.timing("capture_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
            if (dff[0] == null || used[0] < MIN_SLICES) {
                msg = "too few slices: " + used[0] + " of " + SLICES;
                rep.warn(msg);
            } else {
                long t1 = SystemClock.elapsedRealtimeNanos();
                DepthFromFocus.Result res = dff[0].finish();
                boolean[] valid = new boolean[res.depthD.length];
                for (int i = 0; i < valid.length; i++) valid[i] = res.valid(i);
                // The map is turned upright (the preview's turn at the natural orientation) so that its scale bar and
                // text read; the gallery turns sensor-frame pictures by that turn, so the saved picture is turned back.
                int turn = turn(ch);
                SurfaceMap map = SurfaceMap.from(res.depthD, valid, res.gridW, res.gridH, calibrated).rotated(turn);
                rep.timing("dff_ms", (SystemClock.elapsedRealtimeNanos() - t1) / 1e6);
                SurfaceMap.Roughness all = map.roughness(0, 0, map.gw, map.gh);
                File dir = host.outDir();
                File aif = new File(dir, "photo_" + runId + "_aif.png");
                heightPng = new File(dir, "photo_" + runId + "_height.png");
                File bin = new File(dir, "surface_" + runId + ".bin");
                savePng(grey(res.aif, res.width, res.height), aif);
                boolean swap = turn == 90 || turn == 270;
                Bitmap up = render(map, res.stride, swap ? res.height : res.width, swap ? res.width : res.height, all,
                        null);
                android.graphics.Matrix back = new android.graphics.Matrix();
                back.postRotate(-turn);
                savePng(Bitmap.createBitmap(up, 0, 0, up.getWidth(), up.getHeight(), back, false), heightPng);
                save(map, res.stride, bin);
                rep.param("turn", turn);
                rep.put("surface", new JSONObject().put("grid", map.gw + "x" + map.gh).put("valid_cells", map.validCells)
                        .put("valid_fraction", map.validCells / (double) (map.gw * map.gh)).put("unit", map.unit())
                        .put("lo", map.lo).put("hi", map.hi).put("ra", all.ra).put("rq", all.rq)
                        .put("noise_floor", res.noiseFloor).put("gate", GATE_NOTE));
                rep.file("aif", aif.getName()).file("height", heightPng.getName()).file("surface", bin.getName());
                status = map.validCells >= 3 ? "ok" : "failed";
                msg = map.validCells >= 3 ? String.format(Locale.US, "surface: %d%% of cells with a depth",
                        Math.round(100.0 * map.validCells / (map.gw * map.gh))) : "no cell has a depth (texture?)";
                if (map.validCells < 3) rep.warn(msg);
            }
        } catch (Exception e) {
            msg = "surface: " + e;
            rep.warn(msg);
            if (dff[0] != null) dff[0].close();
        }
        rep.timing("surface_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        final String fs = status, fm = msg;
        final File hp = "ok".equals(status) ? heightPng : null;
        host.ui(() -> {
            host.finishRun(fs);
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

    static Bitmap grey(byte[] y, int w, int h) {
        int[] px = new int[w * h];
        for (int i = 0; i < px.length; i++) {
            int v = y[i] & 0xFF;
            px[i] = 0xFF000000 | v << 16 | v << 8 | v;
        }
        return Bitmap.createBitmap(px, w, h, Bitmap.Config.ARGB_8888);
    }

    static void savePng(Bitmap b, File f) throws IOException {
        try (OutputStream o = new FileOutputStream(f)) {
            if (!b.compress(Bitmap.CompressFormat.PNG, 100, o)) throw new IOException("png " + f.getName());
        }
    }

    static String fmt(double v, boolean calibrated) {
        return Double.isNaN(v) ? "—" : calibrated ? String.format(Locale.US, "%.1f µm", v)
                : String.format(Locale.US, "%.3f (relative)", v);
    }

    /**
     * The height map at image size (cells drawn as blocks), a scale bar with its limits and unit underneath, and the
     * Ra/Rq of the region (cells; null: the whole map, given as r) and the gate note. Region drawn as a white box.
     */
    public static Bitmap render(SurfaceMap m, int stride, int w, int h, SurfaceMap.Roughness r, Rect region) {
        Bitmap cells = Bitmap.createBitmap(m.argb(), m.gw, m.gh, Bitmap.Config.ARGB_8888);
        float s = Math.max(1f, w / 1000f);  // text and bar scale with the image
        int bar = Math.round(28 * s), pad = Math.round(10 * s), text = Math.round(20 * s);
        int legend = pad + bar + pad + 4 * (text + pad);
        Bitmap out = Bitmap.createBitmap(w, h + legend, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(out);
        c.drawColor(Color.BLACK);
        c.drawBitmap(cells, new Rect(0, 0, m.gw, m.gh), new Rect(0, 0, m.gw * stride, m.gh * stride), null);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        if (region != null) {
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(3 * s);
            p.setColor(Color.WHITE);
            c.drawRect(region.left * stride, region.top * stride, region.right * stride, region.bottom * stride, p);
            p.setStyle(Paint.Style.FILL);
        }
        int y0 = h + pad;
        for (int x = pad; x < w - pad; x++) {
            p.setColor(SurfaceMap.colour((x - pad) / (double) (w - 2 * pad - 1)));
            c.drawRect(x, y0, x + 1, y0 + bar, p);
        }
        p.setColor(Color.WHITE);
        p.setTextSize(text);
        int ty = y0 + bar + pad + text;
        String unit = m.unit();
        c.drawText(fmt(m.lo, m.calibrated), pad, ty, p);
        String hiS = fmt(m.hi, m.calibrated);
        c.drawText(hiS, w - pad - p.measureText(hiS), ty, p);
        String mid = "height above the fitted plane, " + unit + (m.calibrated ? "" : " (focus distance not calibrated)");
        c.drawText(mid, (w - p.measureText(mid)) / 2f, ty, p);
        ty += text + pad;
        String rr = r == null ? "" : String.format(Locale.US, "%s: Ra %s   Rq %s   (%d of %d cells with a depth)",
                region == null ? "whole map" : "region", fmt(r.ra, m.calibrated), fmt(r.rq, m.calibrated), r.cells,
                r.total);
        c.drawText(rr, pad, ty, p);
        p.setColor(0xFFFFB300);
        p.setTextSize(text * 0.8f);
        ty += text + pad;
        int cut = GATE_NOTE.indexOf(". ") + 1;
        c.drawText(GATE_NOTE.substring(0, cut), pad, ty, p);
        c.drawText(GATE_NOTE.substring(cut + 1), pad, ty + text, p);
        return out;
    }

    static void save(SurfaceMap m, int stride, File f) throws IOException {
        try (DataOutputStream o = new DataOutputStream(new FileOutputStream(f))) {
            o.writeInt(0x53524631);  // "SRF1"
            o.writeInt(m.gw);
            o.writeInt(m.gh);
            o.writeInt(stride);
            o.writeBoolean(m.calibrated);
            o.writeFloat(m.lo);
            o.writeFloat(m.hi);
            o.writeInt(m.validCells);
            for (float v : m.h) o.writeFloat(v);
        }
    }

    /** Reads what save() wrote; [0] the map, [1] the stride (Integer). */
    public static Object[] load(File f) throws IOException {
        try (DataInputStream in = new DataInputStream(new java.io.BufferedInputStream(new FileInputStream(f)))) {
            if (in.readInt() != 0x53524631) throw new IOException("not a surface file");
            int gw = in.readInt(), gh = in.readInt(), stride = in.readInt();
            boolean cal = in.readBoolean();
            float lo = in.readFloat(), hi = in.readFloat();
            int valid = in.readInt();
            float[] h = new float[gw * gh];
            for (int i = 0; i < h.length; i++) h[i] = in.readFloat();
            return new Object[]{SurfaceMap.of(gw, gh, h, cal, lo, hi, valid), stride};
        }
    }
}
