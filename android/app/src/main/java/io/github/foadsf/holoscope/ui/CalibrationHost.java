package io.github.foadsf.holoscope.ui;

/**
 * What the Measure mode's calibration panel needs from the app (G-UX-18). Every decision about a calibration belongs
 * to the in-app calibration (G-SCALE-4); the panel only collects drags and lengths and shows the outcome as it is.
 * Points are normalised over the preview buffer, as {@link MeasureEngine} takes them. Called on the UI thread.
 */
public interface CalibrationHost {
    /** The segment's length in preview px on the latest frame; NaN when there is no frame. */
    double segmentPx(float x0, float y0, float x1, float y1);

    /** Whether a drag of this many preview px meets the calibration's size rule. A hint only: the check decides. */
    boolean longEnough(double px);

    /** The focus of the latest frame, in dioptres, the one a drag added now is measured at; NaN when none. */
    double focusD();

    /**
     * Evaluates the drags with their entered lengths, each at the focus it was added at (issue #127); stores the
     * calibration only when save is set and it passes.
     */
    Outcome calibrate(float[][] segments, double[] lengthsMm, double[] focusesD, boolean save);

    final class Outcome {
        public final boolean accepted;
        /** The line to show: the result, or the reason it was refused, in the calibration's own words. */
        public final String text;

        public Outcome(boolean accepted, String text) {
            this.accepted = accepted;
            this.text = text;
        }
    }
}
