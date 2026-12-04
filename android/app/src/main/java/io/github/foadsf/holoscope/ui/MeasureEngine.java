package io.github.foadsf.holoscope.ui;

/**
 * What the Measure mode's UI shell needs from the measurement logic (owned by the scale/measurement work, G-SCALE /
 * G-MEAS). The UI never computes a length itself: until an engine is set the mode says it is not available.
 * Points are in the upright full preview image, normalised to [0, 1] (x right, y down), independent of the display
 * rotation; the engine maps them through the zoom crop to sensor or photo pixels. Called on the UI thread at up to
 * 10 Hz while a handle moves, so it must not block.
 */
public interface MeasureEngine {
    /** Null when a measurement can run now, else a short reason for the user ("scale not calibrated"). */
    String unavailableReason();

    /** Length of the segment from (x0, y0) to (x1, y1). */
    Result measureSegment(float x0, float y0, float x1, float y1);

    final class Result {
        public double lengthUm = Double.NaN;
        /** Standard uncertainty of the length, NaN when unknown. */
        public double uncertaintyUm = Double.NaN;
        /** False shows the value as approximate ("≈"). */
        public boolean calibrated;
        /** Optional one-line note shown under the value. */
        public String note;
    }
}
