package io.github.foadsf.holoscope.ui;

/**
 * What the scale readout means, in one line per G-SCALE-0 tier (G-UX-16). The tier and its reason come from ScaleGate
 * through MainActivity; this class only words them. Pure, so the wording is unit-tested.
 */
public final class ScaleHelp {
    /** The G-SCALE-0 tiers, as the UI sees them. */
    public enum State { CALIBRATED, APPROX, UNKNOWN }

    private ScaleHelp() {
    }

    /** The card's tier line: a fixed opening for the tier, then the gate's reason when it gives one. */
    public static String line(State s, String reason) {
        String head;
        switch (s) {
            case CALIBRATED:
                head = "Calibrated scale: lengths here are measurements at this focus.";
                break;
            case APPROX:
                head = "Approximate scale (≈): a guide from the lens, not a measurement.";
                break;
            default:
                head = "No scale: no lengths and no scale bar.";
        }
        if (reason == null || reason.trim().isEmpty()) return head;
        String r = reason.trim();
        return head + "\n" + Character.toUpperCase(r.charAt(0)) + r.substring(1) + (r.endsWith(".") ? "" : ".");
    }
}
