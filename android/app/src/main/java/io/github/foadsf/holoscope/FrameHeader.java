package io.github.foadsf.holoscope;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** holoscope.FrameV1 header (docs/FORMAT.md): the Java side fills it, the core writes it. Pure, unit-tested. */
final class FrameHeader {
    static final int BYTES = 128;
    static final int MAGIC = 0x46505348;
    static final int PIX_Y8 = 1, PIX_RAW16 = 2, PIX_NV21 = 3, PIX_RGB8 = 4;
    static final int CFA_NONE = 255;
    static final int LENS_STATIONARY = 0, LENS_MOVING = 1, LENS_UNKNOWN = 255;
    static final int FLAG_TORCH = 1, FLAG_AE_LOCKED = 2, FLAG_FOCUS_HELD = 4, FLAG_OIS_ON = 8, FLAG_FLASH_FIRED = 16,
            FLAG_LIT_REQUESTED = 32, FLAG_MANUAL_EXPOSURE = 64;

    long tSensorNs, exposureNs, frameDurationNs, skewNs, frameNumber;
    int iso;
    float focusDiopters, focalMm, aperture;
    int width, height, rowStride, pixelFormat = PIX_NV21;
    int cfa = CFA_NONE, lensState = LENS_UNKNOWN, whiteLevel;
    final float[] blackLevel = new float[4];
    final float[] wbGains = new float[4];
    int flags, payloadBytes;
    float gyroNorm = Float.NaN;
    int timestampSource;

    byte[] encode() {
        ByteBuffer b = ByteBuffer.allocate(BYTES).order(ByteOrder.LITTLE_ENDIAN);
        b.putInt(0, MAGIC).putShort(4, (short) 1).putShort(6, (short) BYTES);
        b.putLong(8, tSensorNs).putLong(16, exposureNs).putLong(24, frameDurationNs).putLong(32, skewNs)
                .putLong(40, frameNumber).putInt(48, iso).putFloat(52, focusDiopters).putFloat(56, focalMm)
                .putFloat(60, aperture).putShort(64, (short) width).putShort(66, (short) height).putInt(68, rowStride)
                .putInt(72, pixelFormat);
        b.put(76, (byte) cfa).put(77, (byte) lensState).putShort(78, (short) whiteLevel);
        for (int i = 0; i < 4; i++) b.putFloat(80 + 4 * i, blackLevel[i]);
        for (int i = 0; i < 4; i++) b.putFloat(96 + 4 * i, wbGains[i]);
        b.putInt(112, flags).putInt(116, payloadBytes).putFloat(120, gyroNorm).putInt(124, timestampSource);
        return b.array();
    }

    static int nv21Bytes(int w, int h) {
        return w * h + 2 * ((w + 1) / 2) * ((h + 1) / 2);
    }
}
