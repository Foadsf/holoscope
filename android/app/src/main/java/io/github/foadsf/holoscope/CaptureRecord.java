package io.github.foadsf.holoscope;

import android.content.Context;
import android.content.Intent;
import android.hardware.SensorManager;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.os.SystemClock;
import android.util.Size;

import org.json.JSONObject;

import java.io.File;

/**
 * Actions record and led_interleave: N frames of the analysis stream (luma) at a held exposure, ISO and focus, with
 * the IMU, into capture_&lt;run&gt;.mcap; led_interleave lights one frame in `period` (FlashPlan).
 *
 * <pre>
 * --es action led_interleave [--ei period 4] [--ei frames 200] [--ei exposure_us E --ei iso I] [--ef focus_d D]
 *     [--es tonemap linear|default] [--ez imu true]
 * --es action record [--ei frames 100] [--ei exposure_us E --ei iso I] [--ef focus_d D] [--ez torch false]
 *     [--es tonemap default|linear] [--ez imu true] [--ez anti_flicker true]
 * --es action imu_burst [--ei frames 90] [--ei exposure_us E --ei iso I] [--ei max_exposure_us 10000] [--ef focus_d D]
 * --es action light_interleave --es source torch|hrm_red|hrm_ir [--ei half_ms 500] [--ei frames 200] (+ record's)
 * </pre>
 * imu_burst is record for handheld multi-view: OIS off, the IMU on, and the held exposure capped at max_exposure_us
 * (the ISO raised by the same factor, within the sensor's range) so frames stay sharp while the hand moves.
 * light_interleave with source torch is led_interleave (one lit frame in `period`). With a heart-rate LED it switches
 * that LED (Lights.Hrm) every half_ms while recording, and writes the switches to light_&lt;run&gt;.csv (t_ns, kind:
 * 1 on, 0 off, 2 first sensor event after on): a frame is tagged lit when its whole exposure lies after an "on" and
 * before the next "off", unlit when it lies wholly in an off interval, and as a transition otherwise.
 * Without exposure_us and iso the auto exposure's last values are held (rounded to the flicker period); with
 * anti_flicker false a requested exposure is used as given (to show what flicker does). Every live shake value of
 * the run (CameraController.shakePx, with the calibrated gyro offset) goes to shake_&lt;run&gt;.csv (G-SHAKE-5).
 */
final class CaptureRecord {
    private final CaptureActions.Host host;
    private final String runId, action;
    private final Intent it;
    private final Context ctx;
    private final java.util.concurrent.atomic.AtomicBoolean finished = new java.util.concurrent.atomic.AtomicBoolean();
    private boolean savedOis;
    private Lights.Hrm hrm;
    private Lights.Source source;
    private int halfMs;

    CaptureRecord(Context ctx, CaptureActions.Host host, String runId, String action, Intent it) {
        this.ctx = ctx;
        this.host = host;
        this.runId = runId;
        this.action = action;
        this.it = it;
    }

    void start() {
        host.begin(runId, action);
        final Report rep = host.report();
        final CameraController cam = host.cam();
        final CameraController.Controls c = cam.controls;
        if ("light_interleave".equals(action)) {
            String sk = it == null ? null : it.getStringExtra("source");
            source = sk == null ? null : Lights.Source.of(sk);
            String why = source == null ? "source must be torch, hrm_red or hrm_ir" : Lights.unavailable(ctx, cam, source);
            if (why != null) {
                rep.param("source", sk).warn("light source unavailable: " + why);
                host.finishRun("failed");
                return;
            }
            rep.param("source", source.key);
            if (source.hrm()) {
                halfMs = Math.max(50, (int) CaptureActions.num(it, "half_ms", 500));
                rep.param("half_ms", halfMs);
                SensorManager sm = (SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE);
                hrm = new Lights.Hrm(sm, Lights.hrmSensor(sm, source));
            }
        }
        final boolean led = "led_interleave".equals(action) || source == Lights.Source.TORCH;
        final boolean handheld = "imu_burst".equals(action);
        final int frames = Math.max(1, (int) CaptureActions.num(it, "frames", led ? 200 : handheld ? 90 : 100));
        final int period = led ? FlashPlan.period((int) CaptureActions.num(it, "period", FlashPlan.DEFAULT_PERIOD)) : 0;
        final boolean imu = handheld || CaptureActions.bool(it, "imu", true);
        final double maxExpUs = handheld ? CaptureActions.num(it, "max_exposure_us", 10_000) : -1;
        final boolean antiFlicker = CaptureActions.bool(it, "anti_flicker", true);
        String tm = it == null ? null : it.getStringExtra("tonemap");
        final boolean linear = tm == null ? led : "linear".equalsIgnoreCase(tm);
        double eUs = CaptureActions.num(it, "exposure_us", -1), iso = CaptureActions.num(it, "iso", -1);
        double fd = CaptureActions.num(it, "focus_d", -1);
        TotalCaptureResult last = cam.lastResult();
        Float lastFd = last == null ? null : last.get(CaptureResult.LENS_FOCUS_DISTANCE);
        final int savedFlicker = c.flickerHz;
        // a scripted run starts from the defaults, as MainActivity's actions do
        c.torch = !led && CaptureActions.bool(it, "torch", false);
        c.linearTonemap = linear;
        c.ledPeriod = 0;
        savedOis = c.ois;
        if (handheld) c.ois = false;
        if (!antiFlicker) c.flickerHz = 0;
        if (eUs > 0 && iso > 0) {
            c.aeAuto = false;
            c.exposureNs = (long) (eUs * 1000);
            c.iso = (int) iso;
        } else {
            Long e = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Integer s = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
            if (e != null && s != null) {
                c.aeAuto = false;
                c.exposureNs = e;
                c.iso = s;
            }
        }
        if (maxExpUs > 0 && !c.aeAuto && c.exposureNs > maxExpUs * 1000) {
            // keep the exposure product: shorter exposure, higher ISO (capped by the sensor's range)
            double k = c.exposureNs / (maxExpUs * 1000);
            c.exposureNs = (long) (maxExpUs * 1000);
            android.util.Range<Integer> ir = cam.isoRange();
            int want = (int) Math.round(c.iso * k);
            c.iso = ir == null ? want : Math.max(ir.getLower(), Math.min(ir.getUpper(), want));
            c.flickerHz = 0;  // a capped exposure below one flicker period cannot be a multiple of it
        }
        if (fd >= 0 && cam.manualFocus()) {
            c.afAuto = false;
            c.focusDiopters = (float) fd;
        } else if (lastFd != null && cam.manualFocus()) {
            c.afAuto = false;
            c.focusDiopters = lastFd;
        }
        rep.param("frames", frames).param("period", period).param("imu", imu).param("tonemap", linear ? "linear" : "default")
                .param("tonemap_supported", cam.supportsTonemapCurve()).param("exposure_us", c.aeAuto ? -1 : c.exposureNs / 1000.0)
                .param("applied_exposure_us", c.aeAuto ? -1 : cam.appliedExposure(c.exposureNs) / 1000.0)
                .param("iso", c.aeAuto ? -1 : c.iso).param("focus_d", c.afAuto ? -1 : c.focusDiopters)
                .param("anti_flicker", antiFlicker).param("torch", c.torch).param("ois", c.ois)
                .param("max_exposure_us", maxExpUs);
        if (led && !cam.setLedInterleave(period)) {
            rep.warn("led interleave refused: " + cam.ledNote());
            c.flickerHz = savedFlicker;
            c.ois = savedOis;
            closeHrm();
            host.finishRun("failed");
            return;
        }
        if (!led) cam.applyControls();
        Size s = cam.analysisSize();
        if (s == null) {
            rep.warn("no analysis stream to record");
            c.flickerHz = savedFlicker;
            c.ois = savedOis;
            closeHrm();
            host.finishRun("failed");
            return;
        }
        final String name = "capture_" + runId + ".mcap";
        final JSONObject session = new JSONObject();
        final Recorder rec;
        try {
            CameraManager cm = (CameraManager) ctx.getSystemService(Context.CAMERA_SERVICE);
            JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
            JSONObject ledJ = new JSONObject().put("mode", led ? FlashPlan.INTERLEAVE : c.torch ? FlashPlan.TORCH : FlashPlan.OFF)
                    .put("period", period);
            session.put("schema", "holoscope.session/1").put("mode", action).put("run_id", runId)
                    .put("controls", new JSONObject().put("flash", ledJ).put("exposure_ns", cam.appliedExposure(c.exposureNs))
                            .put("iso", c.iso).put("focus_d", c.afAuto ? JSONObject.NULL : c.focusDiopters)
                            .put("tonemap", linear ? "linear" : "default").put("flicker_hz", c.flickerHz))
                    .put("size", s.getWidth() + "x" + s.getHeight());
            rec = new Recorder(new File(host.outDir(), name).getPath(), dev.toString(), session.toString(), runId);
        } catch (Exception e) {
            rep.warn("recorder: " + e);
            c.flickerHz = savedFlicker;
            c.ois = savedOis;
            closeHrm();
            host.finishRun("failed");
            return;
        }
        if (!rec.isOpen()) {
            rep.warn("capture file could not be opened");
            c.flickerHz = savedFlicker;
            c.ois = savedOis;
            closeHrm();
            host.finishRun("failed");
            return;
        }
        if (imu) rec.startImu((SensorManager) ctx.getSystemService(Context.SENSOR_SERVICE));
        // G-SHAKE-5: every live shake value of the run, with the measured gyro offset when one is calibrated
        RawBurst.loadShakeOffset(host.outDir(), cam);
        rep.param("gyro_offset_ns", cam.gyroOffsetNs).param("focal_px", Double.isNaN(cam.focalPx()) ? null : cam.focalPx())
                .param("sensor_orientation", cam.sensorOrientation());
        cam.shakeLog = java.util.Collections.synchronizedList(new java.util.ArrayList<long[]>());
        host.setStatus(led ? "LED interleave…" : "recording…");
        final long t0 = SystemClock.elapsedRealtimeNanos();
        final int[] tally0 = snapshot(cam.ledTally);
        // let the held controls (and the burst pattern) settle for half a second before the first recorded frame
        host.ui(() -> new android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(() -> {
            cam.record(rec, frames, () -> new Thread(() -> done(rec, name, frames, t0, tally0, led, savedFlicker)).start());
            if (hrm != null) toggle(true);
        }, 500));
        final long timeoutMs = 10_000 + frames * 100L;
        new android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(() -> {
            if (rec.isOpen() && host.report() == rep) {
                cam.record(null, 0, null);
                new Thread(() -> {
                    rep.warn("timeout: " + rec.frames() + " of " + frames + " frames written");
                    done(rec, name, frames, t0, tally0, led, savedFlicker);
                }).start();
            }
        }, timeoutMs);
    }

    private void closeHrm() {
        if (hrm != null) hrm.close();
        hrm = null;
    }

    /** The heart-rate LED's switching: lit and unlit for half_ms each until the run ends. */
    private void toggle(final boolean lit) {
        if (finished.get() || hrm == null) return;
        hrm.set(lit);
        new android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(() -> toggle(!lit), halfMs);
    }

    private static int[] snapshot(FlashPlan.Tally t) {
        synchronized (t) {
            return new int[]{t.frames, t.litRequested, t.litReported, t.firedOnLit, t.firedOnUnlit, t.mismatch};
        }
    }

    private void done(Recorder rec, String name, int want, long t0, int[] tally0, boolean led, int savedFlicker) {
        if (!finished.compareAndSet(false, true)) return;
        CameraController cam = host.cam();
        int[] tally1 = snapshot(cam.ledTally);
        int[] st = rec.close("\"dropped\":" + cam.recordDropped());
        Report rep = host.report();
        if (rep == null) {
            cam.shakeLog = null;
            return;
        }
        String status = st[3] == 0 && st[0] >= want ? "ok" : "failed";
        try {
            JSONObject r = new JSONObject().put("file", name).put("frames_written", st[0]).put("frames_wanted", want)
                    .put("sensor_events", st[1]).put("write_errors", st[2]).put("close_rc", st[3])
                    .put("dropped", cam.recordDropped());
            if (led) {
                r.put("led", new JSONObject().put("period", cam.controls.ledPeriod)
                        .put("tally_during_run", new JSONObject().put("frames", tally1[0] - tally0[0])
                                .put("lit_requested", tally1[1] - tally0[1]).put("lit_reported", tally1[2] - tally0[2])
                                .put("fired_on_lit", tally1[3] - tally0[3]).put("fired_on_unlit", tally1[4] - tally0[4])
                                .put("mismatch", tally1[5] - tally0[5]))
                        .put("note", cam.ledNote() == null ? JSONObject.NULL : cam.ledNote()));
            }
            rep.put("record", r).file("capture", name);
            if (hrm != null) {
                java.util.List<long[]> sw = hrm.close();
                StringBuilder sb = new StringBuilder("t_ns,kind\n");
                int on = 0;
                for (long[] e : sw) {
                    sb.append(e[0]).append(',').append(e[1]).append('\n');
                    if (e[1] == 1) on++;
                }
                String ln = "light_" + runId + ".csv";
                Report.writeAtomic(new File(host.outDir(), ln), sb.toString().getBytes("UTF-8"));
                rep.file("light", ln);
                boolean runs = hrm.events() > 0;
                rep.put("light", new JSONObject().put("source", source.key).put("half_ms", halfMs).put("switched_on", on)
                        .put("sensor_events", hrm.events()).put("runs", runs));
                if (!runs) rep.warn("the " + source.key + " sensor delivered no events while registered: its LED did not run");
                hrm = null;
            }
            java.util.List<long[]> log = cam.shakeLog;
            cam.shakeLog = null;
            if (log != null && !log.isEmpty()) {
                StringBuilder sb = new StringBuilder("t_sensor_ns,live_px\n");
                synchronized (log) {
                    for (long[] e : log) sb.append(e[0]).append(',').append(Float.intBitsToFloat((int) e[1])).append('\n');
                }
                String sn = "shake_" + runId + ".csv";
                Report.writeAtomic(new File(host.outDir(), sn), sb.toString().getBytes("UTF-8"));
                rep.file("shake", sn);
            }
        } catch (Exception e) {
            rep.warn("record report: " + e);
            status = "failed";
        }
        rep.timing("record_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
        if (st[0] < want) rep.warn(st[0] + " of " + want + " frames written");
        final String fs = status;
        cam.controls.flickerHz = savedFlicker;
        cam.controls.ois = savedOis;
        cam.controls.linearTonemap = false;
        if (led) cam.setLedInterleave(0);
        host.ui(() -> host.finishRun(fs));
    }
}
