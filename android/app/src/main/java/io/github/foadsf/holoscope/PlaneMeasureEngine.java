package io.github.foadsf.holoscope;

import io.github.foadsf.holoscope.ui.MeasureEngine;

/**
 * G-MEAS lengths (docs/GATES.md, docs/MEASURE.md) on the live object-plane model. The Measure overlay's points, normalised
 * over the preview buffer, become preview pixels; the preview's plane model (PhotoSaver.planeFor: zoom crop, lens
 * calibration, gravity or the calibrated pose, plane distance) maps them to millimetres on the plane, through the same
 * core arithmetic as a photo's metadata. One plane for the whole field: on a curved specimen a long segment is only
 * as good as that model (docs/GATES.md, "The card is not flat").
 */
final class PlaneMeasureEngine implements MeasureEngine {
    /** One preview frame's model and size, swapped whole so a reader never mixes two frames. */
    private static final class Frame {
        final Plane plane;
        final int w, h;

        Frame(Plane plane, int w, int h) {
            this.plane = plane;
            this.w = w;
            this.h = h;
        }
    }

    private volatile Frame frame;

    /** The plane model of the latest preview frame (w x h px), or null when there is none. */
    void update(Plane p, int w, int h) {
        frame = p == null || w <= 0 || h <= 0 ? null : new Frame(p, w, h);
    }

    @Override
    public String unavailableReason() {
        return reason(frame);
    }

    private static String reason(Frame fr) {
        if (!Native.LOADED) return "measurement library not loaded";
        if (fr == null || Double.isNaN(fr.plane.f)) return "no scale yet: focus distance unknown";
        if (!fr.plane.calibratedScale()) return "no measurement: " + fr.plane.scale.reason;  // G-SCALE-0: CALIBRATED only
        if (!(fr.plane.heightMm > 0)) return "no scale yet: focus distance unknown";
        return null;
    }

    /**
     * G-SCALE-4: one drag of an in-app calibration on the latest frame, its ends normalised over the preview buffer
     * as for measureSegment; null when there is no frame. Its length at unit plane distance comes from the same plane
     * model, whatever the tier, since a calibration is what gives the tier.
     */
    InAppCalibration.Drag drag(float x0, float y0, float x1, float y1, double lengthMm) {
        Frame fr = frame;
        if (fr == null) return null;
        double ax = toPx(x0, fr.w), ay = toPx(y0, fr.h), bx = toPx(x1, fr.w), by = toPx(y1, fr.h);
        return new InAppCalibration.Drag(lengthMm, fr.plane.distanceAtHeight(1.0, ax, ay, bx, by),
                Math.hypot(bx - ax, by - ay), fr.plane.focusD);
    }

    /** The latest frame's plane model, or null (for the calibration's thin-lens check and gravity). */
    Plane latestPlane() {
        Frame fr = frame;
        return fr == null ? null : fr.plane;
    }

    /** Preview px (pixel centres at integers) of a point normalised over a w-px-long buffer axis. */
    static double toPx(float u, int w) {
        return u * (double) w - 0.5;
    }

    @Override
    public Result measureSegment(float x0, float y0, float x1, float y1) {
        Frame fr = frame;
        Result r = new Result();
        String why = reason(fr);
        if (why != null) {
            r.note = why;
            return r;
        }
        double mm = fr.plane.distance(toPx(x0, fr.w), toPx(y0, fr.h), toPx(x1, fr.w), toPx(y1, fr.h));
        if (!(mm >= 0)) {
            r.note = "an end point is off the object plane";
            return r;
        }
        r.lengthUm = 1000.0 * mm;
        r.calibrated = true;  // reason() admits only the CALIBRATED tier
        // The calibration does not store its own uncertainty yet, so none is claimed (NaN).
        return r;
    }
}
