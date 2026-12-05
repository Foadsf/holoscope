package io.github.foadsf.holoscope;

/**
 * Tracks the view's position across live analysis frames by phase correlation of consecutive frames (a centre
 * square in block means), pure logic. The view moves opposite to the content: content shifting right means the view
 * moved left. A frame without a match (peak below MIN_PEAK: blur, too little texture, or a jump beyond the patch) is
 * skipped and counted as lost; the next one correlates with the last good frame.
 */
final class StitchTracker {
    /** Patch size and block size: a 128 × 128 patch of 3 × 3 means, the centre 384 × 384 of the frame. */
    static final int N = 128, F = 3;
    static final double MIN_PEAK = 0.06;

    /** A new key frame is taken once the view is this far from the current one, analysis pixels. */
    static final double REKEY_PX = N * F / 4.0;

    /** After this many lost frames in a row the current frame becomes the key, the position held where it was. */
    static final int REKEY_AFTER_LOST = 8;

    private double[] key;
    private double keyX, keyY;
    private int lostRun;
    double x, y;
    int steady, lost, frames;
    double lastPeak = Double.NaN;

    /**
     * Takes one frame's luma; returns whether it matched the key frame (or is the first). Positions are measured from
     * the key frame, so a still view does not drift; the key moves on once the view has moved REKEY_PX.
     */
    boolean update(byte[] luma, int w, int h, int stride) {
        int side = N * F;
        double x0 = (w - side) / 2.0, y0 = (h - side) / 2.0;
        double[] p = StitchMath.patch(luma, w, h, stride, x0, y0, F, N, null);
        frames++;
        if (key == null) {
            key = p;
            return true;
        }
        double[] r = StitchMath.phaseCorrelate(key, p, N);
        lastPeak = r[2];
        if (!(r[2] >= MIN_PEAK)) {
            lost++;
            steady = 0;
            if (++lostRun >= REKEY_AFTER_LOST) {
                key = p;
                keyX = x;
                keyY = y;
                lostRun = 0;
            }
            return false;
        }
        lostRun = 0;
        double nx = keyX - r[0] * F, ny = keyY - r[1] * F;
        if (Math.hypot(nx - x, ny - y) <= StitchPlan.STILL_PX) steady++;
        else steady = 0;
        x = nx;
        y = ny;
        if (Math.hypot(x - keyX, y - keyY) > REKEY_PX) {
            key = p;
            keyX = x;
            keyY = y;
        }
        return true;
    }
}
