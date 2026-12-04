package io.github.foadsf.holoscope;

import android.util.Log;

import java.nio.ByteBuffer;

/** JNI entry points (android/app/src/main/cpp/jni_bridge.cpp); every call goes through the core's C ABI. */
final class Native {
    static final boolean LOADED;

    static {
        boolean ok;
        try {
            System.loadLibrary("holoscope_jni");
            ok = true;
        } catch (UnsatisfiedLinkError e) {
            Log.e("holoscope", "native library missing", e);
            ok = false;
        }
        LOADED = ok;
    }

    private Native() {
    }

    static native int abiVersion();

    static native void setThreads(int n);

    static native long captureOpen(String path, String library, String deviceJson, String sessionJson, long createNs,
                                   String runId);

    static native int captureWriteFrame(long h, String cameraId, byte[] header, byte[] pixels, long publishNs);

    static native int captureWriteSensor(long h, byte[] event, long publishNs);

    static native int captureClose(long h, String statsJson, long ns);

    static native int writePngNv21(String path, byte[] nv21, int w, int h, double pixelsPerMetre, String[] kv,
                                   int level);

    static native int pngCompressed();

    static native double focusScore(ByteBuffer y, int w, int h, int stride, int x0, int y0, int x1, int y1);

    static native double[] lumaStats(ByteBuffer y, int w, int h, int stride);

    static native boolean eglEnableTimestamps();

    static native long eglNextFrameId();

    static native long eglPresentTime(long frameId);

    static native int eglTimestampSupport();

    static native long[] eglFrameTimes(long frameId);

    static native String vkSelftest();

    /** Image points (x, y interleaved) to object-plane mm; params as hsp_plane_map (Plane.params). */
    static native double[] planeMap(double[] params, double[] xy);

    /** DNG of a RAW16 frame from a direct buffer; nums and strs as hsp_write_dng (RawSaver.dngNums). */
    static native int writeDng(String path, ByteBuffer raw, int w, int h, int rowStride, double[] nums, byte[] strs);

    /** Exact mean of RAW16 frames (direct buffers), scaled by 2^shift, into a direct buffer of w * h uint16. */
    static native int rawMerge(ByteBuffer[] frames, int[] strides, int w, int h, int shift, ByteBuffer out);

    /** Gravity direction in the camera frame from an accelerometer reading (device frame). */
    static native double[] cameraDown(int sensorOrientation, boolean back, double[] accel);
}
