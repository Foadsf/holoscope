package io.github.foadsf.holoscope;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/**
 * Which camera to use as the microscope. Pure logic, unit-tested.
 *
 * <p>Rank back cameras by the object pixel they reach at their closest focus (smaller is better), but only trust that
 * number when the focus distance is calibrated (APPROXIMATE or CALIBRATED) and the camera offers manual sensor control;
 * the rest follow. Characteristics can lie (a bridged camera on the test phone reports a sensor it does not have), so
 * the controller also verifies each camera live and falls back to the next one in this order when a camera cannot
 * stream or does not report its exposure (see CameraController).
 */
final class CameraChooser {
    static final class Lens {
        final String id;
        final boolean back;
        final boolean manualSensor;
        final boolean focusCalibrated;
        final boolean hasRaw;
        final double minFocusDiopters;
        final double focalMm;
        final double pitchUm;
        final int hwLevelRank;  // LEGACY 0, EXTERNAL 0, LIMITED 1, FULL 2, LEVEL_3 3

        Lens(String id, boolean back, boolean manualSensor, boolean focusCalibrated, boolean hasRaw,
             double minFocusDiopters, double focalMm, double pitchUm, int hwLevelRank) {
            this.id = id;
            this.back = back;
            this.manualSensor = manualSensor;
            this.focusCalibrated = focusCalibrated;
            this.hasRaw = hasRaw;
            this.minFocusDiopters = minFocusDiopters;
            this.focalMm = focalMm;
            this.pitchUm = pitchUm;
            this.hwLevelRank = hwLevelRank;
        }

        /** Object pixel at the closest focus, or +inf when it cannot be trusted or computed. */
        double closestObjectPixelUm() {
            if (!focusCalibrated || !(minFocusDiopters > 0)) return Double.POSITIVE_INFINITY;
            double v = ScaleModel.objectPixelUm(focalMm, pitchUm, minFocusDiopters);
            return Double.isNaN(v) ? Double.POSITIVE_INFINITY : v;
        }

        int tier() {
            if (back && manualSensor && focusCalibrated) return 0;
            if (back && minFocusDiopters > 0) return 1;
            if (back) return 2;
            return 3;
        }
    }

    private CameraChooser() {
    }

    /** All lenses, best first. Ties keep the platform's order (camera ids as listed). */
    static List<Lens> rank(List<Lens> lenses) {
        List<Lens> out = new ArrayList<>(lenses);
        Collections.sort(out, new Comparator<Lens>() {
            @Override
            public int compare(Lens a, Lens b) {
                if (a.tier() != b.tier()) return Integer.compare(a.tier(), b.tier());
                int c = Double.compare(a.closestObjectPixelUm(), b.closestObjectPixelUm());
                if (c != 0) return c;
                if (a.hwLevelRank != b.hwLevelRank) return Integer.compare(b.hwLevelRank, a.hwLevelRank);
                return 0;
            }
        });
        return out;
    }
}
