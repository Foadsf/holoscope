package io.github.foadsf.holoscope;

import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.params.BlackLevelPattern;
import android.hardware.camera2.params.ColorSpaceTransform;
import android.media.Image;
import android.os.Build;
import android.os.SystemClock;
import android.util.Rational;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.List;

/**
 * Writes a RAW burst (docs/RAW.md): raw_&lt;run&gt;_&lt;i&gt;.dng per frame, and for n ≥ 2 rawmerge_&lt;run&gt;.dng, the exact
 * mean of the frames scaled by 16 (levels scaled with it). Each DNG carries the app's image metadata as JSON in
 * ImageDescription. The report gets per-frame timing and settings, requested against actual.
 */
final class RawSaver {
    static final int MERGE_SHIFT = 4;

    private RawSaver() {
    }

    /** DNG metadata of a frame: {nums (HSP_DNG_NUMS), black-level source}. */
    static Object[] dngNums(CameraCharacteristics cc, CaptureResult r, int scale) {
        double[] n = new double[71];
        Integer cfa = cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT);
        n[0] = cfa == null || cfa > 3 ? 0 : cfa;
        Integer white = cc.get(CameraCharacteristics.SENSOR_INFO_WHITE_LEVEL);
        n[1] = (white == null ? 1023 : white) * (double) scale;
        String blackSource = "none";
        float[] dyn = null;
        if (Build.VERSION.SDK_INT >= 28) dyn = r.get(CaptureResult.SENSOR_DYNAMIC_BLACK_LEVEL);
        BlackLevelPattern bp = cc.get(CameraCharacteristics.SENSOR_BLACK_LEVEL_PATTERN);
        for (int i = 0; i < 4; i++) {  // row-major over the 2 x 2 tile; getOffsetForIndex takes (column, row)
            double b = 0;
            if (dyn != null && dyn.length == 4) {
                b = dyn[i];
                blackSource = "dynamic";
            } else if (bp != null) {
                b = bp.getOffsetForIndex(i % 2, i / 2);
                blackSource = "static";
            }
            n[2 + i] = b * scale;
        }
        Rational[] neutral = r.get(CaptureResult.SENSOR_NEUTRAL_COLOR_POINT);
        for (int i = 0; i < 3; i++) n[6 + i] = neutral != null && neutral.length == 3 ? neutral[i].doubleValue() : 1.0;
        matrix(n, 9, cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM1), true);
        matrix(n, 18, cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM2), true);
        ColorSpaceTransform fm1 = cc.get(CameraCharacteristics.SENSOR_FORWARD_MATRIX1);
        ColorSpaceTransform fm2 = cc.get(CameraCharacteristics.SENSOR_FORWARD_MATRIX2);
        matrix(n, 27, fm1, false);
        matrix(n, 36, fm2, false);
        matrix(n, 45, cc.get(CameraCharacteristics.SENSOR_CALIBRATION_TRANSFORM1), true);
        matrix(n, 54, cc.get(CameraCharacteristics.SENSOR_CALIBRATION_TRANSFORM2), true);
        Integer il1 = cc.get(CameraCharacteristics.SENSOR_REFERENCE_ILLUMINANT1);
        Byte il2 = cc.get(CameraCharacteristics.SENSOR_REFERENCE_ILLUMINANT2);
        n[63] = il1 == null ? 21 : il1;
        n[64] = il2 == null || cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM2) == null ? 0 : il2;
        n[65] = fm1 != null ? 1 : 0;
        Integer so = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
        n[66] = tiffOrientation(so == null ? 0 : so);
        Long e = r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Float ap = r.get(CaptureResult.LENS_APERTURE), fl = r.get(CaptureResult.LENS_FOCAL_LENGTH);
        Integer iso = r.get(CaptureResult.SENSOR_SENSITIVITY);
        n[67] = e == null ? 0 : e / 1e9;
        n[68] = ap == null ? 0 : ap;
        n[69] = fl == null ? 0 : fl;
        n[70] = iso == null ? 0 : iso;
        return new Object[]{n, blackSource};
    }

    private static void matrix(double[] n, int at, ColorSpaceTransform t, boolean identityIfMissing) {
        for (int i = 0; i < 9; i++) {
            double v = identityIfMissing && i % 4 == 0 ? 1 : 0;
            if (t != null) v = t.getElement(i % 3, i / 3).doubleValue();  // getElement(column, row)
            n[at + i] = v;
        }
    }

    /** TIFF Orientation that shows the sensor image upright in the device's natural orientation. */
    static int tiffOrientation(int sensorOrientation) {
        switch (((sensorOrientation % 360) + 360) % 360) {
            case 90:
                return 6;
            case 180:
                return 3;
            case 270:
                return 8;
            default:
                return 1;
        }
    }

    static byte[] strs(String description) {
        String make = Build.MANUFACTURER, model = Build.MODEL;
        String s = make + "\0" + model + "\0" + make + " " + model + "\0holoscope " + Report.BuildConfigShim.VERSION
                + "\0" + description + "\0";
        try {
            return s.getBytes("UTF-8");
        } catch (java.io.UnsupportedEncodingException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Writes the burst; the caller releases the frames afterwards. */
    static void save(CameraController cam, List<CameraController.RawFrame> frames, long shutterNs, File dir,
                     String runId, Report rep, GravityMeter gm, Calibration cal) throws IOException, JSONException {
        long t0 = SystemClock.elapsedRealtimeNanos();
        CameraCharacteristics cc = cam.characteristics();
        CameraController.RawFrame first = frames.get(0);
        int w = first.image.getWidth(), h = first.image.getHeight();
        double[] g = gm == null ? null : gm.mean(PhotoSaver.GRAVITY_WINDOW_NS);
        CameraController.Photo ref = new CameraController.Photo();
        ref.width = w;
        ref.height = h;
        ref.result = first.result;
        Plane pl = PhotoSaver.plane(cam, ref, g, cal);
        double[] um = pl.umPerPx(pl.cx, pl.cy);
        JSONArray jf = new JSONArray();
        ByteBuffer[] bufs = new ByteBuffer[frames.size()];
        int[] strides = new int[frames.size()];
        String blackSource = "none";
        long prevTs = 0;
        for (int i = 0; i < frames.size(); i++) {
            CameraController.RawFrame f = frames.get(i);
            Image.Plane p = f.image.getPlanes()[0];
            bufs[i] = p.getBuffer();
            strides[i] = p.getRowStride();
            Object[] dn = dngNums(cc, f.result, 1);
            blackSource = (String) dn[1];
            Long ts = f.result.get(CaptureResult.SENSOR_TIMESTAMP);
            Long e = f.result.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Long fd = f.result.get(CaptureResult.SENSOR_FRAME_DURATION);
            Integer iso = f.result.get(CaptureResult.SENSOR_SENSITIVITY);
            Float foc = f.result.get(CaptureResult.LENS_FOCUS_DISTANCE);
            double[] n = (double[]) dn[0];
            JSONObject meta = meta(cam, runId, w, h, pl, um, g).put("frame", i).put("t_sensor_ns", ts)
                    .put("black_level_source", blackSource);
            String name = String.format(java.util.Locale.US, "raw_%s_%02d.dng", runId, i);
            long tw = SystemClock.elapsedRealtimeNanos();
            int rc = Native.writeDng(new File(dir, name).getPath(), bufs[i], w, h, strides[i], n,
                    strs(meta.toString()));
            if (rc != 0) throw new IOException("dng write failed " + rc);
            long tsv = ts == null ? 0 : ts;
            jf.put(new JSONObject().put("file", name).put("t_sensor_ns", tsv)
                    .put("interval_ms", i == 0 || ts == null ? JSONObject.NULL : (tsv - prevTs) / 1e6)
                    .put("exposure_ns", e).put("exposure_ns_requested", f.requestedExposureNs)
                    .put("frame_duration_ns", fd).put("frame_duration_ns_requested", f.requestedFrameDurationNs)
                    .put("iso", iso).put("iso_requested", f.requestedIso)
                    .put("focus_d", foc == null ? JSONObject.NULL : (double) foc)
                    .put("focus_d_requested", (double) f.requestedFocusD)
                    .put("black_level", new JSONArray().put(n[2]).put(n[3]).put(n[4]).put(n[5]))
                    .put("as_shot_neutral", new JSONArray().put(n[6]).put(n[7]).put(n[8]))
                    .put("sensor_after_shutter_ms", ts == null ? JSONObject.NULL : (tsv - shutterNs) / 1e6)
                    .put("image_after_shutter_ms", (f.imageArrivalNs - shutterNs) / 1e6)
                    .put("result_after_shutter_ms", (f.resultArrivalNs - shutterNs) / 1e6)
                    .put("row_stride", strides[i]).put("write_ms", (SystemClock.elapsedRealtimeNanos() - tw) / 1e6));
            rep.file("dng_" + i, name);
            prevTs = tsv;
        }
        rep.put("frames", jf);
        rep.put("image", meta(cam, runId, w, h, pl, um, g));
        double[] n0 = (double[]) dngNums(cc, first.result, 1)[0];
        rep.put("raw", new JSONObject().put("width", w).put("height", h)
                .put("cfa", cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT))
                .put("white_level", cc.get(CameraCharacteristics.SENSOR_INFO_WHITE_LEVEL))
                .put("black_level_source", blackSource).put("orientation", tiffOrientation(cam.sensorOrientation()))
                .put("min_frame_duration_ns", cam.rawMinFrameDurationNs())
                .put("stall_duration_ns", cam.rawStallDurationNs())
                .put("timestamp_source", cc.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE))
                .put("pipeline_max_depth", cc.get(CameraCharacteristics.REQUEST_PIPELINE_MAX_DEPTH))
                .put("post_delay_ms", cam.rawPostDelayMs).put("set_repeating_ms", cam.rawSetRepeatingMs)
                .put("camera_thread", cameraThread(cam))
                .put("warmup_frames", cam.rawWarmupFrames)
                .put("warmup_first", cam.rawWarmupFirst == null ? JSONObject.NULL : cam.rawWarmupFirst)
                .put("warmup_last", cam.rawWarmupLast == null ? JSONObject.NULL : cam.rawWarmupLast).put("restarts", cam.rawRestarts)
                .put("buffers_prepared", cam.rawPrepared)
                .put("prepare_ms", Double.isNaN(cam.rawPrepareMs) ? JSONObject.NULL : cam.rawPrepareMs)
                .put("color_matrix1", slice(n0, 9)).put("color_matrix2", slice(n0, 18))
                .put("forward_matrix1", slice(n0, 27)).put("forward_matrix2", slice(n0, 36))
                .put("illuminant1", (int) n0[63]).put("illuminant2", (int) n0[64]).put("has_forward", n0[65] != 0));
        if (frames.size() >= 2) {
            long tm = SystemClock.elapsedRealtimeNanos();
            ByteBuffer out = ByteBuffer.allocateDirect(w * h * 2).order(ByteOrder.LITTLE_ENDIAN);
            int rc = Native.rawMerge(bufs, strides, w, h, MERGE_SHIFT, out);
            if (rc != 0) throw new IOException("merge failed " + rc);
            rep.timing("merge_ms", (SystemClock.elapsedRealtimeNanos() - tm) / 1e6);
            Object[] dn = dngNums(cc, first.result, 1 << MERGE_SHIFT);
            JSONObject meta = meta(cam, runId, w, h, pl, um, g).put("merged_frames", frames.size())
                    .put("merge_shift", MERGE_SHIFT).put("black_level_source", dn[1]);
            String name = "rawmerge_" + runId + ".dng";
            rc = Native.writeDng(new File(dir, name).getPath(), out, w, h, w * 2, (double[]) dn[0],
                    strs(meta.toString()));
            if (rc != 0) throw new IOException("merged dng write failed " + rc);
            rep.file("merged", name);
        }
        rep.timing("save_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        rep.timing("shutter_to_saved_ms", (SystemClock.elapsedRealtimeNanos() - shutterNs) / 1e6);
    }

    private static JSONObject cameraThread(CameraController cam) throws JSONException {
        JSONObject j = new JSONObject();
        String[] k = {"raw_image", "result", "analysis"};
        for (int i = 0; i < 3; i++)
            j.put(k[i], new JSONObject().put("count", cam.cbCount[i]).put("total_ms", cam.cbTotalNs[i] / 1e6)
                    .put("max_ms", cam.cbMaxNs[i] / 1e6));
        return j;
    }

    private static JSONArray slice(double[] n, int at) throws JSONException {
        JSONArray a = new JSONArray();
        for (int i = 0; i < 9; i++) a.put(n[at + i]);
        return a;
    }

    private static JSONObject meta(CameraController cam, String runId, int w, int h, Plane pl, double[] um, double[] g)
            throws JSONException {
        double umPerPx = Math.sqrt(um[0] * um[1]);
        return new JSONObject().put("schema", "holoscope.image/1").put("run_id", runId).put("camera", cam.cameraId())
                .put("width", w).put("height", h)
                .put("um_per_px", Double.isNaN(umPerPx) ? JSONObject.NULL : umPerPx)
                .put("um_per_px_x", Double.isNaN(um[0]) ? JSONObject.NULL : um[0])
                .put("um_per_px_y", Double.isNaN(um[1]) ? JSONObject.NULL : um[1])
                .put("scale_source", pl.source).put("scale_approximate", !"ruler_calibration".equals(pl.source))
                .put("tilt_deg", g == null ? JSONObject.NULL : pl.tiltDeg())
                .put("gravity", g == null ? JSONObject.NULL : new JSONObject()
                        .put("accel_device", new JSONArray().put(g[0]).put(g[1]).put(g[2]))
                        .put("std", new JSONArray().put(g[3]).put(g[4]).put(g[5])).put("samples", (int) g[6])
                        .put("window_ms", PhotoSaver.GRAVITY_WINDOW_NS / 1e6))
                .put("plane_model", pl.toJson()).put("model", Build.MODEL)
                .put("app_version", Report.BuildConfigShim.VERSION);
    }
}
