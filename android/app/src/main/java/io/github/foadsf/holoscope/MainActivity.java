package io.github.foadsf.holoscope;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.SurfaceTexture;
import android.hardware.SensorManager;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.opengl.GLSurfaceView;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.util.Range;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * The microscope screen: live view with manual focus, exposure and ISO, focus peaking, zebra, zoom, torch and a
 * focus-peak search, plus photo capture. Every function is also reachable by intent for automation and gates:
 * <pre>
 * adb shell am start -n io.github.foadsf.holoscope/.MainActivity --es action photo --es run_id r1 [--ef focus_d 10]
 *     [--el exposure_us 10000] [--ei iso 100] [--ez torch true] [--ef zoom 2] [--ez focus_search true]
 * --es action probe | live_bench [--ei seconds 60] [--ez peaking true] [--ez fit_surface true] | focus_search [--ef lo 6] [--ef hi 10]
 *     [--ei n 17] | selftest
 * </pre>
 * Each run writes report_&lt;run_id&gt;.json (holoscope.report/1) into the app's files folder.
 */
public final class MainActivity extends Activity implements CameraController.Listener, PreviewRenderer.Host {
    private static final String TAG = "holoscope";
    private static final int REQ_CAMERA = 1;

    private GLSurfaceView glView;
    private PreviewRenderer renderer;
    private CameraController cam;
    private final GyroRing gyro = new GyroRing();
    private final GravityMeter gravity = new GravityMeter();
    private Calibration calibration;
    private LevelView level;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private SurfaceTexture texture;
    private boolean cameraReady, resumed;
    private TextView info, status;
    private ScaleBarView scaleBar;
    private SeekBar focusBar, expBar, isoBar, zoomBar;
    private TextView focusLbl, expLbl, isoLbl, zoomLbl;
    private Button afBtn, aeBtn, torchBtn, peakBtn, zebraBtn, findBtn, shutterBtn;
    private File outDir;
    private Intent pendingIntent;
    /** Why no camera can be used (every lens failed), or null; camera actions then fail with this reason. */
    private String cameraUnavailable;
    private String runningAction;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        // Usable over the lock screen (adb runs on a PIN-locked phone; the keyguard itself stays untouched).
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true);
            setTurnScreenOn(true);
        } else {
            //noinspection deprecation
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
                    | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        }
        outDir = getExternalFilesDir(null);
        if (outDir == null) outDir = getFilesDir();
        //noinspection ResultOfMethodCallIgnored
        outDir.mkdirs();
        if (Native.LOADED) Native.setThreads(Math.min(4, Runtime.getRuntime().availableProcessors()));
        calibration = new Calibration(this);
        buildUi();
        cam = new CameraController(this, this, gyro);
        pendingIntent = getIntent();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        pendingIntent = intent;
        if (cameraReady || "probe".equals(intent.getStringExtra("action"))
                || "selftest".equals(intent.getStringExtra("action")))
            handleIntent();
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        gyro.start((SensorManager) getSystemService(SENSOR_SERVICE));
        gravity.start((SensorManager) getSystemService(SENSOR_SERVICE));
        glView.onResume();
        if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
        } else {
            maybeOpen();
        }
        // Actions that need no camera run at once.
        String a = pendingIntent == null ? null : pendingIntent.getStringExtra("action");
        if ("probe".equals(a) || "selftest".equals(a)) handleIntent();
    }

    @Override
    protected void onPause() {
        resumed = false;
        cameraReady = false;
        cam.close();
        glView.onPause();
        gyro.stop();
        gravity.stop();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        cam.shutdown();
        super.onDestroy();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        if (code == REQ_CAMERA && res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED) maybeOpen();
        else setStatus("Camera permission is needed for the microscope.");
    }

    @Override
    public void onSurfaceTextureReady(SurfaceTexture st) {
        ui.post(() -> {
            texture = st;
            maybeOpen();
        });
    }

    private void maybeOpen() {
        if (texture == null || !resumed) return;
        if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) return;
        String prefer = pendingIntent != null ? pendingIntent.getStringExtra("camera") : null;
        cam.open(texture, prefer);
    }

    // ---------------------------------------------------------------- CameraController.Listener (camera thread)

    @Override
    public void onOpened(CameraController c) {
        ui.post(() -> {
            CameraCharacteristics cc = c.characteristics();
            Integer orient = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
            Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
            int rot = orient == null ? 90 : orient;
            if (facing != null && facing == CameraCharacteristics.LENS_FACING_FRONT) rot = (360 - rot) % 360;
            renderer.setBufferGeometry(c.previewSize().getWidth(), c.previewSize().getHeight(), rot);
            cameraReady = true;
            cameraUnavailable = null;
            configureControls();
            setStatus(c.toString());
            Log.i(TAG, "opened " + c);
            handleIntent();
        });
    }

    @Override
    public void onResult(TotalCaptureResult r) {
        long now = SystemClock.uptimeMillis();
        if (now - lastInfoMs < 200) return;
        lastInfoMs = now;
        ui.post(() -> updateInfo(r));
    }

    private long lastInfoMs;

    @Override
    public void onError(String message) {
        Log.e(TAG, message);
        ui.post(() -> {
            setStatus(message);
            if (runningAction != null) failRun(message);
            if (message.startsWith("no camera") || message.startsWith("camera list")) {
                cameraUnavailable = message;
                handleIntent();  // a waiting camera action must still end with a report
            }
        });
    }

    // ---------------------------------------------------------------- UI

    private Button button(String label, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(13);
        b.setPadding(8, 0, 8, 0);
        b.setOnClickListener(l);
        return b;
    }

    private LinearLayout row() {
        LinearLayout r = new LinearLayout(this);
        r.setOrientation(LinearLayout.HORIZONTAL);
        r.setGravity(Gravity.CENTER_VERTICAL);
        return r;
    }

    private SeekBar slider(int max, SeekBar.OnSeekBarChangeListener l) {
        SeekBar s = new SeekBar(this);
        s.setMax(max);
        s.setOnSeekBarChangeListener(l);
        return s;
    }

    private TextView label(String t, int widthDp) {
        TextView v = new TextView(this);
        v.setText(t);
        v.setTextColor(Color.WHITE);
        v.setTextSize(13);
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(widthDp), ViewGroup.LayoutParams.WRAP_CONTENT));
        return v;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private abstract static class OnSlide implements SeekBar.OnSeekBarChangeListener {
        abstract void slid(int p);

        @Override
        public void onProgressChanged(SeekBar s, int p, boolean fromUser) {
            if (fromUser) slid(p);
        }

        @Override
        public void onStartTrackingTouch(SeekBar s) {
        }

        @Override
        public void onStopTrackingTouch(SeekBar s) {
        }
    }

    private void buildUi() {
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        glView = new GLSurfaceView(this);
        glView.setEGLContextClientVersion(2);
        glView.setPreserveEGLContextOnPause(true);  // keeps the SurfaceTexture the camera draws into
        renderer = new PreviewRenderer(glView, this);
        glView.setRenderer(renderer);
        glView.setRenderMode(GLSurfaceView.RENDERMODE_WHEN_DIRTY);
        root.addView(glView, new FrameLayout.LayoutParams(-1, -1));

        scaleBar = new ScaleBarView(this);
        root.addView(scaleBar, new FrameLayout.LayoutParams(-1, -1));
        level = new LevelView(this);
        root.addView(level, new FrameLayout.LayoutParams(dp(96), dp(96), Gravity.TOP | Gravity.END));

        info = new TextView(this);
        info.setTextColor(Color.WHITE);
        info.setTextSize(13);
        info.setShadowLayer(4, 0, 0, Color.BLACK);
        info.setPadding(dp(8), dp(8), dp(8), dp(8));
        root.addView(info, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));

        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackgroundColor(0xAA000000);
        panel.setPadding(dp(6), dp(4), dp(6), dp(4));

        LinearLayout r1 = row();
        afBtn = button("AF", v -> {
            cam.controls.afAuto = !cam.controls.afAuto;
            if (!cam.controls.afAuto) {
                TotalCaptureResult lr = cam.lastResult();
                Float fd = lr == null ? null : lr.get(CaptureResult.LENS_FOCUS_DISTANCE);
                if (fd != null) cam.controls.focusDiopters = fd;
            }
            refreshButtons();
            cam.applyControls();
        });
        aeBtn = button("AE", v -> {
            cam.controls.aeAuto = !cam.controls.aeAuto;
            if (!cam.controls.aeAuto) {
                TotalCaptureResult lr = cam.lastResult();
                Long e = lr == null ? null : lr.get(CaptureResult.SENSOR_EXPOSURE_TIME);
                Integer s = lr == null ? null : lr.get(CaptureResult.SENSOR_SENSITIVITY);
                if (e != null) cam.controls.exposureNs = e;
                if (s != null) cam.controls.iso = s;
            }
            refreshButtons();
            cam.applyControls();
        });
        torchBtn = button("Light", v -> {
            cam.controls.torch = !cam.controls.torch;
            refreshButtons();
            cam.applyControls();
        });
        peakBtn = button("Peaking", v -> {
            renderer.peaking = !renderer.peaking;
            refreshButtons();
        });
        zebraBtn = button("Zebra", v -> {
            renderer.zebra = !renderer.zebra;
            refreshButtons();
        });
        findBtn = button("Find focus", v -> runFocusSearch(null));
        for (Button b : new Button[]{afBtn, aeBtn, torchBtn, peakBtn, zebraBtn, findBtn})
            r1.addView(b, new LinearLayout.LayoutParams(0, -2, 1));
        panel.addView(r1);

        LinearLayout r2 = row();
        focusLbl = label("Focus", 96);
        focusBar = slider(1000, new OnSlide() {
            @Override
            void slid(int p) {
                cam.controls.afAuto = false;
                cam.controls.focusDiopters = cam.minFocusDiopters() * p / 1000f;
                refreshButtons();
                cam.applyControls();
            }
        });
        r2.addView(focusLbl);
        r2.addView(focusBar, new LinearLayout.LayoutParams(0, -2, 1));
        panel.addView(r2);

        LinearLayout r3 = row();
        expLbl = label("Exposure", 96);
        expBar = slider(1000, new OnSlide() {
            @Override
            void slid(int p) {
                Range<Long> er = cam.exposureRange();
                if (er == null) return;
                cam.controls.aeAuto = false;
                double lo = Math.log(er.getLower()), hi = Math.log(Math.min(er.getUpper(), 200_000_000L));
                cam.controls.exposureNs = (long) Math.exp(lo + (hi - lo) * p / 1000.0);
                refreshButtons();
                cam.applyControls();
            }
        });
        r3.addView(expLbl);
        r3.addView(expBar, new LinearLayout.LayoutParams(0, -2, 1));
        panel.addView(r3);

        LinearLayout r4 = row();
        isoLbl = label("ISO", 96);
        isoBar = slider(1000, new OnSlide() {
            @Override
            void slid(int p) {
                Range<Integer> ir = cam.isoRange();
                if (ir == null) return;
                cam.controls.aeAuto = false;
                double lo = Math.log(ir.getLower()), hi = Math.log(ir.getUpper());
                cam.controls.iso = (int) Math.round(Math.exp(lo + (hi - lo) * p / 1000.0));
                refreshButtons();
                cam.applyControls();
            }
        });
        r4.addView(isoLbl);
        r4.addView(isoBar, new LinearLayout.LayoutParams(0, -2, 1));
        panel.addView(r4);

        LinearLayout r5 = row();
        zoomLbl = label("Zoom 1.0×", 96);
        zoomBar = slider(1000, new OnSlide() {
            @Override
            void slid(int p) {
                float mz = cam.maxZoom();
                cam.controls.zoom = (float) Math.exp(Math.log(mz) * p / 1000.0);
                cam.applyControls();
            }
        });
        r5.addView(zoomLbl);
        r5.addView(zoomBar, new LinearLayout.LayoutParams(0, -2, 1));
        shutterBtn = button("● Photo", v -> startPhoto(newRunId(), null));
        shutterBtn.setTextSize(16);
        r5.addView(shutterBtn, new LinearLayout.LayoutParams(dp(110), -2));
        panel.addView(r5);

        status = new TextView(this);
        status.setTextColor(0xFFBBBBBB);
        status.setTextSize(11);
        panel.addView(status);

        root.addView(panel, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));
        // keep the scale bar above the control panel, whatever height the panel takes on this screen
        panel.addOnLayoutChangeListener((v, l, tp, r, btm, ol, ot, or, ob) -> {
            FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) scaleBar.getLayoutParams();
            if (lp.bottomMargin != btm - tp) {
                lp.bottomMargin = btm - tp;
                scaleBar.setLayoutParams(lp);
            }
        });
        setContentView(root);
        refreshButtons();
    }

    private void configureControls() {
        boolean mf = cam.manualFocus(), ms = cam.manualSensor();
        focusBar.setEnabled(mf);
        findBtn.setEnabled(mf);
        afBtn.setEnabled(mf);
        expBar.setEnabled(ms);
        isoBar.setEnabled(ms);
        aeBtn.setEnabled(ms);
        torchBtn.setEnabled(cam.hasFlash());
        zoomBar.setEnabled(cam.maxZoom() > 1.01f);
        refreshButtons();
    }

    private void refreshButtons() {
        if (cam == null) return;
        afBtn.setText(cam.controls.afAuto ? "AF" : "MF");
        aeBtn.setText(cam.controls.aeAuto ? "AE" : "ME");
        torchBtn.setTextColor(cam.controls.torch ? Color.YELLOW : Color.BLACK);
        peakBtn.setTextColor(renderer.peaking ? Color.RED : Color.BLACK);
        zebraBtn.setTextColor(renderer.zebra ? Color.BLUE : Color.BLACK);
    }

    private void updateInfo(TotalCaptureResult r) {
        if (!cameraReady) return;
        Float fd = r.get(CaptureResult.LENS_FOCUS_DISTANCE);
        Long e = r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer iso = r.get(CaptureResult.SENSOR_SENSITIVITY);
        double[] g = gravity.mean(PhotoSaver.GRAVITY_WINDOW_NS);
        Plane pl = livePlane(r, g);
        double[] um = pl == null ? new double[]{Double.NaN, Double.NaN} : pl.umPerPx(pl.cx, pl.cy);
        // the preview is shown turned by `rotation`: at 90 or 270 degrees the screen's x axis is the buffer's y axis
        boolean turned = cam.sensorOrientation() % 180 != 0;
        double umPerPreviewPx = turned ? um[1] : um[0];
        if (g != null) {
            double n = Math.sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]);
            level.set(g[0] / n, -g[1] / n, Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, Math.abs(g[2]) / n)))));
        }
        float w = gyro.recentPeak(500_000_000L);
        StringBuilder sb = new StringBuilder();
        sb.append("cam ").append(cam.cameraId());
        if (fd != null) {
            sb.append(String.format(Locale.US, " · %.2f D", fd));
            if (fd > 0) sb.append(String.format(Locale.US, " (%.0f mm)", 1000 / fd));
        }
        if (e != null) sb.append(e >= 1_000_000 ? String.format(Locale.US, " · %.1f ms", e / 1e6)
                : String.format(Locale.US, " · %d µs", e / 1000));
        if (iso != null) sb.append(" · ISO ").append(iso);
        if (!Double.isNaN(umPerPreviewPx)) {
            double k = cam.previewSize().getWidth() / (double) Math.max(1, cam.photoSize().getWidth());
            boolean cal = "ruler_calibration".equals(pl.source);
            sb.append(String.format(Locale.US, "\n%s%.1f × %.1f µm/px (photo) · tilt %.1f°", cal ? "" : "≈ ",
                    um[0] * k, um[1] * k, pl.tiltDeg()));
        }
        if (cam.lastClipped() >= 0) sb.append(String.format(Locale.US, " · clip %.1f%%", 100 * cam.lastClipped()));
        if (!Float.isNaN(w)) sb.append(w < 0.02f ? " · steady" : String.format(Locale.US, " · moving %.2f rad/s", w));
        info.setText(sb.toString());
        if (fd != null && cam.minFocusDiopters() > 0) {
            focusLbl.setText(String.format(Locale.US, "Focus %.2f D", fd));
            if (!focusBar.isPressed()) focusBar.setProgress(Math.round(1000 * fd / cam.minFocusDiopters()));
        }
        if (e != null) expLbl.setText(e >= 1_000_000 ? String.format(Locale.US, "Exp %.1f ms", e / 1e6)
                : String.format(Locale.US, "Exp %d µs", e / 1000));
        if (iso != null) isoLbl.setText("ISO " + iso);
        zoomLbl.setText(String.format(Locale.US, "Zoom %.1f×", cam.controls.zoom));
        // Screen pixels per preview pixel: the renderer fits the upright preview inside the view.
        int vw = glView.getWidth(), vh = glView.getHeight();
        int pw = cam.previewSize().getHeight(), ph = cam.previewSize().getWidth();  // portrait: rotated buffer
        double fit = Math.min(vw / (double) pw, vh / (double) ph);
        scaleBar.set(Double.isNaN(umPerPreviewPx) ? Double.NaN : umPerPreviewPx / fit, true);
    }

    /** The object-plane model of the preview stream now (same rules as PhotoSaver.plane, at the preview size). */
    private Plane livePlane(TotalCaptureResult r, double[] g) {
        try {
            CameraCharacteristics cc = cam.characteristics();
            Float fd = r.get(CaptureResult.LENS_FOCUS_DISTANCE);
            Float fl = r.get(CaptureResult.LENS_FOCAL_LENGTH);
            android.graphics.Rect crop = r.get(CaptureResult.SCALER_CROP_REGION);
            android.util.SizeF phys = cc.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
            android.util.Size arr = cc.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
            if (fd == null || fl == null || phys == null || arr == null || fd <= 0) return null;
            int pw = cam.previewSize().getWidth(), ph = cam.previewSize().getHeight();
            double pitch = ScaleModel.pitchUm(phys.getWidth(), arr.getWidth(), pw, crop == null ? 0 : crop.width());
            Plane pl = Plane.forImage(pw, ph, Plane.thinLensFocalPx(fl, pitch, fd));
            if (g != null && Native.LOADED) {
                double[] d = Native.cameraDown(cam.sensorOrientation(), cam.backFacing(), new double[]{g[0], g[1], g[2]});
                if (d != null) pl.down = d;
            }
            pl.heightMm = 1000.0 / fd * pl.down[2];
            calibration.apply(cam.cameraId(), pl, pw, fd);
            return pl;
        } catch (Exception e) {
            return null;
        }
    }

    private void setStatus(String s) {
        status.setText(s);
    }

    // ---------------------------------------------------------------- actions

    static String newRunId() {
        return new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date());
    }

    private void handleIntent() {
        Intent it = pendingIntent;
        if (it == null) return;
        String action = it.getStringExtra("action");
        if (action == null) {
            pendingIntent = null;
            return;
        }
        if (runningAction != null) return;
        String runId = it.getStringExtra("run_id");
        if (runId == null) runId = newRunId();
        boolean needsCamera = !"probe".equals(action) && !"selftest".equals(action);
        if (needsCamera && !cameraReady) {
            if (cameraUnavailable == null) return;  // still opening: onOpened runs it
            pendingIntent = null;
            writeReport(new Report(runId, action).status("failed").warn("camera unavailable: " + cameraUnavailable),
                    runId);
            return;
        }
        pendingIntent = null;
        switch (action) {
            case "probe":
                runProbe(runId);
                break;
            case "selftest":
                runSelftest(runId);
                break;
            case "photo":
                startPhoto(runId, it);
                break;
            case "live_bench":
                runLiveBench(runId, it);
                break;
            case "focus_search":
                runFocusSearch(it);
                break;
            case "calibrate":
                runCalibrate(runId, it);
                break;
            case "raw_burst":
                runRawBurst(runId, it);
                break;
            default:
                Report r = new Report(runId, action).status("failed").warn("unknown action");
                writeReport(r, runId);
        }
    }

    private Report report;
    private String reportRun;

    private void begin(String runId, String action) {
        runningAction = action;
        report = new Report(runId, action);
        reportRun = runId;
        try {
            report.put("camera", cameraJson());
        } catch (JSONException ignored) {
        }
    }

    private JSONObject cameraJson() throws JSONException {
        JSONObject j = new JSONObject();
        if (cam != null && cam.cameraId() != null) {
            j.put("id", cam.cameraId()).put("preview", CameraController.describe(cam.previewSize()))
                    .put("photo", CameraController.describe(cam.photoSize())).put("photo_jpeg", cam.photoIsJpeg())
                    .put("config_level", cam.configLevel()).put("notes", new JSONArray(cam.notes()));
        }
        return j;
    }

    private void finishRun(String status) {
        if (report == null) return;
        report.status(status);
        writeReport(report, reportRun);
        report = null;
        runningAction = null;
        handleIntent();
    }

    private void failRun(String why) {
        if (report != null) report.warn(why);
        finishRun("failed");
    }

    private void writeReport(Report r, String runId) {
        try {
            r.write(outDir, runId);
            Log.i(TAG, "report_" + runId + ".json written");
        } catch (Exception e) {
            Log.e(TAG, "report", e);
        }
    }

    private void runProbe(String runId) {
        begin(runId, "probe");
        try {
            CameraManager cm = (CameraManager) getSystemService(CAMERA_SERVICE);
            JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
            String name = "device_" + runId + ".json";
            Report.writeAtomic(new File(outDir, name), dev.toString(1).getBytes("UTF-8"));
            report.file("device", name);
            JSONArray order = new JSONArray();
            for (CameraChooser.Lens l : CameraChooser.rank(DeviceInfo.lenses(cm)))
                order.put(new JSONObject().put("id", l.id).put("tier", l.tier())
                        .put("closest_object_pixel_um", Double.isInfinite(l.closestObjectPixelUm()) ? JSONObject.NULL
                                : l.closestObjectPixelUm()));
            report.put("camera_ranking", order);
            report.put("native", Native.LOADED).put("png_compressed", Native.LOADED && Native.pngCompressed() == 1);
            finishRun("ok");
        } catch (Exception e) {
            failRun("probe: " + e);
        }
    }

    private void runSelftest(String runId) {
        begin(runId, "selftest");
        new Thread(() -> {
            String js = Native.LOADED ? Native.vkSelftest() : "{\"vulkan\":false,\"error\":\"no native library\"}";
            ui.post(() -> {
                try {
                    JSONObject j = new JSONObject(js);
                    report.put("vulkan", j);
                    finishRun(j.optBoolean("vulkan") && !"pass".equals(j.optString("parity")) ? "failed" : "ok");
                } catch (JSONException e) {
                    failRun("selftest json: " + e);
                }
            });
        }, "selftest").start();
    }

    private void startPhoto(String runId, Intent it) {
        if (runningAction != null && it == null) {
            Toast.makeText(this, "busy", Toast.LENGTH_SHORT).show();
            return;
        }
        begin(runId, "photo");
        CameraController.Controls c = cam.controls;
        applyIntentControls(it);
        report.param("focus_d", c.afAuto ? -1 : c.focusDiopters).param("af_auto", c.afAuto)
                .param("exposure_us", c.aeAuto ? -1 : c.exposureNs / 1000).param("iso", c.aeAuto ? -1 : c.iso)
                .param("torch", c.torch).param("zoom", c.zoom).param("flicker_hz", c.flickerHz);
        boolean search = it != null && it.getBooleanExtra("focus_search", false);
        report.param("focus_search", search);
        startPhotoNow(runId, it, search, null);
    }

    /** Intent extras shared by every camera action: focus_d (-1 = AF), exposure_us + iso, torch, zoom. */
    private void applyIntentControls(Intent it) {
        CameraController.Controls c = cam.controls;
        if (it != null) {
            // A scripted run starts from the defaults (AF, AE, torch off, no zoom), whatever an earlier run set:
            // the same extras must give the same capture, and the twin model assumes it.
            c.afAuto = true;
            c.aeAuto = true;
            c.torch = false;
            c.zoom = 1f;
            double d = num(it, "focus_d", -1);
            c.afAuto = d < 0;
            if (d >= 0) c.focusDiopters = (float) d;
            double e = num(it, "exposure_us", -1), iso = num(it, "iso", -1);
            if (e > 0 && iso > 0) {
                c.aeAuto = false;
                c.exposureNs = (long) (e * 1000);
                c.iso = (int) iso;
            } else if (e > 0 || iso > 0) {
                report.warn("exposure_us and iso go together; auto exposure kept");
            }
            c.torch = it.getBooleanExtra("torch", false);
            c.zoom = (float) num(it, "zoom", 1);
            cam.applyControls();
        }
    }

    /** A numeric extra given as --ei, --el, --ef, --ed or --es; the default when absent or unreadable. */
    static double num(Intent it, String key, double dflt) {
        Object v = it.getExtras() == null ? null : it.getExtras().get(key);
        if (v instanceof Number) return ((Number) v).doubleValue();
        if (v instanceof String) {
            try {
                return Double.parseDouble((String) v);
            } catch (NumberFormatException ignored) {
                return dflt;
            }
        }
        return dflt;
    }

    /**
     * raw_burst: --ei n N (default 8) RAW_SENSOR frames with identical manual settings (the intent's exposure_us + iso,
     * else the auto exposure's current values locked; focus_d, else AF's current distance held), written as DNGs with
     * their exact merge (docs/RAW.md). The session is reconfigured with a RAW stream for the burst and back after.
     */
    private void runRawBurst(String runId, Intent it) {
        begin(runId, "raw_burst");
        applyIntentControls(it);
        CameraController.Controls c = cam.controls;
        int n = (int) num(it, "n", 8);
        cam.rawWithPreview = it.getBooleanExtra("raw_preview", true);
        cam.rawShadingMap = it.getBooleanExtra("shading_map", false);
        report.param("raw_preview", cam.rawWithPreview).param("shading_map", cam.rawShadingMap);
        report.param("n", n).param("focus_d", c.afAuto ? -1 : c.focusDiopters).param("af_auto", c.afAuto)
                .param("exposure_us", c.aeAuto ? -1 : c.exposureNs / 1000).param("iso", c.aeAuto ? -1 : c.iso)
                .param("torch", c.torch).param("zoom", c.zoom);
        setStatus("RAW: configuring…");
        final Report mine = report;
        ui.postDelayed(() -> {  // a camera that never comes back must not hold the action queue
            if (report != mine) return;
            cam.setRawMode(false, null);
            failRun("raw: timeout");
        }, 30000);
        final long t0 = SystemClock.elapsedRealtimeNanos();
        cam.setRawMode(true, () -> ui.post(() -> {
            if (!cam.rawMode()) {
                cam.setRawMode(false, null);
                if (report == mine) failRun("raw: this camera has no usable RAW_SENSOR stream");
                return;
            }
            if (report != mine) return;
            mine.timing("configure_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
            ui.postDelayed(() -> {  // let AE/AF settle on the new session before locking them
                final long t1 = SystemClock.elapsedRealtimeNanos();
                setStatus("RAW: capturing " + n + "…");
                cam.rawBurst(n, new CameraController.RawCallback() {
                    @Override
                    public void onBurst(List<CameraController.RawFrame> frames, long shutterNs) {
                        mine.timing("capture_ms", (SystemClock.elapsedRealtimeNanos() - t1) / 1e6);
                        new Thread(() -> {
                            String err = null;
                            try {
                                RawSaver.save(cam, frames, shutterNs, outDir, runId, mine, gravity, calibration);
                            } catch (Exception e) {
                                Log.e(TAG, "raw save", e);
                                err = "raw save: " + e;
                            } finally {
                                for (CameraController.RawFrame f : frames) cam.releaseRaw(f);
                            }
                            final String fe = err;
                            ui.post(() -> cam.setRawMode(false, () -> ui.post(() -> {
                                if (report != mine) return;
                                if (fe != null) {
                                    failRun(fe);
                                } else {
                                    setStatus("saved rawmerge_" + runId + ".dng");
                                    finishRun("ok");
                                }
                            })));
                        }, "raw-save").start();
                    }

                    @Override
                    public void onFailed(String reason) {
                        ui.post(() -> cam.setRawMode(false, () -> ui.post(() -> {
                            if (report == mine) failRun("raw: " + reason);
                        })));
                    }
                });
            }, 800);
        }));
    }

    /** Runs on the save thread after the photo is written, with the plane model recorded in it. */
    interface AfterSave {
        void run(CameraController.Photo p, Plane plane) throws Exception;
    }

    private void startPhotoNow(String runId, Intent it, boolean search, AfterSave after) {
        Runnable shoot = () -> {
            final long t0 = SystemClock.elapsedRealtimeNanos();
            setStatus("capturing…");
            cam.takePhoto(new CameraController.PhotoCallback() {
                @Override
                public void onPhoto(CameraController.Photo p) {
                    new Thread(() -> {
                        try {
                            CameraManager cm = (CameraManager) getSystemService(CAMERA_SERVICE);
                            JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
                            JSONObject params = new JSONObject(report.params.toString());
                            report.timing("capture_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
                            Plane pl = PhotoSaver.save(cam, p, outDir, runId, dev, params, report, gravity,
                                    calibration);
                            if (after != null) after.run(p, pl);
                            ui.post(() -> {
                                setStatus("saved photo_" + runId + ".png");
                                finishRun("ok");
                            });
                        } catch (Exception e) {
                            Log.e(TAG, "photo save", e);
                            ui.post(() -> failRun("save: " + e));
                        }
                    }, "photo-save").start();
                }

                @Override
                public void onFailed(String reason) {
                    ui.post(() -> failRun("photo: " + reason));
                }
            });
        };
        if (search) {
            runFocusSearchThen(shoot);
        } else {
            ui.postDelayed(shoot, it != null ? 800 : 0);  // intent: let the new controls settle
        }
    }

    /**
     * calibrate: --ez reset true clears this camera's calibration; --ef f_px F [--ei width W] [--ef k1 --ef k2] stores
     * a lens fitted on the host (holoscope.calib.fit_camera); --ef length_mm L --ef x0 --ef y0 --ef x1 --ef y1 takes
     * a photo with the usual controls and stores the plane distance that makes the photo's segment (x0, y0)-(x1, y1)
     * measure L at its focus setting.
     */
    private void runCalibrate(String runId, Intent it) {
        begin(runId, "calibrate");
        String id = cam.cameraId();
        try {
            if (it.getBooleanExtra("reset", false)) {
                calibration.reset(id);
                report.param("reset", true);
            }
            double f = num(it, "f_px", -1);
            if (f > 0) {
                int w = (int) num(it, "width", cam.photoSize().getWidth());
                double k1 = num(it, "k1", 0), k2 = num(it, "k2", 0);
                calibration.setLens(id, f, w, k1, k2, runId);
                report.param("f_px", f).param("width", w).param("k1", k1).param("k2", k2);
            }
            double len = num(it, "length_mm", -1);
            if (len > 0) {
                double x0 = num(it, "x0", -1), y0 = num(it, "y0", -1), x1 = num(it, "x1", -1), y1 = num(it, "y1", -1);
                report.param("length_mm", len).param("x0", x0).param("y0", y0).param("x1", x1).param("y1", y1);
                applyIntentControls(it);
                CameraController.Controls c = cam.controls;
                report.param("focus_d", c.afAuto ? -1 : c.focusDiopters).param("af_auto", c.afAuto);
                if (c.afAuto) report.warn("calibrating with autofocus: the height applies only at the focus AF chose");
                startPhotoNow(runId, it, false, (p, pl) -> {
                    double unit = pl.heightMm;
                    pl.heightMm = 1.0;
                    double d = pl.distance(x0, y0, x1, y1);
                    pl.heightMm = unit;
                    if (!(d > 0)) throw new IllegalStateException("segment does not meet the object plane");
                    double h = len / d;
                    calibration.addHeight(id, p.header.focusDiopters, h, runId);
                    report.put("calibration", calibration.get(id).put("camera", id)
                            .put("new_height_mm", h).put("focus_d", p.header.focusDiopters));
                });
                return;
            }
            report.put("calibration", calibration.get(id).put("camera", id));
            finishRun("ok");
        } catch (Exception e) {
            failRun("calibrate: " + e);
        }
    }

    private void runFocusSearchThen(Runnable next) {
        float hi = cam.minFocusDiopters();
        cam.focusSearch(Math.max(0, hi - 4f), hi, 21, (peak, steps, scores) -> ui.post(() -> {
            if (report != null) {
                try {
                    JSONArray s = new JSONArray(), v = new JSONArray();
                    for (int i = 0; i < steps.length; i++) {
                        s.put(steps[i]);
                        v.put(scores[i]);
                    }
                    report.put("focus_search", new JSONObject().put("peak_diopters", Double.isNaN(peak) ? JSONObject.NULL
                            : peak).put("steps", s).put("scores", v));
                } catch (JSONException ignored) {
                }
                if (steps.length == 0) report.warn((cam.manualFocus() ? "no analysis stream" : "fixed-focus camera")
                        + ": no focus search; photo at the current focus");
                else if (Double.isNaN(peak)) report.warn("no focus peak found; photo at the current focus");
            }
            refreshButtons();
            ui.postDelayed(next, 300);
        }));
    }

    private void runFocusSearch(Intent it) {
        boolean fromIntent = it != null;
        String runId = fromIntent && it.getStringExtra("run_id") != null ? it.getStringExtra("run_id") : newRunId();
        if (runningAction != null) return;
        begin(runId, "focus_search");
        float hi = fromIntent ? (float) num(it, "hi", cam.minFocusDiopters()) : cam.minFocusDiopters();
        float lo = fromIntent ? (float) num(it, "lo", Math.max(0, hi - 4f)) : Math.max(0, hi - 4f);
        int n = fromIntent ? (int) num(it, "n", 21) : 21;
        report.param("lo", lo).param("hi", hi).param("n", n);
        setStatus("searching focus…");
        final long t0 = SystemClock.elapsedRealtimeNanos();
        cam.focusSearch(lo, hi, n, (peak, steps, scores) -> ui.post(() -> {
            try {
                JSONArray s = new JSONArray(), v = new JSONArray();
                for (int i = 0; i < steps.length; i++) {
                    s.put(steps[i]);
                    v.put(scores[i]);
                }
                report.put("focus_search", new JSONObject().put("peak_diopters", Double.isNaN(peak) ? JSONObject.NULL
                        : peak).put("steps", s).put("scores", v));
                report.timing("search_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
            } catch (JSONException ignored) {
            }
            if (steps.length == 0) report.warn(cam.manualFocus() ? "no focus search: no analysis stream on this camera"
                    : "fixed-focus camera: no focus search");
            else if (Double.isNaN(peak)) report.warn("no focus peak between lo and hi (too little texture, or out of range)");
            setStatus(Double.isNaN(peak) ? "no focus peak found (texture? range?)"
                    : String.format(Locale.US, "focus peak %.2f D (%.1f mm)", peak, 1000 / peak));
            refreshButtons();
            finishRun(Double.isNaN(peak) ? "failed" : "ok");
        }));
    }

    private void runLiveBench(String runId, Intent it) {
        begin(runId, "live_bench");
        applyIntentControls(it);
        renderer.pacing = it.getBooleanExtra("pacing", false);
        report.param("pacing", renderer.pacing).param("exposure_us", cam.controls.aeAuto ? -1 : cam.controls.exposureNs / 1000);
        int seconds = (int) num(it, "seconds", 60);
        renderer.peaking = it.getBooleanExtra("peaking", true);
        refreshButtons();
        boolean fit = it.getBooleanExtra("fit_surface", true);
        if (fit != renderer.fitSurface) {
            renderer.fitSurface = fit;
            glView.post(renderer::fitSurfaceSize);
        }
        report.param("fit_surface", fit);
        report.param("seconds", seconds).param("peaking", renderer.peaking)
                .param("preview", CameraController.describe(cam.previewSize()))
                .param("present_timestamps", renderer.presentTimestamps())
                .param("egl_timestamp_support", renderer.timestampSupport());
        renderer.lastQueryError = 0;
        setStatus("live bench " + seconds + " s…");
        // Start recording once a surface resize has settled; record 100 ms past the requested time so the frames
        // cover all of it (G-LIVE asks for 60 s).
        ui.postDelayed(() -> renderer.stats.start(SystemClock.elapsedRealtimeNanos()), 700);
        ui.postDelayed(() -> {
            renderer.stats.stop();
            // Give the display a moment to report the last present times.
            ui.postDelayed(() -> {
                try {
                    String name = "live_" + runId + ".csv";
                    renderer.stats.writeCsv(new File(outDir, name));
                    report.file("live_csv", name);
                    double[] s = renderer.stats.summary();
                    report.put("live", new JSONObject().put("frames", renderer.stats.size())
                            .put("drawn_fps_median", nan(s[0])).put("interval_p95_ms", nan(s[1]))
                            .put("latency_median_ms", nan(s[2])).put("latency_p95_ms", nan(s[3]))
                            .put("matched_fraction", s[4]).put("egl_query_error", renderer.lastQueryError)
                            .put("composition_latency_median_ms", nan(s[5])).put("composition_latency_p95_ms", nan(s[6]))
                            .put("composition_interval_p95_ms", nan(s[7]))
                            .put("pace_delay_ms", renderer.paceDelayNs() / 1e6).put("surface", renderer.surfaceSize()));
                    finishRun("ok");
                } catch (Exception e) {
                    failRun("live bench: " + e);
                }
            }, 500);
        }, 700 + seconds * 1000L + 100);
    }

    private static Object nan(double v) {
        return Double.isNaN(v) ? JSONObject.NULL : v;
    }
}
