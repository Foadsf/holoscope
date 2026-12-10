package io.github.foadsf.holoscope;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Rect;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureResult;
import android.os.SystemClock;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;

/**
 * Writes a photo: capture_&lt;run&gt;.mcap (the frame in the capture format, with device.json and session.json),
 * photo_&lt;run&gt;.png (lossless, with the scale in pHYs and the metadata as an iTXt "holoscope" JSON) and fills
 * the report. JPEG-only devices keep photo_&lt;run&gt;.jpg and a PNG decoded from it.
 */
final class PhotoSaver {
    private PhotoSaver() {
    }

    /** Gravity averaged over this window before the shutter: long enough to average hand tremor, short enough to be now. */
    static final long GRAVITY_WINDOW_NS = 500_000_000L;

    /**
     * The object-plane model of a photo (docs/MEASURE.md): gravity from the accelerometer, focal length and plane
     * distance from the thin lens at the reported focus, replaced by the per-camera calibration where there is one.
     */
    static Plane plane(CameraController cam, CameraController.Photo p, double[] gravity, Calibration cal)
            throws JSONException {
        return planeFor(cam, p.result, p.width, p.height, gravity, cal);
    }

    /**
     * The object-plane model of any w x h stream of the open camera at this capture result (photo or preview): the
     * stream's field on the sensor through the zoom crop (Plane.streamField / forField), then as for a photo.
     */
    static Plane planeFor(CameraController cam, CaptureResult res, int w, int h, double[] gravity, Calibration cal)
            throws JSONException {
        CameraCharacteristics cc = cam.characteristics();
        Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        Float fl = res.get(CaptureResult.LENS_FOCAL_LENGTH);
        Rect crop = res.get(CaptureResult.SCALER_CROP_REGION);
        android.util.SizeF phys = cc.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        android.util.Size arr = cc.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        Rect active = cc.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R && crop != null && active != null) {
            // a crop reported with a zoom ratio is in the zoomed field's coordinates: back to the sensor (#113 part 2)
            Float zr = res.get(CaptureResult.CONTROL_ZOOM_RATIO);
            if (zr != null && zr != 1f) {
                int[] s = CameraController.sensorCrop(new int[]{crop.left, crop.top, crop.width(), crop.height()}, zr,
                        active.width(), active.height());
                crop = new Rect(s[0], s[1], s[0] + s[2], s[1] + s[3]);
            }
        }
        double focusD = fd == null ? 0 : fd;
        Plane pl;
        if (active != null && active.width() > 0 && active.height() > 0) {
            double fArr = Double.NaN;
            if (fl != null && phys != null && arr != null)
                fArr = Plane.thinLensFocalPx(fl, ScaleModel.pitchUm(phys.getWidth(), arr.getWidth(), arr.getWidth(), 0),
                        focusD);
            int[] c = crop == null ? null : new int[]{crop.left, crop.top, crop.width(), crop.height()};
            pl = Plane.forField(w, h, Plane.streamField(c, active.width(), active.height(), w, h), active.width(),
                    active.height(), fArr);
        } else {
            double fPx = Double.NaN;
            if (fl != null && phys != null && arr != null) {
                double pitch = ScaleModel.pitchUm(phys.getWidth(), arr.getWidth(), w, crop == null ? 0 : crop.width());
                fPx = Plane.thinLensFocalPx(fl, pitch, focusD);
            }
            pl = Plane.forImage(w, h, fPx);
        }
        Integer orient = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
        Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
        if (gravity != null && Native.LOADED) {
            double[] d = Native.cameraDown(orient == null ? 90 : orient,
                    facing == null || facing != CameraCharacteristics.LENS_FACING_FRONT, new double[]{gravity[0],
                            gravity[1], gravity[2]});
            if (d != null) pl.down = pl.gravityDown = d;
        }
        pl.focusD = fd == null ? Double.NaN : fd;
        if (cal != null) cal.apply(cam.cameraId(), pl, w, focusD);
        if ("focus_model".equals(pl.source)) pl.heightMm = focusD > 0 ? 1000.0 / focusD * pl.down[2] : Double.NaN;
        Integer afMode = res.get(CaptureResult.CONTROL_AF_MODE), afState = res.get(CaptureResult.CONTROL_AF_STATE);
        Integer fdCal = cc.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
        Float minFocus = cc.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        pl.scale = ScaleGate.decide(fd == null ? Double.NaN : fd,
                afMode != null && afMode == CaptureResult.CONTROL_AF_MODE_OFF, afState,
                cal == null ? new double[0] : cal.heightsD(cam.cameraId()), minFocus == null ? 0 : minFocus,
                fdCal != null && fdCal == CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_UNCALIBRATED,
                pl.demoteReason());
        return pl;
    }

    /** Writes the photo and its capture file; returns the plane model recorded in its metadata. */
    static Plane save(CameraController cam, CameraController.Photo p, File dir, String runId, JSONObject device,
                      JSONObject sessionParams, Report rep, GravityMeter gm, Calibration cal)
            throws IOException, JSONException {
        long t0 = SystemClock.elapsedRealtimeNanos();
        double[] g = gm == null ? null : gm.mean(GRAVITY_WINDOW_NS);
        Plane pl = plane(cam, p, g, cal);
        boolean known = pl.calibratedScale();  // G-SCALE-0: a photo records only a measured (calibrated) scale
        double[] um = known ? pl.umPerPx((p.width - 1) / 2.0, (p.height - 1) / 2.0)  // the photo's centre
                : new double[]{Double.NaN, Double.NaN};
        String source = known ? pl.source : pl.scale.tier == ScaleGate.Tier.APPROX ? "approx_thin_lens" : "none";
        double umPerPx = Math.sqrt(um[0] * um[1]);
        JSONObject meta = new JSONObject();
        meta.put("schema", "holoscope.image/1").put("run_id", runId).put("source", rep.source()).put("camera", cam.cameraId())
                .put("width", p.width).put("height", p.height)
                .put("um_per_px", Double.isNaN(umPerPx) ? JSONObject.NULL : umPerPx)
                .put("um_per_px_x", Double.isNaN(um[0]) ? JSONObject.NULL : um[0])
                .put("um_per_px_y", Double.isNaN(um[1]) ? JSONObject.NULL : um[1])
                .put("scale_source", source)
                .put("scale_approximate", pl.scale.tier == ScaleGate.Tier.APPROX)
                .put("scale_unknown_reason", known ? JSONObject.NULL : pl.scale.reason)
                .put("tilt_deg", g == null ? JSONObject.NULL : pl.tiltDeg())
                .put("plane_from", pl.fromImage ? "image" : "gravity")
                .put("pose_moved_deg", Plane.json(pl.poseMovedDeg))
                .put("pose_stale_reason", pl.poseStale == null ? JSONObject.NULL : pl.poseStale)
                .put("calibration_height", pl.heightUsed == null ? JSONObject.NULL : pl.heightUsed)
                .put("gravity_down", pl.gravityDown == null ? JSONObject.NULL : new org.json.JSONArray()
                        .put(pl.gravityDown[0]).put(pl.gravityDown[1]).put(pl.gravityDown[2]))
                .put("gravity", g == null ? JSONObject.NULL : new JSONObject()
                        .put("accel_device", new org.json.JSONArray().put(g[0]).put(g[1]).put(g[2]))
                        .put("std", new org.json.JSONArray().put(g[3]).put(g[4]).put(g[5])).put("samples", (int) g[6])
                        .put("window_ms", GRAVITY_WINDOW_NS / 1e6))
                .put("plane_model", pl.toJson())
                .put("focus_diopters", p.header.focusDiopters).put("exposure_ns", p.header.exposureNs)
                .put("iso", p.header.iso).put("focal_length_mm", p.header.focalMm).put("aperture", p.header.aperture)
                .put("flags", p.header.flags).put("t_sensor_ns", p.header.tSensorNs)
                .put("model", android.os.Build.MODEL).put("app_version", Report.BuildConfigShim.VERSION);
        JSONObject session = new JSONObject().put("schema", "holoscope.session/1").put("mode", "photo")
                .put("run_id", runId).put("params", sessionParams).put("image", meta);
        String capName = "capture_" + runId + ".mcap", pngName = "photo_" + runId + ".png";
        File cap = new File(dir, capName);
        if (p.nv21 != null) {
            long h = Native.captureOpen(cap.getPath(), "holoscope " + Report.BuildConfigShim.VERSION,
                    device.toString(), session.toString(), p.shutterNs, runId);
            if (h == 0) throw new IOException("capture open failed");
            int rc = -1, rc2;
            try {
                rc = Native.captureWriteFrame(h, cam.cameraId(), p.header.encode(), p.nv21, p.imageNs);
                if (gm != null)  // the accelerometer samples the gravity came from, for the host to recompute it
                    for (double[] s : gm.between(p.header.tSensorNs - GRAVITY_WINDOW_NS - 200_000_000L,
                            p.header.tSensorNs + 200_000_000L))
                        if (rc == 0) rc = Native.captureWriteSensor(h, sensorEvent((long) s[0], 1, s), p.imageNs);
            } finally {  // AN-11: a throw above used to leak the native writer and leave the .mcap unclosed
                rc2 = Native.captureClose(h, new JSONObject().put("frames", rc == 0 ? 1 : 0).toString(),
                        SystemClock.elapsedRealtimeNanos());
            }
            if (rc != 0 || rc2 != 0) throw new IOException("capture write failed " + rc + "/" + rc2);
            rep.file("capture", capName);
            long t1 = SystemClock.elapsedRealtimeNanos();
            double ppm = Double.isNaN(umPerPx) ? 0 : 1e6 / umPerPx;  // centre scale; plane_model in iTXt is exact
            int prc = Native.writePngNv21(new File(dir, pngName).getPath(), p.nv21, p.width, p.height, ppm,
                    new String[]{"holoscope", meta.toString(), "Software", "holoscope " + Report.BuildConfigShim.VERSION},
                    1);
            if (prc != 0) throw new IOException("png write failed " + prc);
            rep.file("png", pngName);
            rep.timing("png_ms", (SystemClock.elapsedRealtimeNanos() - t1) / 1e6);
        } else {
            String jpgName = "photo_" + runId + ".jpg";
            try (FileOutputStream o = new FileOutputStream(new File(dir, jpgName))) {
                o.write(p.jpeg);
            }
            rep.file("jpeg", jpgName);
            Bitmap bm = BitmapFactory.decodeByteArray(p.jpeg, 0, p.jpeg.length);
            if (bm != null) {
                try (FileOutputStream o = new FileOutputStream(new File(dir, pngName))) {
                    bm.compress(Bitmap.CompressFormat.PNG, 100, o);
                }
                bm.recycle();
                rep.file("png", pngName);  // AN-6: only when the PNG was actually written
            } else {
                rep.warn("jpeg undecodable: no png written for this photo");
            }
            rep.warn("jpeg_only_device: the photo is JPEG-compressed by the camera; scale metadata only in the report");
        }
        rep.put("image", meta);
        rep.timing("save_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        rep.timing("shutter_to_saved_ms", (SystemClock.elapsedRealtimeNanos() - p.shutterNs) / 1e6);
        return pl;
    }

    /** holoscope.SensorEventV1 (docs/FORMAT.md): t_ns, Android sensor type, accuracy, six float values. */
    static byte[] sensorEvent(long tNs, int type, double[] row) {
        java.nio.ByteBuffer b = java.nio.ByteBuffer.allocate(40).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        b.putLong(tNs).putInt(type).putInt(3);
        for (int i = 0; i < 6; i++) b.putFloat(i + 1 < row.length && i < 3 ? (float) row[i + 1] : 0f);
        return b.array();
    }
}
