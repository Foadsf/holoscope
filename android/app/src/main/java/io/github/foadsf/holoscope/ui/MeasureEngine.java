package io.github.foadsf.holoscope.ui;

/**
 * What the Measure mode's UI shell needs from the measurement logic (owned by the scale/measurement work, G-SCALE /
 * G-MEAS). The UI never computes a length itself: until an engine is set the mode says it is not available.
 * Points are in the full preview BUFFER (sensor orientation, as the camera delivers it, before the display turns it
 * upright), normalised to [0, 1] with x along the buffer width and y down its height; they do not depend on the
 * display rotation. Units are µm. The engine maps them through the zoom crop to sensor or photo pixels. Called on the UI thread at up to
 * 10 Hz while a handle moves, so it must not block.
 */
public interface MeasureEngine {
    /** Null when a measurement can run now, else a short reason for the user ("scale not calibrated"). */
    String unavailableReason();

    /**
     * Length of the segment from (x0, y0) to (x1, y1). NaN with a note when there is no single length, for example
     * when the end points lie on different modelled surfaces; the UI then shows the note instead of a number.
     */
    Result measureSegment(float x0, float y0, float x1, float y1);

    final class Result {
        public double lengthUm = Double.NaN;
        /** Expanded (k = 2) uncertainty of the length from the calibration, never below the card truth; NaN when unknown. */
        public double uncertaintyUm = Double.NaN;
        /** False shows the value as approximate ("≈"). */
        public boolean calibrated;
        /** Optional one-line note shown under the value ("within card truth"), or instead of it when lengthUm is NaN. */
        public String note;
    }
}
