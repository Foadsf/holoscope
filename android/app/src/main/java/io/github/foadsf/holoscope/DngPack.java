package io.github.foadsf.holoscope;

import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.params.ColorSpaceTransform;
import android.os.Build;
import android.util.Pair;
import android.util.Rational;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * DNG metadata of one RAW frame from the camera's characteristics and the frame's capture result, packed for
 * NativeRaw (the layout jni_raw.cpp unpacks). Black level: the result's SENSOR_DYNAMIC_BLACK_LEVEL where reported,
 * else the static pattern. Noise profile: the calibrated model where one exists, else the result's
 * SENSOR_NOISE_PROFILE.
 */
final class DngPack {
    static final int NUM = 82, STR = 6;
    final double[] num = new double[NUM];
    final String[] str = new String[STR];

    /** TIFF orientation for a sensor mounted at `sensorOrientation` degrees, device in its natural orientation. */
    static int orientation(int sensorOrientation) {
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

    /** CFA colour (0 R, 1 G, 2 B) at 2x2 position k (row-major) of Camera2 layout cfa; -1 if unknown. */
    static int cfaColor(int cfa, int k) {
        int[][] pat = {{0, 1, 1, 2}, {1, 0, 2, 1}, {1, 2, 0, 1}, {2, 1, 1, 0}};
        return cfa >= 0 && cfa < 4 && k >= 0 && k < 4 ? pat[cfa][k] : -1;
    }

    /**
     * DNG NoiseProfile (S, O per colour plane R, G, B; variance of a sample normalised to [0, 1] above black) from the
     * calibrated model at this ISO: var_DN = shot * x_DN + read, range = white - black.
     */
    static double[] noiseProfile(double shot, double read, double range) {
        double s = shot / range, o = read / (range * range);
        return new double[]{s, o, s, o, s, o};
    }

    static float[] blackLevel(CameraCharacteristics cc, CaptureResult r) {
        float[] out = new float[4];
        float[] dyn = Build.VERSION.SDK_INT >= 28 ? r.get(CaptureResult.SENSOR_DYNAMIC_BLACK_LEVEL) : null;
        android.hardware.camera2.params.BlackLevelPattern bl = cc.get(CameraCharacteristics.SENSOR_BLACK_LEVEL_PATTERN);
        for (int i = 0; i < 4; i++)
            out[i] = dyn != null && dyn.length == 4 ? dyn[i] : bl != null ? bl.getOffsetForIndex(i % 2, i / 2) : 0;
        return out;
    }

    static String blackSource(CaptureResult r) {
        float[] dyn = Build.VERSION.SDK_INT >= 28 ? r.get(CaptureResult.SENSOR_DYNAMIC_BLACK_LEVEL) : null;
        return dyn != null && dyn.length == 4 ? "dynamic" : "static";
    }

    private static void matrix(ColorSpaceTransform t, double[] dst, int off, boolean identity) {
        for (int i = 0; i < 9; i++) {
            if (t == null) {
                dst[off + i] = identity && (i % 4 == 0) ? 1 : 0;
            } else {
                Rational q = t.getElement(i % 3, i / 3);
                dst[off + i] = q.doubleValue();
            }
        }
    }

    /**
     * noise: {shot, read} (DN^2 per DN, DN^2) at this frame's ISO from the calibrated model, or null to use the
     * result's SENSOR_NOISE_PROFILE.
     */
    static DngPack of(CameraCharacteristics cc, CaptureResult r, int w, int h, float[] black, double[] noise,
                      String description) {
        DngPack p = new DngPack();
        double[] n = p.num;
        n[0] = w;
        n[1] = h;
        Integer cfa = cc.get(CameraCharacteristics.SENSOR_INFO_COLOR_FILTER_ARRANGEMENT);
        n[2] = cfa == null ? 0 : cfa;
        for (int i = 0; i < 4; i++) n[3 + i] = black[i];
        Integer white = cc.get(CameraCharacteristics.SENSOR_INFO_WHITE_LEVEL);
        n[7] = white == null ? 1023 : white;
        ColorSpaceTransform cm2 = cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM2);
        ColorSpaceTransform fm1 = cc.get(CameraCharacteristics.SENSOR_FORWARD_MATRIX1);
        ColorSpaceTransform fm2 = cc.get(CameraCharacteristics.SENSOR_FORWARD_MATRIX2);
        matrix(cc.get(CameraCharacteristics.SENSOR_COLOR_TRANSFORM1), n, 8, true);
        matrix(cm2, n, 17, true);
        matrix(fm1, n, 26, false);
        matrix(fm2, n, 35, false);
        matrix(cc.get(CameraCharacteristics.SENSOR_CALIBRATION_TRANSFORM1), n, 44, true);
        matrix(cc.get(CameraCharacteristics.SENSOR_CALIBRATION_TRANSFORM2), n, 53, true);
        Integer il1 = cc.get(CameraCharacteristics.SENSOR_REFERENCE_ILLUMINANT1);
        Byte il2 = cc.get(CameraCharacteristics.SENSOR_REFERENCE_ILLUMINANT2);
        n[62] = il1 == null ? 21 : il1;
        n[63] = il2 == null ? 17 : il2;
        n[64] = cm2 != null && il2 != null ? 1 : 0;
        n[65] = fm1 != null && (fm2 != null || n[64] == 0) ? 1 : 0;
        Rational[] neutral = r.get(CaptureResult.SENSOR_NEUTRAL_COLOR_POINT);
        for (int i = 0; i < 3; i++) n[66 + i] = neutral != null && neutral.length == 3 ? neutral[i].doubleValue() : 1.0;
        Integer so = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
        n[69] = orientation(so == null ? 0 : so);
        Long exp = r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        n[70] = exp == null ? 0 : exp / 1e9;
        Float ap = r.get(CaptureResult.LENS_APERTURE);
        n[71] = ap == null ? 0 : ap;
        Float fl = r.get(CaptureResult.LENS_FOCAL_LENGTH);
        n[72] = fl == null ? 0 : fl;
        Integer iso = r.get(CaptureResult.SENSOR_SENSITIVITY);
        n[73] = iso == null ? 0 : iso;
        n[74] = 0;
        double range = n[7] - Math.min(Math.min(black[0], black[1]), Math.min(black[2], black[3]));
        double[] np = null;
        if (noise != null && range > 0) {
            np = noiseProfile(noise[0], noise[1], range);
        } else {
            Pair<Double, Double>[] hal = r.get(CaptureResult.SENSOR_NOISE_PROFILE);
            if (hal != null && hal.length >= 1 && cfa != null) {
                np = new double[6];
                int[] cnt = new int[3];
                for (int k = 0; k < 4 && k < hal.length; k++) {
                    int c = cfaColor(cfa, k);
                    if (c < 0) continue;
                    np[2 * c] += hal[k].first;
                    np[2 * c + 1] += hal[k].second;
                    cnt[c]++;
                }
                for (int c = 0; c < 3; c++)
                    if (cnt[c] > 0) {
                        np[2 * c] /= cnt[c];
                        np[2 * c + 1] /= cnt[c];
                    }
            }
        }
        n[75] = np == null ? 0 : 3;
        if (np != null) System.arraycopy(np, 0, n, 76, 6);
        p.str[0] = Build.MANUFACTURER;
        p.str[1] = Build.MODEL;
        p.str[2] = Build.MANUFACTURER + " " + Build.MODEL;
        p.str[3] = "holoscope " + Report.BuildConfigShim.VERSION;
        p.str[4] = new SimpleDateFormat("yyyy:MM:dd HH:mm:ss", Locale.US).format(new Date());
        p.str[5] = description == null ? "" : description;
        return p;
    }
}
