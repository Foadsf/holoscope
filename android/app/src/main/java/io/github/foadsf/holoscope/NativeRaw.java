package io.github.foadsf.holoscope;

import java.nio.ByteBuffer;

/**
 * JNI entry points of the capture engine (android/app/src/main/cpp/jni_raw.cpp, core c_api_capture.h), in the same
 * library as {@link Native}. DNG metadata travels as {@link DngPack}'s number and string arrays.
 */
final class NativeRaw {
    static final boolean LOADED = Native.LOADED;  // loading Native loads the library

    private NativeRaw() {
    }

    static native long burstNew(int w, int h, int white);

    static native void burstFree(long b);

    /**
     * Copies the burst-sized window at (x0, y0) of a RAW16 plane (direct buffer, rows of rowStrideBytes) into the
     * burst; x0 and y0 even. Returns its index or &lt; 0.
     */
    static native int burstAdd(long b, ByteBuffer plane, int rowStrideBytes, int x0, int y0, float[] black4,
                               double exposureS, int iso);

    static native int burstDrop(long b, int i);

    /** out8: mean above black per CFA position (4), clipped fraction, mean, min, max. */
    static native int burstFrameStats(long b, int i, double[] out8);

    static native int burstFrameDng(long b, int i, String path, double[] num, String[] str);

    static native int burstPtc(long b, int i, int j, int tile, double[] mean, double[] var);

    static native int fitPtc(double[] mean, double[] var, int n, int bins, double[] out4);

    static native int fitNoise(double[] iso, double[] slope, double[] intercept, double[] out3);

    /** stats8: mean weight, rejected fraction, clipped samples, default noise, tiles x, tiles y, ms, 0. */
    static native int burstMerge(long b, int slot, int[] idx, int refPos, double[] noise3, boolean align,
                                 double[] stats8, int[] offsets);

    static native int burstMergedDng(long b, int slot, String path, double[] num, String[] str, double scale,
                                     double offset);

    /**
     * Merged slot as a half-resolution sRGB PNG (core raw_render): gains4 R, G even, G odd, B; ccm9 row-major camera
     * RGB to linear sRGB; white the reference's clip (DN above black); hdr compresses up to the merge's clip level.
     * kv: iTXt pairs. out4: compression used, render ms, PNG ms, 0.
     */
    static native int burstMergedPreview(long b, int slot, int cfa, double[] gains4, double[] ccm9, double white,
                                         boolean hdr, String path, String[] kv, double[] out4);
    /**
     * The merged slot as Photo's full-resolution photo (core sharpen.hpp): MHC demosaic and, if sigma &gt; 0, the
     * luminance sharpened against a Gaussian PSF of sigma px, then the colour matrix and sRGB, written as an 8-bit
     * PNG with kv as iTXt. info11: noise power, prior A, c, 4 separable weights, demosaic ms, sharpen ms, sRGB ms,
     * PNG ms.
     */
    static native int burstMergedPhoto(long b, int slot, int cfa, double[] gains4, double[] ccm9, double white,
                                       double sigma, String path, String[] kv, double[] info11);

    /** Readies the GPU merge for bursts of n frames of w x h: "ok: device" or "cpu: why". */
    static native String mergePrepare(int w, int h, int n);

    /** t8: backend (0 CPU, 1 Vulkan), grey, align, global, weights, merge, gpu, gpu io ms; returns why the CPU ran. */
    static native String burstMergeInfo(long b, int slot, double[] t8);

    /**
     * Classical multi-frame super-resolution onto a 2x grid (core raw_sr.hpp); the result stays in the burst. cfa:
     * Camera2 layout; noise3 nullable. stats16: verdict (1 gain, 0 no_gain), gain fraction, points, hole fraction,
     * output width, height, ms grey, register, weights, gather, total, kernel sigma green, red/blue, 0, 0, 0.
     * frames10: per frame A[6] (reference raw to frame raw), model (0 identity, 1 affine, 2 translation, 3 global),
     * tiles used, residual RMS (raw px), mean robustness weight.
     */
    static native int burstSr(long b, int[] idx, int refPos, int cfa, double[] noise3, double[] stats16,
                              double[] frames10);

    /** Progress of the running super-resolution, 0..100 (any thread). */
    static native int burstSrProgress(long b);

    /** Writes the result and the reference's own 2x upscale as sRGB PNGs (either path nullable), one gain for both. */
    static native int burstSrPng(long b, String srPath, String singlePath, double[] wb3, double[] ccm9, double ppm,
                                 String text, double[] gainOut);
}
