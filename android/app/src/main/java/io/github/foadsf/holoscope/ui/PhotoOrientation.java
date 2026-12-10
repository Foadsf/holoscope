package io.github.foadsf.holoscope.ui;

import android.content.Context;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.media.ExifInterface;
import android.os.Build;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.zip.Inflater;

import io.github.foadsf.holoscope.MainActivity;

/**
 * Which way a saved photo must turn to read upright in the device's natural frame. Photos are stored as the sensor
 * delivers them; the camera that took one is named in its PNG metadata (iTXt "holoscope", key "camera"), and its
 * SENSOR_ORIENTATION gives the turn, the same one the live preview applies at the natural orientation.
 */
final class PhotoOrientation {
    private PhotoOrientation() {
    }

    /**
     * Clockwise degrees; the camera that took the photo, from its PNG metadata, else from its run report's
     * "camera.id", else (JPEGs) its EXIF orientation, else the first back camera in the controller's ranking. The
     * old fallback took the first back camera in platform list order, which on a multi-camera phone need not be the
     * one that took the photo (AN-4, the #180 pattern).
     */
    static int naturalTurn(Context c, File f) {
        String id = null;
        if (f.getName().endsWith(".png")) {
            try {
                String meta = pngText(f, "holoscope");
                if (meta != null) id = new JSONObject(meta).optString("camera", null);
            } catch (Exception ignored) {
                // unreadable metadata: fall back to the report / EXIF / ranking below
            }
        }
        if (id == null) id = cameraIdFromReport(f);
        if (id == null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            try {  // a JPEG the camera wrote carries its own orientation; ExifInterface needs API 24
                int exif = new ExifInterface(f.getPath()).getAttributeInt(ExifInterface.TAG_ORIENTATION,
                        ExifInterface.ORIENTATION_UNDEFINED);
                if (exif != ExifInterface.ORIENTATION_UNDEFINED) return exifTurn(exif);
            } catch (IOException ignored) {
                // unreadable EXIF: fall back to the ranking below
            }
        }
        try {
            CameraManager cm = (CameraManager) c.getSystemService(Context.CAMERA_SERVICE);
            if (cm == null) return 90;
            if (id == null) id = MainActivity.rankedFirstBackCamera(cm);
            if (id == null) return 90;
            CameraCharacteristics cc = cm.getCameraCharacteristics(id);
            Integer so = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
            Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
            return turnFor(so == null ? 90 : so, facing != null && facing == CameraCharacteristics.LENS_FACING_FRONT);
        } catch (CameraAccessException | IllegalArgumentException | SecurityException e) {
            return 90;
        }
    }

    /** Clockwise degrees from an EXIF orientation tag (1/3/6/8 -> 0/180/90/270); 0 for anything else. Pure. */
    static int exifTurn(int orientation) {
        switch (orientation) {
            case ExifInterface.ORIENTATION_ROTATE_90:
                return 90;
            case ExifInterface.ORIENTATION_ROTATE_180:
                return 180;
            case ExifInterface.ORIENTATION_ROTATE_270:
                return 270;
            default:
                return 0;
        }
    }

    /** The camera id in a run report's "camera" object ("id"), or null. Pure; unit-tested. */
    static String reportCameraId(String json) {
        try {
            JSONObject cam = new JSONObject(json).optJSONObject("camera");
            return cam == null ? null : cam.optString("id", null);
        } catch (JSONException e) {
            return null;
        }
    }

    /** The camera that took this capture, from its run report beside it (GalleryActivity.reportOf), or null. */
    static String cameraIdFromReport(File f) {
        File r = GalleryActivity.reportOf(f);
        if (r == null || r.length() > (1 << 20)) return null;
        try (InputStream in = new FileInputStream(r)) {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            for (int n; (n = in.read(buf)) > 0; ) b.write(buf, 0, n);
            return reportCameraId(new String(b.toByteArray(), StandardCharsets.UTF_8));
        } catch (IOException e) {
            return null;
        }
    }

    /** The preview's buffer turn at the natural orientation (MainActivity.bufferRotation with display 0). Pure. */
    static int turnFor(int sensorOrientation, boolean front) {
        return front ? (360 - sensorOrientation % 360) % 360 : ((sensorOrientation % 360) + 360) % 360;
    }

    /** The text of a tEXt or iTXt chunk with this keyword, or null; skips chunk data it does not need. */
    static String pngText(File f, String keyword) throws IOException {
        try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
            byte[] sig = new byte[8];
            r.readFully(sig);
            if ((sig[1] & 0xff) != 'P' || (sig[2] & 0xff) != 'N' || (sig[3] & 0xff) != 'G') return null;
            while (r.getFilePointer() + 8 <= r.length()) {
                long len = r.readInt() & 0xffffffffL;
                byte[] type = new byte[4];
                r.readFully(type);
                String t = new String(type, StandardCharsets.US_ASCII);
                if ((t.equals("iTXt") || t.equals("tEXt")) && len < (1 << 20)) {
                    byte[] d = new byte[(int) len];
                    r.readFully(d);
                    r.skipBytes(4);
                    String s = parseText(t, d, keyword);
                    if (s != null) return s;
                } else if (t.equals("IEND")) {
                    return null;
                } else {
                    r.seek(r.getFilePointer() + len + 4);
                }
            }
        }
        return null;
    }

    /** Pure; unit-tested. */
    static String parseText(String type, byte[] d, String keyword) {
        int z = indexOf(d, 0);
        if (z < 0 || !new String(d, 0, z, StandardCharsets.ISO_8859_1).equals(keyword)) return null;
        if (type.equals("tEXt")) return new String(d, z + 1, d.length - z - 1, StandardCharsets.ISO_8859_1);
        if (z + 2 >= d.length) return null;
        boolean compressed = d[z + 1] != 0;
        int lang = indexOf(d, z + 3);
        int trans = lang < 0 ? -1 : indexOf(d, lang + 1);
        if (trans < 0) return null;
        int start = trans + 1;
        if (!compressed) return new String(d, start, d.length - start, StandardCharsets.UTF_8);
        Inflater inf = new Inflater();
        inf.setInput(d, start, d.length - start);
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        try {
            while (!inf.finished()) {
                int n = inf.inflate(buf);
                if (n == 0 && (inf.needsInput() || inf.needsDictionary())) break;
                out.write(buf, 0, n);
            }
        } catch (java.util.zip.DataFormatException e) {
            return null;
        } finally {
            inf.end();
        }
        return new String(out.toByteArray(), StandardCharsets.UTF_8);
    }

    private static int indexOf(byte[] d, int from) {
        for (int i = from; i < d.length; i++) if (d[i] == 0) return i;
        return -1;
    }
}
