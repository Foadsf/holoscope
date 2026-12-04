package io.github.foadsf.holoscope;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * Per-frame live-view timing for G-LIVE: one row per drawn camera frame with its sensor timestamp (start of
 * exposure, CLOCK_BOOTTIME), when it was drawn and swapped, and when the display presented it (EGL frame
 * timestamps, CLOCK_MONOTONIC, converted to BOOTTIME with the offset measured at the same moment). The gate tool
 * (python/holoscope/gates/live.py) reads the CSV; summary() gives the same numbers for the report.
 */
final class LiveStats {
    static final String HEADER = "sensor_ns,draw_ns,swap_ns,frame_id,present_ns,latch_ns,composition_ns\n";

    static final class Row {
        long sensorNs, drawNs, swapNs, frameId = -1, presentNs = -1, latchNs = -1, compositionNs = -1;
    }

    private final List<Row> rows = new ArrayList<>();
    private final List<Row> pending = new ArrayList<>();
    private boolean active;
    private long startNs;

    synchronized void start(long nowBoottimeNs) {
        rows.clear();
        pending.clear();
        active = true;
        startNs = nowBoottimeNs;
    }

    synchronized boolean active() {
        return active;
    }

    synchronized void stop() {
        active = false;
    }

    synchronized void add(Row r) {
        if (!active) return;
        rows.add(r);
        if (r.frameId >= 0) pending.add(r);
    }

    /** Rows whose present time is still unknown (the renderer polls these on the GL thread). */
    synchronized List<Row> pending() {
        return new ArrayList<>(pending);
    }

    synchronized void resolved(Row r) {
        pending.remove(r);
    }

    synchronized int size() {
        return rows.size();
    }

    synchronized void writeCsv(File f) throws IOException {
        StringBuilder sb = new StringBuilder(HEADER);
        for (Row r : rows)
            sb.append(r.sensorNs).append(',').append(r.drawNs).append(',').append(r.swapNs).append(',')
                    .append(r.frameId).append(',').append(r.presentNs).append(',').append(r.latchNs).append(',')
                    .append(r.compositionNs).append('\n');
        try (FileOutputStream o = new FileOutputStream(f)) {
            o.write(sb.toString().getBytes(StandardCharsets.UTF_8));
        }
    }

    /** {drawn_fps_median, interval_p95_ms, latency_median_ms, latency_p95_ms, matched_fraction}; NaN when unknown. */
    synchronized double[] summary() {
        return summarize(rows);
    }

    static double[] summarize(List<Row> rows) {
        int n = rows.size();
        if (n < 3) return new double[]{Double.NaN, Double.NaN, Double.NaN, Double.NaN, 0, Double.NaN, Double.NaN,
                Double.NaN};
        double[] iv = new double[n - 1];
        for (int i = 1; i < n; i++) iv[i - 1] = (rows.get(i).sensorNs - rows.get(i - 1).sensorNs) / 1e6;
        // Displayed rate from consecutive present (or swap) times.
        double[] dt = new double[n - 1];
        List<Double> lat = new ArrayList<>();
        int matched = 0;
        for (int i = 0; i < n; i++) {
            Row r = rows.get(i);
            if (r.presentNs > 0) {
                matched++;
                lat.add((r.presentNs - r.sensorNs) / 1e6);
            }
            if (i > 0) {
                Row p = rows.get(i - 1);
                long a = p.presentNs > 0 ? p.presentNs : p.swapNs, b = r.presentNs > 0 ? r.presentNs : r.swapNs;
                dt[i - 1] = (b - a) / 1e6;
            }
        }
        double medDt = percentile(dt, 50);
        double[] l = new double[lat.size()];
        for (int i = 0; i < l.length; i++) l[i] = lat.get(i);
        // Lower bound on present latency when the display present time is not available: last composition start.
        List<Double> cl = new ArrayList<>(), ci = new ArrayList<>();
        long prevC = -1;
        for (Row r : rows) {
            if (r.compositionNs > 0) {
                cl.add((r.compositionNs - r.sensorNs) / 1e6);
                if (prevC > 0) ci.add((r.compositionNs - prevC) / 1e6);
                prevC = r.compositionNs;
            } else {
                prevC = -1;
            }
        }
        double[] cla = new double[cl.size()], cia = new double[ci.size()];
        for (int i = 0; i < cla.length; i++) cla[i] = cl.get(i);
        for (int i = 0; i < cia.length; i++) cia[i] = ci.get(i);
        return new double[]{medDt > 0 ? 1000.0 / medDt : Double.NaN, percentile(dt, 95),
                l.length > 0 ? percentile(l, 50) : Double.NaN, l.length > 0 ? percentile(l, 95) : Double.NaN,
                matched / (double) n, percentile(cla, 50), percentile(cla, 95), percentile(cia, 95)};
    }

    /** Nearest-rank percentile (same definition as the gate tool). */
    static double percentile(double[] v, double p) {
        if (v.length == 0) return Double.NaN;
        double[] s = v.clone();
        Arrays.sort(s);
        int k = (int) Math.ceil(p / 100.0 * s.length) - 1;
        return s[Math.max(0, Math.min(s.length - 1, k))];
    }

    long startNs() {
        return startNs;
    }
}
