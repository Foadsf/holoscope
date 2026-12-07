package io.github.foadsf.holoscope.ui;

import java.util.ArrayList;
import java.util.List;

/** The calibration panel's state (G-UX-18): the length being set, and the drags added so far with their lengths. */
final class CalDrags {
    static final int MIN_MM = 1, MAX_MM = 1000;

    /** The length the next drag gets, in whole mm (a ruler's marks). */
    int lengthMm = 10;
    private final List<float[]> segs = new ArrayList<>();
    private final List<Integer> lengths = new ArrayList<>();
    private final List<Double> pxs = new ArrayList<>();
    private final List<Double> focuses = new ArrayList<>();

    void step(int deltaMm) {
        lengthMm = Math.max(MIN_MM, Math.min(MAX_MM, lengthMm + deltaMm));
    }

    /** Adds the segment a-b (copied: the handles keep moving) with the current length, at focus focusD. */
    void add(float[] a, float[] b, double px, double focusD) {
        segs.add(new float[]{a[0], a[1], b[0], b[1]});
        lengths.add(lengthMm);
        pxs.add(px);
        focuses.add(focusD);
    }

    /** Each drag's focus when it was added, in dioptres (issue #127): the check judges each drag at its own. */
    double[] focusesD() {
        double[] f = new double[focuses.size()];
        for (int i = 0; i < f.length; i++) f[i] = focuses.get(i);
        return f;
    }

    boolean undo() {
        if (segs.isEmpty()) return false;
        int last = segs.size() - 1;
        segs.remove(last);
        lengths.remove(last);
        pxs.remove(last);
        focuses.remove(last);
        return true;
    }

    void clear() {
        segs.clear();
        lengths.clear();
        pxs.clear();
        focuses.clear();
    }

    int count() {
        return segs.size();
    }

    int lengthAt(int i) {
        return lengths.get(i);
    }

    double pxAt(int i) {
        return pxs.get(i);
    }

    float[][] segments() {
        float[][] s = new float[segs.size()][];
        for (int i = 0; i < s.length; i++) s[i] = segs.get(i).clone();
        return s;
    }

    double[] lengthsMm() {
        double[] l = new double[lengths.size()];
        for (int i = 0; i < l.length; i++) l[i] = lengths.get(i);
        return l;
    }
}
