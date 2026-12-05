package io.github.foadsf.holoscope;

/**
 * The exposure a RAW or HDR shot from the shutter can hold. A burst cannot apply a frame longer than its frame
 * duration (33.3 ms on the SM-N950F: an 80 ms request came back at 33.3 ms and the burst gave up). When the held auto
 * exposure's longest frame is over that cap, the shot trades exposure for ISO at equal EV (exposure x ISO held),
 * with ISO clamped to the sensor's range; whatever the clamp cuts off is EV lost, and is reported.
 */
final class BurstExposure {
    /** The frame duration the burst ran at on the SM-N950F when a longer frame was asked for. */
    static final long OBSERVED_CAP_NS = 33_333_333L;
    /** A frame up to 1 % over the cap is applied at the cap by anti-flicker rounding (CameraController.antiFlicker). */
    static final double SLACK = 1.01;

    final long exposureNs;
    final int iso;
    final boolean capped;
    /** EV lost to the ISO clamp (0 when the trade was exact). */
    final double evLost;

    private BurstExposure(long exposureNs, int iso, boolean capped, double evLost) {
        this.exposureNs = exposureNs;
        this.iso = iso;
        this.capped = capped;
        this.evLost = evLost;
    }

    /** The cap for a camera: its RAW stream's minimum frame duration, and never under the observed cap. */
    static long capNs(long rawMinFrameNs) {
        return Math.max(OBSERVED_CAP_NS, rawMinFrameNs);
    }

    /**
     * The cap as the burst will apply it under anti-flicker: a whole number of mains half-periods (30 ms at 50 Hz),
     * as CameraController.antiFlicker rounds a frame down. Without this, a capped 33.3 ms frame would be applied as
     * 30 ms and the trade would lose 0.15 EV.
     */
    static long capNs(long rawMinFrameNs, int mainsHz) {
        long cap = capNs(rawMinFrameNs);
        if (mainsHz <= 0) return cap;
        long period = 1_000_000_000L / (2L * mainsHz);
        return cap >= period ? (cap / period) * period : cap;
    }

    /**
     * @param exposureNs the held exposure (the bracket's 0 EV frame)
     * @param maxEv      the bracket's highest EV (0 for RAW, which has no bracket)
     */
    static BurstExposure fit(long exposureNs, int iso, double maxEv, long capNs, int isoMin, int isoMax) {
        double longest = exposureNs * Math.pow(2, maxEv);
        // within 1 % of the cap is not over it: anti-flicker rounds such a frame to the cap (a 30.006 ms auto
        // exposure is applied as 30 ms), so there is nothing to trade and no ISO to raise
        if (longest <= capNs * SLACK) return new BurstExposure(exposureNs, iso, false, 0);
        double k = capNs / longest;  // < 1
        long e = (long) Math.floor(exposureNs * k);
        double wantIso = iso / k;
        int i = (int) Math.max(isoMin, Math.min(isoMax, Math.round(wantIso)));
        double lost = Math.log((exposureNs * (double) iso) / (e * (double) i)) / Math.log(2);
        return new BurstExposure(e, i, true, Math.max(0, lost));
    }
}
