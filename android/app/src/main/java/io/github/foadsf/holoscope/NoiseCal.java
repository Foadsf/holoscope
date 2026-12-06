package io.github.foadsf.holoscope;

import android.content.Intent;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.os.SystemClock;
import android.util.Log;
import android.util.Range;
import android.util.Size;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Action noise_cal: calibrates the raw noise model var = shot(iso) * x + read(iso) without any target or help.
 * For each ISO, one RAW burst of pairs: a "dark" pair at the shortest exposure (signal far below one DN at room
 * light) and flat pairs at 1/4, 1 and 3 times the auto exposure's brightness, focused at focus_d (default 0 D, so the
 * scene in view is strongly defocused and smooth). Each pair gives a photon transfer curve over tiles (mean against
 * half the variance of their difference, brightness change between the two frames removed per tile); a line fit per
 * ISO gives shot and read; the parametric model follows across ISOs. Writes noise_model_cam&lt;id&gt;.json (used by
 * every later merge) and ptc_&lt;run&gt;.csv (one tile in eight).
 *
 * <pre>--es action noise_cal [--es isos 50,100,200,400,800] [--es factors 0.25,1,3] [--ef focus_d 0] [--ei tile 16]</pre>
 */
final class NoiseCal {
    private static final String TAG = "holoscope.noise";
    private final CaptureActions.Host host;
    private final String runId;
    private final Intent it;
    private final List<JSONObject> perIso = new ArrayList<>();
    private final List<double[]> fits = new ArrayList<>();  // iso, slope, intercept
    private Writer csv;
    private int tile;
    private long aeProduct;  // exposure ns x ISO of the auto exposure

    NoiseCal(CaptureActions.Host host, String runId, Intent it) {
        this.host = host;
        this.runId = runId;
        this.it = it;
    }

    void start() {
        host.begin(runId, "noise_cal");
        Report rep = host.report(runId);
        CameraController cam = host.cam();
        if (!cam.supportsRaw()) {
            rep.warn("camera " + cam.cameraId() + " has no RAW capability with manual sensor control");
            host.finishRun(runId, "failed");
            return;
        }
        TotalCaptureResult last = cam.lastResult();
        Long e = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer s = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
        if (e == null || s == null) {
            rep.warn("no auto exposure result to scale the flat exposures");
            host.finishRun(runId, "failed");
            return;
        }
        aeProduct = e * s;
        double[] isos = CaptureActions.list(it, "isos", new double[]{50, 100, 200, 400, 800});
        double[] factors = CaptureActions.list(it, "factors", new double[]{0.25, 1, 3});
        float focus = (float) CaptureActions.num(it, "focus_d", 0);
        tile = Math.max(4, ((int) CaptureActions.num(it, "tile", 16)) & ~1);
        Range<Integer> ir = cam.isoRange();
        List<Integer> isoList = new ArrayList<>();
        for (double v : isos) {
            int i = (int) Math.round(v);
            if (ir == null || ir.contains(i)) isoList.add(i);
            else rep.warn("iso " + i + " outside the camera's range " + ir);
        }
        rep.param("isos", new JSONArray(isoList)).param("factors", new JSONArray(toList(factors)))
                .param("focus_d", focus).param("tile", tile).param("ae_exposure_ns", e).param("ae_iso", s);
        try {
            csv = new OutputStreamWriter(new FileOutputStream(new File(host.outDir(), "ptc_" + runId + ".csv")),
                    StandardCharsets.UTF_8);
            csv.write("iso,exposure_ns,pair,mean_dn,var_dn2\n");
            rep.file("ptc", "ptc_" + runId + ".csv");
        } catch (Exception ex) {
            rep.warn("ptc csv: " + ex);
        }
        host.setStatus("noise calibration…");
        next(isoList, 0, factors, focus, SystemClock.elapsedRealtimeNanos());
    }

    private static List<Double> toList(double[] a) {
        List<Double> l = new ArrayList<>();
        for (double v : a) l.add(v);
        return l;
    }

    private void next(List<Integer> isos, int k, double[] factors, float focus, long t0) {
        CameraController cam = host.cam();
        if (k >= isos.size()) {
            finish(t0);
            return;
        }
        final int iso = isos.get(k);
        Range<Long> er = cam.exposureRange();
        long minE = er == null ? 100_000 : er.getLower(), maxE = er == null ? 100_000_000 : Math.min(er.getUpper(), 200_000_000L);
        List<CameraController.FrameSpec> specs = new ArrayList<>();
        specs.add(new CameraController.FrameSpec(minE, iso, focus, false));
        specs.add(new CameraController.FrameSpec(minE, iso, focus, false));
        for (double f : factors) {
            long ex = Math.max(minE, Math.min(maxE, Math.round(aeProduct * f / iso)));
            specs.add(new CameraController.FrameSpec(ex, iso, focus, false));
            specs.add(new CameraController.FrameSpec(ex, iso, focus, false));
        }
        RawBurst.capture(cam, specs, new RawBurst.Captured() {
            @Override
            public void onCaptured(long b, Size size, List<RawBurst.Frame> frames, boolean settled, String note) {
                new Thread(() -> {
                    try {
                        analyse(b, size, iso, frames, settled, note);
                    } catch (Exception ex) {
                        Log.e(TAG, "noise cal", ex);
                        host.report(runId).warn("iso " + iso + ": " + ex);
                    } finally {
                        NativeRaw.burstFree(b);
                    }
                    host.ui(() -> next(isos, k + 1, factors, focus, t0));
                }, "noise-cal").start();
            }

            @Override
            public void onFailed(String why) {
                host.ui(() -> {
                    host.report(runId).warn("iso " + iso + " burst: " + why);
                    next(isos, k + 1, factors, focus, t0);
                });
            }
        });
    }

    private void analyse(long b, Size size, int iso, List<RawBurst.Frame> frames, boolean settled, String note)
            throws Exception {
        int cap = (size.getWidth() / tile) * (size.getHeight() / tile);
        List<Double> allM = new ArrayList<>(), allV = new ArrayList<>();
        JSONArray pairs = new JSONArray();
        double darkVar = Double.NaN, darkMean = Double.NaN;
        for (int p = 0; p + 1 < frames.size(); p += 2) {
            RawBurst.Frame a = frames.get(p), c = frames.get(p + 1);
            double[] m = new double[cap], v = new double[cap];
            int n = NativeRaw.burstPtc(b, a.slot, c.slot, tile, m, v);
            if (n <= 0) continue;
            double sm = 0, sv = 0;
            for (int i = 0; i < n; i++) {
                allM.add(m[i]);
                allV.add(v[i]);
                sm += m[i];
                sv += v[i];
                if (csv != null && (i & 7) == 0)
                    csv.write(String.format(Locale.US, "%d,%d,%d,%.4f,%.4f\n", iso, a.exposureNs, p / 2, m[i], v[i]));
            }
            if (p == 0) {
                darkMean = sm / n;
                darkVar = sv / n;
            }
            pairs.put(new JSONObject().put("pair", p / 2).put("exposure_ns", a.exposureNs).put("iso", a.iso)
                    .put("tiles", n).put("mean_dn", sm / n).put("var_dn2", sv / n)
                    .put("black", new JSONArray(new double[]{a.black[0], a.black[1], a.black[2], a.black[3]}))
                    .put("black_source", a.blackSource).put("clipped_fraction", a.stats[4]));
        }
        double[] mm = new double[allM.size()], vv = new double[allV.size()];
        for (int i = 0; i < mm.length; i++) {
            mm[i] = allM.get(i);
            vv[i] = allV.get(i);
        }
        double[] fit = new double[4];
        int rc = NativeRaw.fitPtc(mm, vv, mm.length, 32, fit);
        // NaN (no dark pair, or a fit that failed) is written as null: JSONObject refuses NaN (issue #87)
        JSONObject j = new JSONObject().put("iso", iso).put("slope", Plane.json(fit[0])).put("intercept", Plane.json(fit[1]))
                .put("bins", Plane.json(fit[2])).put("rms_rel", Plane.json(fit[3])).put("rc", rc).put("tiles", mm.length)
                .put("dark_mean_dn", Plane.json(darkMean)).put("dark_var_dn2", Plane.json(darkVar)).put("primed", settled)
                .put("prime_note", note).put("pairs", pairs);
        synchronized (this) {
            perIso.add(j);
            if (rc == 0) fits.add(new double[]{iso, fit[0], fit[1]});
        }
    }

    private void finish(long t0) {
        Report rep = host.report(runId);
        CameraController cam = host.cam();
        String status = "ok";
        try {
            if (csv != null) csv.close();
            double[] iso = new double[fits.size()], sl = new double[fits.size()], ic = new double[fits.size()];
            for (int i = 0; i < fits.size(); i++) {
                iso[i] = fits.get(i)[0];
                sl[i] = fits.get(i)[1];
                ic[i] = fits.get(i)[2];
            }
            JSONObject noise = new JSONObject().put("per_iso", new JSONArray(perIso));
            if (fits.size() >= 2) {
                double[] m = new double[3];
                NativeRaw.fitNoise(iso, sl, ic, m);
                JSONObject model = new JSONObject().put("shot_per_iso", m[0]).put("read_per_iso2", m[1])
                        .put("read_floor", m[2])
                        .put("model", "var_DN2 = shot_per_iso*iso*x_DN + read_per_iso2*iso^2 + read_floor");
                noise.put("model", model);
                JSONObject file = new JSONObject().put("schema", "holoscope.noise/1").put("camera", cam.cameraId())
                        .put("run_id", runId).put("model", model).put("per_iso", new JSONArray(perIso))
                        .put("method", "photon transfer from frame pairs, dark (shortest exposure) and defocused "
                                + "flat pairs; tile " + tile + " px");
                String name = "noise_model_cam" + cam.cameraId() + ".json";
                Report.writeAtomic(new File(host.outDir(), name), file.toString(1).getBytes(StandardCharsets.UTF_8));
                rep.file("noise_model", name);
            } else {
                rep.warn("fewer than two ISOs calibrated: no model written");
                status = "failed";
            }
            rep.put("noise", noise);
        } catch (Exception e) {
            rep.warn("noise cal: " + e);
            status = "failed";
        }
        rep.timing("total_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        final String fs = status;
        cam.setRawMode(false, () -> host.ui(() -> host.finishRun(runId, fs)));
    }
}
