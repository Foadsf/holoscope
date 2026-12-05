package io.github.foadsf.holoscope;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Which camera to use as the microscope. Pure logic, unit-tested.
 *
 * <p>Rank back cameras by the object pixel they reach at their closest focus (smaller is better), but only trust that
 * number when the focus distance is calibrated (APPROXIMATE or CALIBRATED) and the camera offers manual sensor control;
 * the rest follow. Characteristics can lie (a bridged camera on the test phone reports a sensor it does not have), so
 * a camera with a measured object pixel (the probe's table, docs/gates/CAPTURE.md G-CAM-4) is placed by that instead,
 * and the controller also verifies each camera live and falls back to the next one in this order when a camera cannot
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

    /** A measured object pixel (µm on the card, docs/gates/CAPTURE.md G-CAM-4) and the evidence it comes from. */
    static final class Measured {
        final double objectPixelUm;
        final String evidence;

        Measured(double objectPixelUm, String evidence) {
            this.objectPixelUm = objectPixelUm;
            this.evidence = evidence;
        }
    }

    static final String MEASURED = "measured";
    static final String CHARACTERISTICS = "characteristics";

    private CameraChooser() {
    }

    /** All lenses, best first, from characteristics alone. Ties keep the platform's order (camera ids as listed). */
    static List<Lens> rank(List<Lens> lenses) {
        return rank(lenses, Collections.<String, Measured>emptyMap());
    }

    /**
     * All lenses, best first: tier, then the object pixel, measured where the table has the camera and from its
     * characteristics otherwise (a bridged camera's characteristics can claim a sensor it does not have).
     */
    static List<Lens> rank(List<Lens> lenses, final Map<String, Measured> measured) {
        List<Lens> out = new ArrayList<>(lenses);
        Collections.sort(out, new Comparator<Lens>() {
            @Override
            public int compare(Lens a, Lens b) {
                if (a.tier() != b.tier()) return Integer.compare(a.tier(), b.tier());
                int c = Double.compare(objectPixelUm(a, measured), objectPixelUm(b, measured));
                if (c != 0) return c;
                if (a.hwLevelRank != b.hwLevelRank) return Integer.compare(b.hwLevelRank, a.hwLevelRank);
                return 0;
            }
        });
        return out;
    }

    static Measured measuredFor(Lens l, Map<String, Measured> measured) {
        Measured m = measured == null ? null : measured.get(l.id);
        return m != null && m.objectPixelUm > 0 && !Double.isInfinite(m.objectPixelUm) ? m : null;
    }

    /** The object pixel the ranking uses for l: the measured one when there is one, else its characteristics'. */
    static double objectPixelUm(Lens l, Map<String, Measured> measured) {
        Measured m = measuredFor(l, measured);
        return m != null ? m.objectPixelUm : l.closestObjectPixelUm();
    }

    static String source(Lens l, Map<String, Measured> measured) {
        return measuredFor(l, measured) != null ? MEASURED : CHARACTERISTICS;
    }

    /** Identifies a camera's characteristics, so stored facts about it (a failure, a measurement) expire with them. */
    static String fingerprint(Lens l) {
        return String.format(Locale.US, "%.3f/%.4f/%.2f", l.focalMm, l.pitchUm, l.minFocusDiopters);
    }

    /** "ID=UM[,ID=UM]" (the probe's measured extra) to id -> µm; IllegalArgumentException on anything else. */
    static Map<String, Double> parseMeasured(String spec) {
        Map<String, Double> out = new LinkedHashMap<>();
        if (spec == null || spec.trim().isEmpty()) throw new IllegalArgumentException("empty measured table");
        for (String item : spec.split(",")) {
            String[] kv = item.trim().split("=");
            if (kv.length != 2 || kv[0].trim().isEmpty()) throw new IllegalArgumentException("not ID=UM: " + item);
            double v;
            try {
                v = Double.parseDouble(kv[1].trim());
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException("not a number: " + item);
            }
            if (!(v > 0) || Double.isInfinite(v)) throw new IllegalArgumentException("not a positive size: " + item);
            out.put(kv[0].trim(), v);
        }
        return out;
    }
}
