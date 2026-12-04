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

    /** Scale of a frame from its capture result: {um_per_px, source}; NaN when the focus distance is unusable. */
    static Object[] scale(CameraCharacteristics cc, CaptureResult res, int frameW) {
        Integer cal = cc.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
        boolean calibrated = cal != null && cal != CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_UNCALIBRATED;
        Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        Float fl = res.get(CaptureResult.LENS_FOCAL_LENGTH);
        Rect crop = res.get(CaptureResult.SCALER_CROP_REGION);
        android.util.SizeF phys = cc.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        android.util.Size arr = cc.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        if (!calibrated || fd == null || fl == null || phys == null || arr == null)
            return new Object[]{Double.NaN, "unknown"};
        double pitch = ScaleModel.pitchUm(phys.getWidth(), arr.getWidth(), frameW, crop == null ? 0 : crop.width());
        return new Object[]{ScaleModel.objectPixelUm(fl, pitch, fd), "focus_model"};
    }

    static void save(CameraController cam, CameraController.Photo p, File dir, String runId, JSONObject device,
                     JSONObject sessionParams, Report rep) throws IOException, JSONException {
        long t0 = SystemClock.elapsedRealtimeNanos();
        Object[] sc = scale(cam.characteristics(), p.result, p.width);
        double umPerPx = (Double) sc[0];
        JSONObject meta = new JSONObject();
        meta.put("schema", "holoscope.image/1").put("run_id", runId).put("camera", cam.cameraId())
                .put("width", p.width).put("height", p.height)
                .put("um_per_px", Double.isNaN(umPerPx) ? JSONObject.NULL : umPerPx)
                .put("scale_source", sc[1]).put("scale_approximate", true)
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
            int rc = Native.captureWriteFrame(h, cam.cameraId(), p.header.encode(), p.nv21, p.imageNs);
            int rc2 = Native.captureClose(h, new JSONObject().put("frames", rc == 0 ? 1 : 0).toString(),
                    SystemClock.elapsedRealtimeNanos());
            if (rc != 0 || rc2 != 0) throw new IOException("capture write failed " + rc + "/" + rc2);
            rep.file("capture", capName);
            long t1 = SystemClock.elapsedRealtimeNanos();
            double ppm = Double.isNaN(umPerPx) ? 0 : 1e6 / umPerPx;
            int prc = Native.writePngNv21(new File(dir, pngName).getPath(), p.nv21, p.width, p.height, ppm,
                    new String[]{"holoscope", meta.toString(), "Software", "holoscope " + Report.BuildConfigShim.VERSION},
                    1);
            if (prc != 0) throw new IOException("png write failed " + prc);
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
            }
            rep.warn("jpeg_only_device: the photo is JPEG-compressed by the camera; scale metadata only in the report");
        }
        rep.file("png", pngName);
        rep.put("image", meta);
        rep.timing("save_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        rep.timing("shutter_to_saved_ms", (SystemClock.elapsedRealtimeNanos() - p.shutterNs) / 1e6);
    }
}
