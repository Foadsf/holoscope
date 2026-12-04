package io.github.foadsf.holoscope;

import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CameraMetadata;
import android.hardware.camera2.params.BlackLevelPattern;
import android.hardware.camera2.params.ColorSpaceTransform;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.os.Build;
import android.util.Size;
import android.util.SizeF;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * Camera capabilities as device.json (no serials or account data) and as CameraChooser lenses. Newer keys are read
 * behind SDK checks so minSdk 21 works.
 */
final class DeviceInfo {
    private DeviceInfo() {
    }

    static int hwRank(Integer level) {
        if (level == null) return 0;
        switch (level) {
            case CameraMetadata.INFO_SUPPORTED_HARDWARE_LEVEL_FULL: return 2;
            case 3: return 3;  // LEVEL_3 (API 24)
            case CameraMetadata.INFO_SUPPORTED_HARDWARE_LEVEL_LIMITED: return 1;
            default: return 0;  // LEGACY, EXTERNAL
        }
    }

    static boolean has(int[] caps, int c) {
        if (caps == null) return false;
        for (int v : caps) if (v == c) return true;
        return false;
    }

    static double pitchUm(CameraCharacteristics cc) {
        SizeF phys = cc.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        Size arr = cc.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        if (phys == null || arr == null || arr.getWidth() <= 0) return Double.NaN;
        return phys.getWidth() * 1000.0 / arr.getWidth();
    }

    static double focalMm(CameraCharacteristics cc) {
        float[] f = cc.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
        return f != null && f.length > 0 ? f[0] : Double.NaN;
    }

    static List<CameraChooser.Lens> lenses(CameraManager cm) throws CameraAccessException {
        List<CameraChooser.Lens> out = new ArrayList<>();
        for (String id : cm.getCameraIdList()) {
            CameraCharacteristics cc;
            try {
                cc = cm.getCameraCharacteristics(id);
            } catch (IllegalArgumentException e) {
                continue;  // listed but not openable (seen with bridged cameras)
            }
            Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
            int[] caps = cc.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);
            Integer cal = cc.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
            Float minF = cc.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
            boolean calibrated = cal != null
                    && cal != CameraMetadata.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_UNCALIBRATED;
            out.add(new CameraChooser.Lens(id, facing != null && facing == CameraMetadata.LENS_FACING_BACK,
                    has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR), calibrated,
                    has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_RAW), minF == null ? 0 : minF,
                    focalMm(cc), pitchUm(cc), hwRank(cc.get(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL))));
        }
        return out;
    }

    static JSONObject camera(String id, CameraCharacteristics cc) throws JSONException {
        JSONObject j = new JSONObject();
        j.put("id", id);
        Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
        j.put("facing", facing == null ? "unknown"
                : facing == CameraMetadata.LENS_FACING_BACK ? "back"
                : facing == CameraMetadata.LENS_FACING_FRONT ? "front" : "external");
        j.put("hardware_level", hwRank(cc.get(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL)));
        int[] caps = cc.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);
        JSONArray ca = new JSONArray();
        if (caps != null) for (int c : caps) ca.put(c);
        j.put("capabilities", ca);
        j.put("manual_sensor", has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR));
        j.put("raw", has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_RAW));
        Integer sync = cc.get(CameraCharacteristics.SYNC_MAX_LATENCY);
        j.put("per_frame_control", sync != null && sync == CameraMetadata.SYNC_MAX_LATENCY_PER_FRAME_CONTROL);
        float[] fl = cc.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
        if (fl != null && fl.length > 0) j.put("focal_length_mm", fl[0]);
        float[] ap = cc.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);
        if (ap != null && ap.length > 0) j.put("aperture", ap[0]);
        Float minF = cc.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        j.put("min_focus_diopters", minF == null ? 0 : minF);
        Float hyp = cc.get(CameraCharacteristics.LENS_INFO_HYPERFOCAL_DISTANCE);
        if (hyp != null) j.put("hyperfocal_diopters", hyp);
        Integer cal = cc.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION);
        j.put("focus_calibration", cal == null ? "unknown"
                : cal == CameraMetadata.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_CALIBRATED ? "calibrated"
                : cal == CameraMetadata.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_APPROXIMATE ? "approximate"
                : "uncalibrated");
        SizeF phys = cc.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        if (phys != null) j.put("sensor_mm", new JSONArray().put(phys.getWidth()).put(phys.getHeight()));
        Size arr = cc.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        if (arr != null) j.put("pixel_array", new JSONArray().put(arr.getWidth()).put(arr.getHeight()));
        Rect act = cc.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
        if (act != null) j.put("active_array", new JSONArray().put(act.left).put(act.top).put(act.right).put(act.bottom));
        double pitch = pitchUm(cc);
        if (!Double.isNaN(pitch)) j.put("pixel_pitch_um", pitch);
        Integer orient = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
        if (orient != null) j.put("sensor_orientation", orient);
        Integer ts = cc.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE);
        j.put("timestamp_source", ts != null && ts == CameraMetadata.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME
                ? "realtime" : "unknown");
        android.util.Range<Long> exp = cc.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);
        if (exp != null) j.put("exposure_ns", new JSONArray().put(exp.getLower()).put(exp.getUpper()));
        android.util.Range<Integer> iso = cc.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);
        if (iso != null) j.put("iso", new JSONArray().put(iso.getLower()).put(iso.getUpper()));
        Long maxDur = cc.get(CameraCharacteristics.SENSOR_INFO_MAX_FRAME_DURATION);
        if (maxDur != null) j.put("max_frame_duration_ns", maxDur);
        Integer cfa = cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT);
        if (cfa != null) j.put("cfa", cfa);
        Integer white = cc.get(CameraCharacteristics.SENSOR_INFO_WHITE_LEVEL);
        if (white != null) j.put("white_level", white);
        BlackLevelPattern bl = cc.get(CameraCharacteristics.SENSOR_BLACK_LEVEL_PATTERN);
        if (bl != null)
            j.put("black_level_pattern", new JSONArray().put(bl.getOffsetForIndex(0, 0)).put(bl.getOffsetForIndex(1, 0))
                    .put(bl.getOffsetForIndex(0, 1)).put(bl.getOffsetForIndex(1, 1)));
        putMatrix(j, "color_matrix1", cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM1));
        putMatrix(j, "color_matrix2", cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM2));
        putMatrix(j, "forward_matrix1", cc.get(CameraCharacteristics.SENSOR_FORWARD_MATRIX1));
        putMatrix(j, "forward_matrix2", cc.get(CameraCharacteristics.SENSOR_FORWARD_MATRIX2));
        putMatrix(j, "calibration_transform1", cc.get(CameraCharacteristics.SENSOR_CALIBRATION_TRANSFORM1));
        Integer ill1 = cc.get(CameraCharacteristics.SENSOR_REFERENCE_ILLUMINANT1);
        if (ill1 != null) j.put("reference_illuminant1", ill1);
        Object ill2 = cc.get(CameraCharacteristics.SENSOR_REFERENCE_ILLUMINANT2);
        if (ill2 != null) j.put("reference_illuminant2", ((Number) ill2).intValue());
        int[] ois = cc.get(CameraCharacteristics.LENS_INFO_AVAILABLE_OPTICAL_STABILIZATION);
        j.put("ois", ois != null && ois.length > 1);
        Boolean flash = cc.get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
        j.put("flash", flash != null && flash);
        if (Build.VERSION.SDK_INT >= 33) {
            Integer lv = cc.get(CameraCharacteristics.FLASH_INFO_STRENGTH_MAXIMUM_LEVEL);
            if (lv != null) j.put("torch_strength_levels", lv);
        }
        Float zoom = cc.get(CameraCharacteristics.SCALER_AVAILABLE_MAX_DIGITAL_ZOOM);
        if (zoom != null) j.put("max_digital_zoom", zoom);
        float[] fr = Build.VERSION.SDK_INT >= 23 ? cc.get(CameraCharacteristics.LENS_INTRINSIC_CALIBRATION) : null;
        j.put("intrinsics_published", fr != null);
        StreamConfigurationMap map = cc.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        if (map != null) {
            j.put("yuv_max", sizeJson(largest(map.getOutputSizes(ImageFormat.YUV_420_888))));
            j.put("raw_max", sizeJson(largest(map.getOutputSizes(ImageFormat.RAW_SENSOR))));
            j.put("jpeg_max", sizeJson(largest(map.getOutputSizes(ImageFormat.JPEG))));
        }
        return j;
    }

    static void putMatrix(JSONObject j, String k, ColorSpaceTransform m) throws JSONException {
        if (m == null) return;
        JSONArray a = new JSONArray();
        for (int r = 0; r < 3; r++)
            for (int c = 0; c < 3; c++) a.put(m.getElement(c, r).doubleValue());
        j.put(k, a);
    }

    static Size largest(Size[] s) {
        if (s == null || s.length == 0) return null;
        Size best = s[0];
        for (Size x : s) if ((long) x.getWidth() * x.getHeight() > (long) best.getWidth() * best.getHeight()) best = x;
        return best;
    }

    static Object sizeJson(Size s) throws JSONException {
        return s == null ? JSONObject.NULL : new JSONArray().put(s.getWidth()).put(s.getHeight());
    }

    static JSONObject device(CameraManager cm, String chosenId) throws JSONException {
        JSONObject j = new JSONObject();
        j.put("schema", "holoscope.device/1");
        j.put("manufacturer", Build.MANUFACTURER).put("model", Build.MODEL).put("device", Build.DEVICE)
                .put("sdk", Build.VERSION.SDK_INT).put("release", Build.VERSION.RELEASE)
                .put("abis", new JSONArray(java.util.Arrays.asList(abis())))
                .put("cores", Runtime.getRuntime().availableProcessors());
        JSONObject cams = new JSONObject();
        try {
            for (String id : cm.getCameraIdList()) {
                try {
                    cams.put(id, camera(id, cm.getCameraCharacteristics(id)));
                } catch (IllegalArgumentException | CameraAccessException e) {
                    cams.put(id, new JSONObject().put("error", String.valueOf(e.getMessage())));
                }
            }
        } catch (CameraAccessException e) {
            j.put("camera_error", String.valueOf(e.getMessage()));
        }
        j.put("cameras", cams);
        j.put("chosen_camera", chosenId == null ? JSONObject.NULL : chosenId);
        return j;
    }

    @SuppressWarnings("deprecation")
    static String[] abis() {
        return Build.VERSION.SDK_INT >= 21 ? Build.SUPPORTED_ABIS : new String[]{Build.CPU_ABI};
    }
}
