package io.github.foadsf.holoscope;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.SurfaceTexture;
import android.hardware.SensorManager;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.display.DisplayManager;
import android.opengl.GLSurfaceView;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;
import android.util.Range;
import android.view.Surface;
import android.view.WindowManager;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;

import io.github.foadsf.holoscope.ui.BackOrder;
import io.github.foadsf.holoscope.ui.GalleryActivity;
import io.github.foadsf.holoscope.ui.Haptics;
import io.github.foadsf.holoscope.ui.ImageGeometry;
import io.github.foadsf.holoscope.ui.MicroscopeScreen;
import io.github.foadsf.holoscope.ui.ScaleHelp;
import io.github.foadsf.holoscope.ui.Mode;
import io.github.foadsf.holoscope.ui.OrientationFollower;
import io.github.foadsf.holoscope.ui.PhotoFormat;
import io.github.foadsf.holoscope.ui.StackPlan;
import io.github.foadsf.holoscope.ui.SurfaceActivity;

/**
 * The microscope activity: owns the camera, the preview renderer and the scripted actions; the screen itself
 * ({@link MicroscopeScreen} in {@code ui/}) is pure view code that reports user actions through its listener. Every
 * function is also reachable by intent for automation and gates:
 * <pre>
 * adb shell am start -n io.github.foadsf.holoscope/.MainActivity --es action photo --es run_id r1 [--ef focus_d 10]
 *     [--el exposure_us 10000] [--ei iso 100] [--ez torch true] [--ef zoom 2] [--ez focus_search true]
 * --es action probe | live_bench [--ei seconds 60] [--ez peaking true] [--ez fit_surface true] | focus_search [--ef lo 6] [--ef hi 10]
 *     [--ei n 17] [--ef roi_x 0.5 --ef roi_y 0.5 --ef roi_size 0.25] | selftest
 * </pre>
 * Each run writes report_&lt;run_id&gt;.json (holoscope.report/1) into the app's files folder.
 */
public final class MainActivity extends Activity implements CameraController.Listener, PreviewRenderer.Host,
        MicroscopeScreen.Listener {
    private static final String TAG = "holoscope";
    private static final int REQ_CAMERA = 1;
    /** Longest manual exposure the slider offers (the 50 Hz rounding keeps it a multiple of 10 ms). */
    private static final long MAX_SLIDER_EXPOSURE_NS = 200_000_000L;

    private GLSurfaceView glView;
    private PreviewRenderer renderer;
    private CameraController cam;
    private final GyroRing gyro = new GyroRing();
    private final GravityMeter gravity = new GravityMeter();
    private Calibration calibration;
    private LevelView level;
    private final PlaneMeasureEngine measure = new PlaneMeasureEngine();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private SurfaceTexture texture;
    private boolean cameraReady, live;
    private OrientationFollower orientation;
    private MicroscopeScreen screen;
    private ScaleBarView scaleBar;
    private File outDir;
    private Intent pendingIntent;
    /** Why no camera can be used (every lens failed), or null; camera actions then fail with this reason. */
    private String cameraUnavailable;
    private String runningAction;
    private int displayRotation = -1;
    private DisplayManager.DisplayListener displayListener;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        // The layout stays in the phone's natural (portrait) orientation, like stock camera apps; the pin or gravity
        // only turns labels, icons and readouts in place (OrientationFollower, G-UX-12). configChanges keeps the
        // camera session through any configuration change.
        orientation = new OrientationFollower(this);
        orientation.setListener((source, pin, turn) -> {
            if (screen == null) return;
            screen.setOrientationPin(pin);
            screen.setTurn(turn);
        });
        orientation.restore();
        WindowManager.LayoutParams wlp = getWindow().getAttributes();
        wlp.rotationAnimation = WindowManager.LayoutParams.ROTATION_ANIMATION_CROSSFADE;
        getWindow().setAttributes(wlp);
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
        armCameraWait(pendingIntent);
    }

    /**
     * An action that needs the camera ends with a report within ActionTimeouts.CAMERA_WAIT_MS of the camera failing to
     * open, even if the camera never answers; time spent queued behind another running action does not count.
     */
    private void armCameraWait(final Intent it) {
        final String action = it == null ? null : it.getStringExtra("action");
        if (!ActionTimeouts.needsCamera(action)) return;
        ui.postDelayed(new Runnable() {
            @Override
            public void run() {
                switch (ActionTimeouts.waitForCamera(pendingIntent == it, runningAction != null)) {
                    case DONE:
                        return;
                    case WAIT:
                        ui.postDelayed(this, ActionTimeouts.CAMERA_WAIT_MS);
                        return;
                    default:
                        pendingIntent = null;
                        String runId = sanitiseRunId(it.getStringExtra("run_id"));  // AN-1
                        String w = ActionTimeouts.waitWarning(ActionTimeouts.CAMERA_WAIT_MS, lastCameraError);
                        Log.w(TAG, action + " " + runId + ": " + w);
                        writeReport(new Report(runId, action).status("failed").warn(w), runId);
                }
            }
        }, ActionTimeouts.CAMERA_WAIT_MS);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        pendingIntent = intent;
        // The camera now stays open across the intent's pause and resume, so a request for another lens reopens here;
        // the action then runs when that lens is ready (onOpened).
        String prefer = intent.getStringExtra("camera");
        if (cameraReady && prefer != null && !prefer.equals(cam.cameraId())) {
            cameraReady = false;
            maybeOpen();
        }
        // A camera marked unavailable gets a fresh attempt, as each intent's resume used to make; the attempt ends in
        // onOpened or onError, and both run the action or write its failed report.
        String action = intent.getStringExtra("action");
        if (ActionTimeouts.retryOnIntent(action, cameraReady, cameraUnavailable)) {
            cameraUnavailable = null;
            maybeOpen();
        }
        armCameraWait(intent);
        if (cameraReady || "probe".equals(intent.getStringExtra("action"))
                || "selftest".equals(intent.getStringExtra("action")))
            handleIntent();
    }

    // The camera, the preview's GL thread and the sensors run from onStart to onStop, not from onResume to onPause: an
    // intent delivered to the running activity (the bench's and the CI's `am start --es action ...`) pauses and resumes
    // it, and closing the camera there reopened it for every intent (G-UX-17). A pause with the screen off closes them
    // too: shown over the lock screen, the activity may be paused without being stopped.

    @Override
    protected void onStart() {
        super.onStart();
        startLive();
    }

    @Override
    protected void onResume() {
        super.onResume();
        startLive();  // after a screen-off pause
        reopenAfterLoss("resume");
        reopenIfLost();
        refreshGallery();
        // Actions that need no camera run at once.
        String a = pendingIntent == null ? null : pendingIntent.getStringExtra("action");
        if ("probe".equals(a) || "selftest".equals(a)) handleIntent();
    }

    @Override
    protected void onPause() {
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        if (pm != null && !pm.isInteractive()) stopLive();
        super.onPause();
    }

    /** Back closes what is open, the layer on top first, and leaves the app only when nothing is (issue #124). */
    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        boolean stitching = stitchSession != null && stitchSession.running();
        BackOrder.Target t = screen == null ? BackOrder.Target.LEAVE : BackOrder.first(screen.isScaleCardShown(),
                screen.isCalibrationPanelOpen(), screen.isSheetOpen(), stitching);
        Log.i(TAG, "back closes " + t);
        switch (t) {
            case SCALE_CARD:
                screen.hideScaleCard();
                break;
            case CALIBRATION_PANEL:
                screen.closeCalibrationPanel();
                break;
            case SHEET:
                screen.setSheetOpen(false);
                break;
            case STITCH:
                stitchSession.cancel("Back");
                break;
            default:
                super.onBackPressed();
        }
    }

    @Override
    protected void onStop() {
        if (stitchSession != null && stitchSession.running()) stitchSession.cancel("app left");
        stopLive();
        super.onStop();
    }

    private void startLive() {
        if (live) return;
        live = true;
        gyro.start((SensorManager) getSystemService(SENSOR_SERVICE));
        orientation.start();
        gravity.start((SensorManager) getSystemService(SENSOR_SERVICE));
        glView.onResume();
        watchDisplay(true);
        if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
        } else {
            maybeOpen();
        }
    }

    /**
     * While the activity is paused but not stopped (split screen, a dialog, another app opening over it), another
     * client can take the camera: the device is disconnected and the stream stops without a stop of this activity, so
     * startLive does nothing on the way back. A camera with no result for ActionTimeouts.STALE_FRAME_MS since it
     * opened is opened again here.
     */
    private void reopenIfLost() {
        long now = SystemClock.uptimeMillis();
        if (texture == null || !ActionTimeouts.lost(live, cameraReady, runningAction != null, now, lastFrameMs)) return;
        Log.i(TAG, "no camera result for " + (now - lastFrameMs) + " ms at resume; opening the camera again");
        cameraReady = false;
        maybeOpen();
    }

    /**
     * The camera was taken while this activity was in the background or not focused (CameraController.onLost): it is
     * opened again when the activity is resumed or, in multi-window, gets the top focus back. Not at once: the client
     * that took it has the higher priority until then, and taking it straight back would fail or take turns with it.
     */
    private void reopenAfterLoss(String when) {
        // an open already on its way (onStart's, just before this resume) ends in onOpened or onError
        if (!cameraLost || cameraOpening || !live || texture == null) return;
        Log.i(TAG, "camera lost (" + cameraLostWhy + "); opening it again at " + when);
        cameraReady = false;
        maybeOpen();
    }

    @Override
    public void onTopResumedActivityChanged(boolean top) {  // API 29; not called on earlier versions
        super.onTopResumedActivityChanged(top);
        if (top) reopenAfterLoss("top focus");
    }

    private void stopLive() {
        if (!live) return;
        live = false;
        cameraReady = false;
        watchDisplay(false);
        cam.close();
        cameraOpening = false;
        glView.onPause();
        gyro.stop();
        orientation.stop();
        gravity.stop();
    }

    @Override
    protected void onDestroy() {
        cam.shutdown();
        if (renderer != null) renderer.quit();  // its frame thread outlived the activity (issue #104)
        super.onDestroy();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        if (code == REQ_CAMERA && res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED) maybeOpen();
        else screen.setStatus("Camera permission is needed for the microscope.", false);
    }

    @Override
    public void onSurfaceTextureReady(SurfaceTexture st) {
        ui.post(() -> {
            texture = st;
            maybeOpen();
        });
    }

    private void maybeOpen() {
        if (texture == null || !live) return;
        if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) return;
        String prefer = pendingIntent != null ? pendingIntent.getStringExtra("camera") : null;
        // stream_size WxH: the single-stream set's size (a bridged camera accepts only its own size)
        String ss = pendingIntent != null ? pendingIntent.getStringExtra("stream_size") : null;
        cam.setStreamSize(ss == null ? null : CameraController.parseSize(ss));
        cameraOpening = true;
        cam.open(texture, prefer);
    }

    // ---------------------------------------------------------------- orientation

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        applyRotation();
    }

    /** A 180° turn (landscape to reverse landscape) changes no configuration; the display listener catches it. */
    private void watchDisplay(boolean on) {
        DisplayManager dm = (DisplayManager) getSystemService(DISPLAY_SERVICE);
        if (on && displayListener == null) {
            displayListener = new DisplayManager.DisplayListener() {
                @Override
                public void onDisplayAdded(int id) {
                }

                @Override
                public void onDisplayRemoved(int id) {
                }

                @Override
                public void onDisplayChanged(int id) {
                    applyRotation();
                }
            };
            dm.registerDisplayListener(displayListener, ui);
        } else if (!on && displayListener != null) {
            dm.unregisterDisplayListener(displayListener);
            displayListener = null;
        }
    }

    private int displayDegrees() {
        //noinspection deprecation
        switch (getWindowManager().getDefaultDisplay().getRotation()) {
            case Surface.ROTATION_90: return 90;
            case Surface.ROTATION_180: return 180;
            case Surface.ROTATION_270: return 270;
            default: return 0;
        }
    }

    /** Clockwise turn that makes the camera buffer upright on the display in its current rotation. */
    static int bufferRotation(int sensorOrientation, boolean front, int displayDeg) {
        return front ? (360 - (sensorOrientation + displayDeg) % 360) % 360
                : (sensorOrientation - displayDeg + 360) % 360;
    }

    /**
     * The turn the preview quad must still apply. Camera2 already sets the preview stream's buffer transform from
     * SENSOR_ORIENTATION (upright in the device's natural orientation), and SurfaceTexture.getTransformMatrix carries
     * it, so only the display rotation remains. Applying the full bufferRotation on top turned the picture twice (an
     * extra 90° on the glass; G-UX-11 world part).
     */
    static int textureTurn(int sensorOrientation, boolean front, int displayDeg) {
        return (bufferRotation(sensorOrientation, front, displayDeg)
                - bufferRotation(sensorOrientation, front, 0) + 360) % 360;
    }

    private void applyRotation() {
        int deg = displayDegrees();
        boolean land = getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE;
        screen.setLandscape(land);
        if (deg == displayRotation && cameraReady) return;
        displayRotation = deg;
        if (cam == null || cam.cameraId() == null || cam.previewSize() == null) return;
        CameraCharacteristics cc = cam.characteristics();
        Integer orient = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
        Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
        int so = orient == null ? 90 : orient;
        boolean front = facing != null && facing == CameraCharacteristics.LENS_FACING_FRONT;
        int rot = bufferRotation(so, front, deg);  // raw buffer (photo pixels) to the display
        int w = cam.previewSize().getWidth(), h = cam.previewSize().getHeight();
        renderer.setBufferGeometry(w, h, rot, textureTurn(so, front, deg));
        screen.setImageGeometry(w, h, rot);
    }

    // ---------------------------------------------------------------- CameraController.Listener (camera thread)

    @Override
    public void onOpened(CameraController c) {
        lastFrameMs = SystemClock.uptimeMillis();  // the stale clock starts at the open, not at the first result
        ui.post(() -> {
            if (!live) return;  // stopLive ran since the camera thread posted this: the camera is closing (issue #104)
            displayRotation = -1;
            cameraReady = true;
            applyRotation();
            cameraUnavailable = null;
            cameraOpening = false;
            cameraLost = false;  // only a reopen that worked: a failed one is tried again at the next resume
            if (lostStatusShown) {
                lostStatusShown = false;
                screen.setStatus(null, false);
            }
            configureControls();
            screen.setModeAvailable(Mode.SUPER_RES, SuperRes.available(cam));
            Log.i(TAG, "opened " + c);
            handleIntent();
        });
    }

    @Override
    public void onResult(TotalCaptureResult r) {
        long now = SystemClock.uptimeMillis();
        lastFrameMs = now;
        if (now - lastInfoMs < 200) return;
        lastInfoMs = now;
        ui.post(() -> updateInfo(r));
    }

    private long lastInfoMs;
    /** uptimeMillis of the camera's open or of its last capture result, whichever is later (camera thread). */
    private volatile long lastFrameMs;
    /** The camera's last error, for the report of an action that waited for it in vain. */
    private String lastCameraError;

    @Override
    public void onError(String message) {
        Log.e(TAG, message);
        ui.post(() -> {
            cameraOpening = false;
            screen.setStatus(message, false);
            lastCameraError = message;
            if (runningAction != null) failRun(message);
            if (message.startsWith("no camera") || message.startsWith("camera list")) {
                cameraReady = false;  // nothing streams: no action may start on this camera
                cameraUnavailable = message;
                handleIntent();  // a waiting camera action must still end with a report
            }
        });
    }

    @Override
    public void onLost(String why) {
        Log.w(TAG, "camera lost: " + why);
        ui.post(() -> {
            cameraReady = false;
            cameraOpening = false;
            cameraLost = true;
            cameraLostWhy = why;
            lastCameraError = "camera lost: " + why;  // for the report of an action that then waits in vain
            lostStatusShown = true;
            screen.setStatus(getString(R.string.camera_lost), false);
            if (runningAction != null) failRun("camera lost: " + why);
        });
    }

    /** Set by onLost, cleared when the camera has opened again (onOpened; UI thread). */
    private boolean cameraLost;
    private String cameraLostWhy;
    /** cam.open was called and neither onOpened, onError nor onLost has answered yet (UI thread). */
    private boolean cameraOpening;
    /** onLost's status is on screen; the next onOpened takes it down. */
    private boolean lostStatusShown;

    // ---------------------------------------------------------------- UI

    private void buildUi() {
        glView = new GLSurfaceView(this);
        glView.setEGLContextClientVersion(2);
        glView.setPreserveEGLContextOnPause(true);  // keeps the SurfaceTexture the camera draws into
        renderer = new PreviewRenderer(glView, this);
        glView.setRenderer(renderer);
        glView.setRenderMode(GLSurfaceView.RENDERMODE_WHEN_DIRTY);
        // A rotation or the dock resizes the view: size the GL surface for the new view, or it would be stretched.
        glView.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            if (r - l != or - ol || b - t != ob - ot) renderer.fitSurfaceSize();
        });
        screen = new MicroscopeScreen(this, this);
        screen.setPreview(glView);
        scaleBar = new ScaleBarView(this);
        screen.setScaleBar(scaleBar);
        level = new LevelView(this);
        screen.setCornerIndicator(level, 96);
        screen.setMeasureEngine(measure);
        screen.setCalibrationHost(calibrationHost);
        screen.setModeAvailable(Mode.STITCH, true);
        setContentView(screen);
        io.github.foadsf.holoscope.ui.SafeInsets.pad(screen);  // edge to edge on Android 15 (#122)
        screen.setLandscape(getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE);
        screen.setOrientationPin(orientation.pin());
        screen.setTurn(Math.max(orientation.turn(), 0));
        refreshButtons();
    }

    private void configureControls() {
        screen.setCameraCaps(cam.manualFocus(), cam.manualSensor(), cam.hasFlash(), cam.maxZoom() > 1.01f);
        // Surface mode: a focus stack needs manual focus and the core; without an analysis stream the run says so
        screen.setModeAvailable(Mode.SURFACE, cam.manualFocus() && Native.LOADED);
        // Stack: photos at set focus distances, merged natively (verified end to end on the phone, see
        // docs/evidence/STACK); a camera without manual focus or a build without the native library cannot stack.
        screen.setModeAvailable(Mode.STACK, cam.manualFocus() && Native.LOADED);
        screen.setRawAvailable(cam.supportsRaw() && NativeRaw.LOADED);
        refreshButtons();
    }

    private void refreshButtons() {
        if (cam == null) return;
        CameraController.Controls c = cam.controls;
        screen.setToggles(c.afAuto, c.aeAuto, c.torch, renderer.peaking, renderer.zebra);
    }

    private void setStatus(String s) {
        screen.setStatus(s, true);
    }

    private void refreshGallery() {
        new Thread(() -> {
            List<File> caps = GalleryActivity.userCaptures(outDir);  // the button shows the user's own, as the gallery does
            Bitmap thumb = caps.isEmpty() ? null : GalleryActivity.thumbnail(this, caps.get(0), 160);
            ui.post(() -> screen.setGallery(thumb, caps.size()));
        }, "thumb").start();
    }

    private static String focusText(float d) {
        if (d <= 0.01f) return "∞";
        return String.format(Locale.US, "%.0f mm", 1000 / d);
    }

    private static String exposureText(long e) {
        return e >= 1_000_000 ? String.format(Locale.US, "%.1f ms", e / 1e6) : String.format(Locale.US, "%d µs", e / 1000);
    }

    private static float logFraction(double v, double lo, double hi) {
        if (!(v > 0) || !(lo > 0) || hi <= lo) return Float.NaN;
        return (float) ((Math.log(v) - Math.log(lo)) / (Math.log(hi) - Math.log(lo)));
    }

    private void updateInfo(TotalCaptureResult r) {
        if (!cameraReady) return;
        Float fd = r.get(CaptureResult.LENS_FOCUS_DISTANCE);
        Long e = r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer iso = r.get(CaptureResult.SENSOR_SENSITIVITY);
        double[] gv = gravity.mean(PhotoSaver.GRAVITY_WINDOW_NS);
        Plane pl = livePlane(r, gv);
        int pw = cam.previewSize().getWidth(), ph = cam.previewSize().getHeight();
        measure.update(pl, pw, ph);
        // at the preview's own centre: with a zoom crop off the sensor's centre, pl.cx and pl.cy lie elsewhere
        // G-SCALE-0: live readout and bar in CALIBRATED, or in APPROX as a guide marked "≈"; nothing in UNKNOWN
        boolean known = pl != null && pl.scale.tier != ScaleGate.Tier.UNKNOWN;
        // G-UX-16: the tier and its reason, for the scale card's one line
        screen.setScaleState(pl == null ? ScaleHelp.State.UNKNOWN : pl.scale.tier == ScaleGate.Tier.CALIBRATED
                ? ScaleHelp.State.CALIBRATED : pl.scale.tier == ScaleGate.Tier.APPROX ? ScaleHelp.State.APPROX
                : ScaleHelp.State.UNKNOWN, pl == null ? "no preview frame yet" : pl.scale.reason);
        double[] um = known ? pl.umPerPx((pw - 1) / 2.0, (ph - 1) / 2.0) : new double[]{Double.NaN, Double.NaN};
        // the preview is shown turned by the buffer rotation: at 90 or 270 degrees the screen's x axis is the buffer's y
        ImageGeometry geo = screen.geometry();
        boolean turned = (geo != null ? geo.rotation : cam.sensorOrientation()) % 180 != 0;
        double umPerPreviewPx = turned ? um[1] : um[0];
        if (gv != null) {
            double[] s = screenGravity(gv, Math.max(0, displayRotation));
            double n = Math.sqrt(gv[0] * gv[0] + gv[1] * gv[1] + gv[2] * gv[2]);
            level.set(s[0] / n, s[1] / n, Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, Math.abs(gv[2]) / n)))));
        }
        String scale = "Scale unknown";
        if (!Double.isNaN(umPerPreviewPx)) {
            double k = cam.previewSize().getWidth() / (double) Math.max(1, cam.photoSize().getWidth());
            boolean cal = pl.calibratedScale();  // ≈ marks the APPROX tier's thin-lens guide
            scale = String.format(Locale.US, "%s%.1f × %.1f µm/px", cal ? "" : "≈ ", um[0] * k, um[1] * k);
        }
        String focus = null;
        // a distance in mm only where the scale holds; otherwise the lens setting alone (G-SCALE-0)
        if (fd != null) focus = fd <= 0.01f ? "Focus ∞" : known
                ? String.format(Locale.US, "%s · %.2f D", focusText(fd), fd) : String.format(Locale.US, "Focus %.2f D", fd);
        String exp = null;
        if (e != null) {
            exp = exposureText(e) + (iso != null ? " · ISO " + iso : "");
            if (cam.lastClipped() >= 0.005) exp += String.format(Locale.US, " · clip %.0f%%", 100 * cam.lastClipped());
        }
        screen.setReadouts(scale, focus, exp);
        screen.setShake(gyro.recentPeak(500_000_000L));
        float minD = cam.minFocusDiopters();
        if (fd != null && minD > 0) screen.showFocus(fd / minD, focusText(fd));
        Range<Long> er = cam.exposureRange();
        if (e != null && er != null)
            screen.showExposure(logFraction(e, er.getLower(), Math.min(er.getUpper(), MAX_SLIDER_EXPOSURE_NS)),
                    exposureText(e));
        Range<Integer> ir = cam.isoRange();
        if (iso != null && ir != null) screen.showIso(logFraction(iso, ir.getLower(), ir.getUpper()), "ISO " + iso);
        float mz = cam.maxZoom();
        screen.showZoom(mz > 1.01f ? logFraction(cam.controls.zoom, 1, mz) : 0f,
                String.format(Locale.US, "%.1f×", cam.controls.zoom));
        scaleBar.set(Double.isNaN(umPerPreviewPx) || geo == null ? Double.NaN : umPerPreviewPx / geo.scale(),
                !known || !pl.calibratedScale(),
                geo == null ? Float.NaN : Math.max(geo.width, geo.height));
    }

    /**
     * The accelerometer's reading (device axes: x right, y up in the natural orientation) in screen axes (x right, y
     * down) for a display turned by {@code displayDeg}; the level's bubble goes where it points (the high side).
     */
    static double[] screenGravity(double[] a, int displayDeg) {
        double ux, uy;  // screen axes, y up
        switch (((displayDeg % 360) + 360) % 360) {
            case 90: ux = -a[1]; uy = a[0]; break;
            case 180: ux = -a[0]; uy = -a[1]; break;
            case 270: ux = a[1]; uy = -a[0]; break;
            default: ux = a[0]; uy = a[1];
        }
        return new double[]{ux, -uy};
    }

    /** The object-plane model of the preview stream now: PhotoSaver.planeFor at the preview size. */
    private Plane livePlane(TotalCaptureResult r, double[] g) {
        try {
            Plane pl = PhotoSaver.planeFor(cam, r, cam.previewSize().getWidth(), cam.previewSize().getHeight(), g,
                    calibration);
            return Double.isNaN(pl.f) ? null : pl;
        } catch (Exception e) {
            return null;
        }
    }

    // ---------------------------------------------------------------- MicroscopeScreen.Listener

    /** True only while onShutter runs: begin() marks the run a press starts as the user's ("source"). */
    private boolean shutterRun;

    @Override
    public void onShutter(Mode mode) {
        shutterRun = true;
        try {
            shoot(mode);
        } finally {
            shutterRun = false;
        }
    }

    private void shoot(Mode mode) {
        if (runningAction != null && cancellable) {  // a running Stack or Surface: the shutter cancels it (#124)
            requestCancel();
            return;
        }
        if (!cameraReady) {
            setStatus(cameraUnavailable != null ? cameraUnavailable : "camera not ready");
            return;
        }
        if (mode == Mode.STITCH && stitchSession != null && stitchSession.running()) {
            stitchSession.shutter();  // during a run: the next tile now
            return;
        }
        if (runningAction != null || preShotSearch) {
            setStatus(getString(R.string.busy));
            return;
        }
        // Never shoot a microscope shot at autofocus's value (it locks on the background): unless the user set the
        // focus by hand, find it first over the lens's whole range.
        if (!focusByHand && cam.manualFocus() && (mode == Mode.STACK || mode == Mode.SUPER_RES
                || (mode == Mode.PHOTO && screen.photoFormat() != PhotoFormat.PHOTO))) {
            searchThenShoot(mode);
            return;
        }
        shootNow(mode);
    }

    /** True from a focus drag, or autofocus switched off: shots keep that focus. Otherwise they search first. */
    private boolean focusByHand;
    /** A shot's focus search is running (its run has not begun yet). */
    private boolean preShotSearch;
    /** The search that set a shot's focus, for that run's report ("focus_search"); begin() takes it. */
    private JSONObject pendingSearch;

    /** The reference search, then the shot at its peak; no peak refuses the shot and says how to focus by hand. */
    private void searchThenShoot(Mode mode) {
        preShotSearch = true;
        screen.focusSearching();
        setStatus(getString(R.string.finding_focus));
        referenceSearch((peak, steps, scores, cSteps, cScores, atEnd) -> ui.post(() -> {
            preShotSearch = false;
            screen.focusLocked(!Double.isNaN(peak));
            refreshButtons();
            if (Double.isNaN(peak)) {
                setStatus(getString(R.string.no_focus_peak));
                return;
            }
            try {
                pendingSearch = searchJson(peak, steps, scores, cSteps, cScores, atEnd, cam.lastSearchDropped());
            } catch (JSONException ignored) {
            }
            if (!cameraReady || runningAction != null) {
                pendingSearch = null;
                return;
            }
            shutterRun = true;  // the press's run begins now, after its search
            try {
                shootNow(mode);
            } finally {
                shutterRun = false;
            }
        }));
    }

    private void shootNow(Mode mode) {
        if (mode == Mode.SUPER_RES) {
            capture.run("super_res", newRunId(), null);  // SuperRes: a RAW burst merged onto a 2x grid
            return;
        }
        if (mode == Mode.SURFACE) {
            SurfaceMode.start(capture.host(), newRunId(), (status, runId, heightPng, message) -> {
                setStatus(message);
                refreshGallery();
                android.app.KeyguardManager km = (android.app.KeyguardManager) getSystemService(KEYGUARD_SERVICE);
                boolean locked = km != null && km.isKeyguardLocked();
                if (SurfaceMode.opensResult(heightPng != null, locked))
                    startActivity(new Intent(this, SurfaceActivity.class).putExtra("run", runId));
                else if (heightPng != null)  // the run's own message first, then where its map is
                    setStatus((message == null || message.isEmpty() ? "" : message + " ") + getString(R.string.surface_saved_locked));
            });
            return;
        }
        if (mode == Mode.STACK) {
            startStack(newRunId());
            return;
        }
        if (mode == Mode.PHOTO && screen.photoFormat() != PhotoFormat.PHOTO) {
            startRawShot(newRunId(), screen.photoFormat());
            return;
        }
        if (mode == Mode.STITCH) {
            Intent armed = stitchArmed;  // an intent's "stitch" with arm=true sets this press's parameters
            stitchArmed = null;
            if (armed != null) shutterRun = false;  // an intent set this run up: automated
            stitchSession = StitchSession.start(stitchHost, newRunId(), armed);
            return;
        }
        boolean search = mode == Mode.PHOTO && cam.manualFocus() && !focusByHand;
        if (search) screen.focusSearching();
        startPhoto(newRunId(), null, search);
    }

    /**
     * Photo mode's shutter with RAW or HDR chosen in the settings: the capture engine's raw_burst (#7) with
     * PhotoFormat's settings at the held auto exposure and current focus; it saves the merged DNG and its rendered
     * preview (photo_&lt;run&gt;_raw.png or _hdr.png), which the gallery shows. Progress goes to the status line.
     */
    private void startRawShot(String runId, int format) {
        Intent it = new Intent();
        String[] kv = PhotoFormat.extras(format);
        for (int i = 0; i + 1 < kv.length; i += 2) it.putExtra(kv[i], kv[i + 1]);
        // the light as the user has it: raw_burst's own default is off
        it.putExtra("torch", String.valueOf(cam.controls.torch));
        it.putExtra("sharpen", String.valueOf(screen.sharpen()));
        capture.run("raw_burst", runId, it);
    }

    /**
     * Stack mode's shutter: photos over the stack span around the current focus (StackPlan, the sheet's slices and
     * range), merged into one all-in-focus photo (StackShot, core topo_dff), saved like a photo and shown in the gallery.
     */
    private void startStack(String runId) {
        if (!cam.manualFocus() || !Native.LOADED) {
            setStatus(getString(R.string.stack_no_focus));
            return;
        }
        float centre = cam.controls.focusDiopters;
        if (cam.controls.afAuto) {  // AF on: centre on where AF has put the lens
            TotalCaptureResult lr = cam.lastResult();
            Float fd = lr == null ? null : lr.get(CaptureResult.LENS_FOCUS_DISTANCE);
            centre = fd == null ? Float.NaN : fd;
        }
        float[] plan = StackPlan.focusDistances(centre, screen.stackSlices(), screen.stackSpanD(),
                cam.minFocusDiopters());
        if (plan == null) {
            setStatus(getString(R.string.stack_no_focus));
            return;
        }
        begin(runId, "stack");
        report.param("stack_centre_d", centre).param("stack_span_d", screen.stackSpanD());
        new StackShot(new StackShot.Host() {
            @Override
            public CameraController cam() {
                return cam;
            }

            @Override
            public Report report() {
                return Report.of(report, runId);
            }

            @Override
            public void save(CameraController.Photo p) throws Exception {
                CameraManager cm = (CameraManager) getSystemService(CAMERA_SERVICE);
                JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
                Report r = Report.of(report, runId);  // read once: the UI thread may end the run meanwhile
                PhotoSaver.save(cam, p, outDir, runId, dev, new JSONObject(r.params.toString()), r, gravity,
                        calibration);
            }

            @Override
            public void progress(int done, int total, boolean merging) {
                ui.post(() -> {
                    if (!isRunning(runId)) return;
                    screen.setStatus(merging ? getString(R.string.stack_merging, total)
                            : getString(R.string.stack_progress, done + 1, total), false);
                    screen.setProgress(merging ? Float.NaN : done / (float) total);  // the merge's length is unknown
                });
            }

            @Override
            public void end(String status, String warning) {
                ui.post(() -> {
                    if (!isRunning(runId)) return;
                    if (warning != null) report.warn(warning);
                    setStatus("cancelled".equals(status) ? getString(R.string.stack_cancelled)
                            : warning == null ? getString(R.string.stack_saved) : warning);
                    finishRun(status);
                });
            }

            @Override
            public boolean running() {
                return isRunning(runId);
            }

            @Override
            public RunGate gate() {
                return gateOf(runId);
            }
        }, plan).start();
    }

    @Override
    public void onModeChanged(Mode mode) {
        Log.i(TAG, "mode " + mode);
        if (mode != Mode.STITCH && stitchSession != null && stitchSession.running()) stitchSession.cancel("mode changed");
    }

    @Override
    public void onFocusFraction(float f) {
        focusByHand = true;
        cam.controls.afAuto = false;
        cam.controls.focusDiopters = cam.minFocusDiopters() * f;
        refreshButtons();
        cam.applyControls();
    }

    /** One fine step from the focus in use (the lens's own when AF is on), so a calibrated setting can be hit. */
    @Override
    public void onFocusNudge(int sign) {
        float from = cam.controls.focusDiopters;
        if (cam.controls.afAuto) {
            TotalCaptureResult lr = cam.lastResult();
            Float fd = lr == null ? null : lr.get(CaptureResult.LENS_FOCUS_DISTANCE);
            if (fd != null) from = fd;
        }
        focusByHand = true;
        cam.controls.afAuto = false;
        cam.controls.focusDiopters = FocusNudge.next(from, sign, cam.minFocusDiopters());
        Log.i(TAG, String.format(Locale.US, "focus nudge %+d: %.3f -> %.3f D", sign, from, cam.controls.focusDiopters));
        refreshButtons();
        cam.applyControls();
    }

    @Override
    public void onExposureFraction(float f) {
        Range<Long> er = cam.exposureRange();
        if (er == null) return;
        cam.controls.aeAuto = false;
        double lo = Math.log(er.getLower()), hi = Math.log(Math.min(er.getUpper(), MAX_SLIDER_EXPOSURE_NS));
        cam.controls.exposureNs = (long) Math.exp(lo + (hi - lo) * f);
        refreshButtons();
        cam.applyControls();
    }

    @Override
    public void onIsoFraction(float f) {
        Range<Integer> ir = cam.isoRange();
        if (ir == null) return;
        cam.controls.aeAuto = false;
        double lo = Math.log(ir.getLower()), hi = Math.log(ir.getUpper());
        cam.controls.iso = (int) Math.round(Math.exp(lo + (hi - lo) * f));
        refreshButtons();
        cam.applyControls();
    }

    @Override
    public void onZoomFraction(float f) {
        cam.controls.zoom = (float) Math.exp(Math.log(cam.maxZoom()) * f);
        cam.applyControls();
    }

    @Override
    public void onToggleAf() {
        cam.controls.afAuto = !cam.controls.afAuto;
        focusByHand = !cam.controls.afAuto;  // switching AF off keeps the lens where the user locked it
        if (!cam.controls.afAuto) {
            TotalCaptureResult lr = cam.lastResult();
            Float fd = lr == null ? null : lr.get(CaptureResult.LENS_FOCUS_DISTANCE);
            if (fd != null) cam.controls.focusDiopters = fd;
            Haptics.focusLock(screen.hapticView());  // manual focus locks the lens where it is
        }
        refreshButtons();
        cam.applyControls();
    }

    @Override
    public void onToggleAe() {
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
    }

    @Override
    public void onToggleLight() {
        cam.controls.torch = !cam.controls.torch;
        refreshButtons();
        cam.applyControls();
    }

    @Override
    public void onTogglePeaking() {
        renderer.peaking = !renderer.peaking;
        refreshButtons();
    }

    @Override
    public void onToggleZebra() {
        renderer.zebra = !renderer.zebra;
        refreshButtons();
    }

    @Override
    public void onFindFocus() {
        // A shot's pre-search is running: a second search would take over its callback and leave the shutter busy (#86).
        if (!cameraReady || runningAction != null || preShotSearch) {
            setStatus(getString(R.string.busy));
            return;
        }
        screen.focusSearching();
        runFocusSearch(null);
    }

    @Override
    public void onTapFocus(float bx, float by) {
        if (!cameraReady || !cam.manualFocus()) return;  // continuous AF (or fixed focus) needs no tap
        if (runningAction != null || preShotSearch) {  // as onFindFocus: the window of a running search stays put
            setStatus(getString(R.string.busy));
            return;
        }
        // The search scores the tapped box (#113), and later searches and shots keep it until the next tap.
        cam.setFocusRegion(bx, by, CameraController.DEFAULT_FOCUS_REGION[2]);
        onFindFocus();
    }

    @Override
    public void onPinchZoom(float s) {
        float mz = cam.maxZoom();
        if (mz <= 1.01f) return;
        float z0 = cam.controls.zoom, z = Math.max(1f, Math.min(mz, z0 * s));
        if (z == z0) return;
        if ((z == 1f || z == mz) && z0 != z) Haptics.tick(screen.hapticView());
        cam.controls.zoom = z;
        cam.applyControls();
    }

    @Override
    public void onDragFocus(float df) {
        float minD = cam.minFocusDiopters();
        if (!cameraReady || !cam.manualFocus() || minD <= 0) return;
        if (cam.controls.afAuto) {
            TotalCaptureResult lr = cam.lastResult();
            Float fd = lr == null ? null : lr.get(CaptureResult.LENS_FOCUS_DISTANCE);
            if (fd != null) cam.controls.focusDiopters = fd;
            cam.controls.afAuto = false;
            refreshButtons();
        }
        float d0 = cam.controls.focusDiopters, d = Math.max(0f, Math.min(minD, d0 + df * minD));
        if ((d == 0f || d == minD) && d0 != d) Haptics.tick(screen.hapticView());
        cam.controls.focusDiopters = d;
        focusByHand = true;  // the next shot keeps this focus instead of searching over it (issue #88)
        screen.showFocus(d / minD, focusText(d));
        cam.applyControls();
    }

    @Override
    public void onDoubleTapZoom() {
        float mz = cam.maxZoom();
        if (mz <= 1.01f) return;
        cam.controls.zoom = cam.controls.zoom > 1.5f ? 1f : Math.min(2f, mz);
        cam.applyControls();
    }

    @Override
    public void onCycleOrientation() {
        screen.setOrientationPin(orientation.cyclePin());
    }

    @Override
    public void onOpenGallery() {
        startActivity(new Intent(this, GalleryActivity.class));
    }

    // ---------------------------------------------------------------- actions

    static String newRunId() {
        return new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date());
    }

    /**
     * An intent-supplied run id, safe to use as a file name (AN-1): run ids are concatenated verbatim into
     * report_&lt;run&gt;.json, photo_&lt;run&gt;.png and the other run files, and MainActivity is exported, so an id
     * with "/" or ".." would write outside the app's output folder. Anything outside [A-Za-z0-9_-] (or longer than
     * 64 chars) is ignored and a fresh id generated instead. Pure; unit-tested.
     */
    static String sanitiseRunId(String supplied) {
        if (supplied != null && supplied.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,63}")) return supplied;
        return newRunId();
    }

    /** The first back camera in the controller's ranking (CameraChooser), not in platform list order (AN-4): the
     * first back camera in getCameraIdList() order need not be the one that took a photo, the #180 pattern. */
    public static String rankedFirstBackCamera(CameraManager cm) {
        try {
            for (CameraChooser.Lens l : CameraChooser.rank(DeviceInfo.lenses(cm))) if (l.back) return l.id;
        } catch (android.hardware.camera2.CameraAccessException e) {
            // no ranked camera: the caller falls back to the default turn
        }
        return null;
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
        String runId = sanitiseRunId(it.getStringExtra("run_id"));  // AN-1: an intent id is never a file name as-is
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
                runProbe(runId, it);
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
            case "stitch":
                runStitchIntent(runId, it);
                break;
            default:
                if (capture.run(action, runId, it)) break;  // capture-engine actions (CaptureActions)
                Report r = new Report(runId, action).status("failed").warn("unknown action");
                writeReport(r, runId);
        }
    }

    // Capture engine (hs-capture): headless actions raw_burst, noise_cal, ... reach the camera and the report here.
    private final CaptureActions capture = new CaptureActions(new CaptureActions.Host() {
        @Override
        public CameraController cam() {
            return cam;
        }

        @Override
        public File outDir() {
            return outDir;
        }

        @Override
        public void begin(String runId, String action) {
            MainActivity.this.begin(runId, action);
        }

        @Override
        public Report report(String runId) {
            return Report.of(report, runId);
        }

        @Override
        public void finishRun(String runId, String status) {
            if (isRunning(runId)) MainActivity.this.finishRun(status);  // a late call of an ended run: ignored
        }

        @Override
        public void setStatus(String s) {
            MainActivity.this.setStatus(s);
        }

        @Override
        public void progress(String s) {
            ui.post(() -> screen.setStatus(s, false));
        }

        @Override
        public void ui(Runnable r) {
            ui.post(r);
        }

        @Override
        public RunGate gate(String runId) {
            return gateOf(runId);
        }

        @Override
        public void fraction(String runId, float f) {
            ui.post(() -> {
                if (isRunning(runId)) screen.setProgress(f);
            });
        }
    });

    /** runId's gate while it runs; once it has ended, a fresh one that nobody cancels (the old behaviour). */
    private RunGate gateOf(String runId) {
        RunGate g = runGate;
        return isRunning(runId) && g != null ? g : new RunGate();
    }

    /** The current run's report; volatile because workers read it through Report.of while the UI thread ends runs. */
    private volatile Report report;
    private String reportRun;

    // Stitch mode: the run in progress, and the parameters an intent armed for the next shutter press
    private StitchSession stitchSession;
    private Intent stitchArmed;

    private final StitchSession.Host stitchHost = new StitchSession.Host() {
        @Override
        public CameraController cam() {
            return cam;
        }

        @Override
        public File outDir() {
            return outDir;
        }

        @Override
        public void begin(String runId, String action) {
            MainActivity.this.begin(runId, action);
        }

        @Override
        public Report report(String runId) {
            return Report.of(report, runId);
        }

        @Override
        public void finishRun(String runId, String status) {
            if (isRunning(runId)) MainActivity.this.finishRun(status);  // a late call of an ended run: ignored
        }

        @Override
        public void setStatus(String s) {
            MainActivity.this.setStatus(s);
        }

        @Override
        public void ui(Runnable r) {
            ui.post(r);
        }

        @Override
        public void uiDelayed(Runnable r, long ms) {
            ui.postDelayed(r, ms);
        }

        @Override
        public void show(io.github.foadsf.holoscope.ui.StitchOverlay.State s) {
            screen.setStitchState(s);
        }

        @Override
        public boolean isRunning(String runId) {
            return MainActivity.this.isRunning(runId);
        }
    };

    /**
     * The "stitch" intent: with arm=true it selects Stitch mode and sets the next shutter press's parameters (cols,
     * rows, overlap, drive, zoom, timeout_s); otherwise it runs a session now with them.
     */
    private void runStitchIntent(String runId, Intent it) {
        if (CaptureActions.bool(it, "arm", false)) {
            stitchArmed = it;
            screen.selectMode(Mode.STITCH);
            begin(runId, "stitch");
            report.param("arm", true).param("drive", it.getStringExtra("drive") == null ? StitchSession.DRIVE_HAND
                    : it.getStringExtra("drive"));
            setStatus("Stitch armed: press the shutter");
            finishRun("ok");
            return;
        }
        screen.selectMode(Mode.STITCH);
        stitchSession = StitchSession.start(stitchHost, runId, it);
    }

    /**
     * Cancels the running Stack or Surface (issue #124). Its worker stops at its next slice, restores the camera's
     * controls and ends the run "cancelled" with nothing written but the report; once it writes its files, too late.
     */
    private void requestCancel() {
        RunGate g = runGate;
        if (g != null && g.cancel()) {
            if (report != null) report.warn("cancelled by the user");
            Log.i(TAG, "cancel requested: " + runningAction + " " + reportRun);
            screen.setStatus(getString(R.string.cancelling), false);
        } else {
            setStatus(getString(R.string.cancel_too_late));
        }
    }

    /** The running run's cancel/commit gate, and whether the shutter may cancel it (Stack and Surface). */
    private RunGate runGate;
    private boolean cancellable;

    private void begin(String runId, String action) {
        runningAction = action;
        runGate = new RunGate();
        cancellable = "stack".equals(action) || "surface".equals(action);
        screen.setCancellable(cancellable);
        // The shutter spins while a capture or focus search runs (not during a live bench, which measures the UI).
        screen.setBusy("photo".equals(action) || "focus_search".equals(action) || "surface".equals(action)
                || "stack".equals(action) || "raw_burst".equals(action)
                || "super_res".equals(action));
        report = new Report(runId, action);
        if (shutterRun) report.source(Report.SOURCE_USER);  // a shutter press; intents stay "automated"
        if (pendingSearch != null) {  // the search that set this shot's focus
            report.put("focus_search", pendingSearch);
            pendingSearch = null;
        }
        reportRun = runId;
        try {
            report.put("camera", cameraJson());
        } catch (JSONException ignored) {
        }
        // A photo or focus search waits on camera callbacks that a dead camera may never send: bound it.
        if (ActionTimeouts.boundedWhileRunning(action)) {
            ui.postDelayed(() -> {
                if (ActionTimeouts.running(isRunning(runId)) != ActionTimeouts.Tick.FAIL) return;
                String w = action + ": no result within " + ActionTimeouts.CAMERA_ACTION_MS / 1000 + " s";
                failRun(lastCameraError == null ? w : w + "; camera: " + lastCameraError);
            }, ActionTimeouts.CAMERA_ACTION_MS);
        }
    }

    /** The run started with this id is the one still running (a late callback of an ended run finds false). */
    private boolean isRunning(String runId) {
        return runningAction != null && runId.equals(reportRun);
    }

    private JSONObject cameraJson() throws JSONException {
        JSONObject j = new JSONObject();
        if (cam != null && cam.cameraId() != null) {
            j.put("id", cam.cameraId()).put("preview", CameraController.describe(cam.previewSize()))
                    .put("photo", CameraController.describe(cam.photoSize())).put("photo_jpeg", cam.photoIsJpeg())
                    .put("config_level", cam.configLevel()).put("notes", new JSONArray(cam.notes()))
                    .put("choice", cam.choice());
        }
        return j;
    }

    private void finishRun(String status) {
        if (report == null) return;
        report.status(status);
        writeReport(report, reportRun);
        boolean photo = "photo".equals(runningAction) || "stack".equals(runningAction)
                || "raw_burst".equals(runningAction) || "stitch".equals(runningAction)
                || "super_res".equals(runningAction);
        report = null;
        runningAction = null;
        runGate = null;
        cancellable = false;
        screen.setCancellable(false);
        if (stitchSession == null || !stitchSession.running()) screen.setProgress(Float.NaN);
        screen.setBusy(false);
        if (photo) refreshGallery();
        handleIntent();
    }

    private void failRun(String why) {
        if (report != null) report.warn(why);
        finishRun("failed");
        // A stitch session still tracking would keep the camera's crop and take tiles for the ended run (issue #85).
        if (stitchSession != null && stitchSession.running()) stitchSession.cancel(why);
    }

    private void writeReport(Report r, String runId) {
        try {
            r.write(outDir, runId);
            Log.i(TAG, "report_" + runId + ".json written");
        } catch (Exception e) {
            Log.e(TAG, "report", e);
        }
    }

    // --es measured "ID=UM[,ID=UM]" --es measured_evidence PATH stores the measured table (G-CAM-4) before ranking;
    // --es measured clear empties it. The opened camera follows the table from the next camera open.
    private void runProbe(String runId, Intent it) {
        begin(runId, "probe");
        try {
            CameraManager cm = (CameraManager) getSystemService(CAMERA_SERVICE);
            JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
            String name = "device_" + runId + ".json";
            Report.writeAtomic(new File(outDir, name), dev.toString(1).getBytes("UTF-8"));
            report.file("device", name);
            List<CameraChooser.Lens> lenses = DeviceInfo.lenses(cm);
            String spec = it == null ? null : it.getStringExtra("measured");
            if (spec != null) {
                String evidence = it.getStringExtra("measured_evidence");
                report.param("measured", spec).param("measured_evidence", evidence == null ? JSONObject.NULL : evidence);
                if ("clear".equals(spec.trim())) {
                    CameraController.clearMeasured(this);
                } else {
                    if (evidence == null || evidence.trim().isEmpty())
                        throw new IllegalArgumentException("measured needs measured_evidence");
                    CameraController.storeMeasured(this, lenses, CameraChooser.parseMeasured(spec), evidence.trim());
                }
            }
            java.util.Map<String, CameraChooser.Measured> table = CameraController.measuredTable(this, lenses);
            JSONArray order = new JSONArray();
            for (CameraChooser.Lens l : CameraChooser.rank(lenses, table)) {
                double v = CameraChooser.objectPixelUm(l, table);
                CameraChooser.Measured m = CameraChooser.measuredFor(l, table);
                order.put(new JSONObject().put("id", l.id).put("tier", l.tier())
                        .put("closest_object_pixel_um", Double.isInfinite(l.closestObjectPixelUm()) ? JSONObject.NULL
                                : l.closestObjectPixelUm())
                        .put("object_pixel_um", Double.isInfinite(v) ? JSONObject.NULL : v)
                        .put("source", CameraChooser.source(l, table))
                        .put("evidence", m == null ? JSONObject.NULL : m.evidence));
            }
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
                if (!isRunning(runId)) return;  // ended meanwhile (camera lost or error): report is gone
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
        startPhoto(runId, it, false);
    }

    /** uiSearch: a shutter tap in Photo mode searches focus first (an intent says so with focus_search). */
    private void startPhoto(String runId, Intent it, boolean uiSearch) {
        if (runningAction != null && it == null) {
            setStatus(getString(R.string.busy));
            return;
        }
        begin(runId, "photo");
        CameraController.Controls c = cam.controls;
        applyIntentControls(it);
        report.param("focus_d", c.afAuto ? -1 : c.focusDiopters).param("af_auto", c.afAuto)
                .param("exposure_us", c.aeAuto ? -1 : c.exposureNs / 1000).param("iso", c.aeAuto ? -1 : c.iso)
                .param("torch", c.torch).param("zoom", c.zoom).param("flicker_hz", c.flickerHz);
        boolean search = it != null ? it.getBooleanExtra("focus_search", false) : uiSearch;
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

    /** Runs on the save thread after the photo is written, with the plane model recorded in it. */
    interface AfterSave {
        void run(CameraController.Photo p, Plane plane) throws Exception;
    }

    private void startPhotoNow(String runId, Intent it, boolean search, AfterSave after) {
        Runnable shoot = () -> {
            if (!isRunning(runId)) return;  // this run already ended (timed out, or failed on a camera error)
            final long t0 = SystemClock.elapsedRealtimeNanos();
            setStatus("capturing…");
            cam.takePhoto(new CameraController.PhotoCallback() {
                @Override
                public void onPhoto(CameraController.Photo p) {
                    new Thread(() -> {
                        try {
                            CameraManager cm = (CameraManager) getSystemService(CAMERA_SERVICE);
                            JSONObject dev = DeviceInfo.device(cm, cam.cameraId());
                            final Report rep = Report.of(report, runId);  // one read: the run may end meanwhile
                            JSONObject params = new JSONObject(rep.params.toString());
                            rep.timing("capture_ms", (SystemClock.elapsedRealtimeNanos() - t0) / 1e6);
                            Plane pl = PhotoSaver.save(cam, p, outDir, runId, dev, params, rep, gravity,
                                    calibration);
                            if (after != null) after.run(p, pl);
                            ui.post(() -> {
                                setStatus("saved photo_" + runId + ".png");
                                if (isRunning(runId)) finishRun("ok");
                            });
                        } catch (Exception e) {
                            Log.e(TAG, "photo save", e);
                            ui.post(() -> {
                                if (isRunning(runId)) failRun("save: " + e);
                            });
                        }
                    }, "photo-save").start();
                }

                @Override
                public void onFailed(String reason) {
                    ui.post(() -> {
                        if (isRunning(runId)) failRun("photo: " + reason);
                    });
                }
            });
        };
        if (search) {
            runFocusSearchThen(shoot, it == null);
        } else {
            ui.postDelayed(shoot, it != null ? 800 : 0);  // intent: let the new controls settle
        }
    }

    /**
     * calibrate: --ez reset true clears this camera's calibration; --ef f_px F [--ei width W] [--ef k1 --ef k2] stores
     * a lens fitted on the host (holoscope.calib.fit_camera or fit_pose); --ef nx --ef ny --ef nz with --ef gx --ef gy
     * --ef gz stores the plane normal fitted from a calibration photo's image and the gravity that photo recorded
     * (holoscope.calib.fit_pose); --ef height_mm H --ef focus_d D stores a host-fitted plane distance at focus D;
     * --ef length_mm L --ef x0 --ef y0 --ef x1 --ef y1 takes a photo with the usual controls and stores the plane
     * distance that makes the photo's segment (x0, y0)-(x1, y1) measure L at its focus setting; --es segments
     * "u0,v0,u1,v1,L;..." [--ez dry_run true] with --ef focus_d D is the in-app calibration (G-SCALE-4) on the live
     * preview, ends normalised over its buffer as Measure gives them (inAppCalibrate).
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
            if (it.hasExtra("nz")) {
                if (!it.hasExtra("gz")) throw new IllegalArgumentException("a plane normal needs its gravity gx gy gz");
                double[] n = {num(it, "nx", 0), num(it, "ny", 0), num(it, "nz", 0)};
                double[] g = {num(it, "gx", 0), num(it, "gy", 0), num(it, "gz", 0)};
                calibration.setPose(id, n, g, runId);
                report.param("normal", new org.json.JSONArray().put(n[0]).put(n[1]).put(n[2]))
                        .param("gravity_ref", new org.json.JSONArray().put(g[0]).put(g[1]).put(g[2]));
            }
            double hmm = num(it, "height_mm", -1);
            if (hmm > 0) {
                double fd = num(it, "focus_d", -1);
                if (fd < 0) throw new IllegalArgumentException("height_mm needs the focus setting focus_d it applies at");
                calibration.addHeight(id, fd, hmm, runId);
                report.param("height_mm", hmm).param("focus_d", fd);
            }
            String segs = it.getStringExtra("segments");
            if (segs != null) {  // G-SCALE-4 from the intent: "u0,v0,u1,v1,L;..." on the live preview, as Measure drags
                boolean dry = it.getBooleanExtra("dry_run", false);
                report.param("segments", segs).param("dry_run", dry);
                applyIntentControls(it);
                double want = num(it, "focus_d", -1);
                awaitLiveFocus(want, SystemClock.elapsedRealtime() + 5000, () -> {
                    if (!isRunning(runId)) return;  // this run already ended (failed on a camera error meanwhile)
                    try {
                        String[] parts = segs.split(";");
                        float[][] s = new float[parts.length][];
                        double[] lengths = new double[parts.length];
                        for (int i = 0; i < parts.length; i++) {
                            String[] v = parts[i].trim().split(",");
                            if (v.length != 5) throw new IllegalArgumentException("segment " + (i + 1) + ": u0,v0,u1,v1,L");
                            s[i] = new float[]{Float.parseFloat(v[0]), Float.parseFloat(v[1]), Float.parseFloat(v[2]),
                                    Float.parseFloat(v[3])};
                            lengths[i] = Double.parseDouble(v[4]);
                        }
                        InAppCalibration.Result r = inAppCalibrate(runId, s, lengths, null, dry);
                        report.put("calibration", calibration.get(id).put("camera", id));
                        if (r.accepted) finishRun("ok");
                        else {
                            report.warn("in-app calibration refused: " + r.reason);
                            finishRun("failed");
                        }
                    } catch (Exception e) {
                        failRun("calibrate: " + e);
                    }
                });
                return;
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

    /**
     * G-SCALE-4: evaluates drags on the live preview (ends normalised over the preview buffer, as Measure gives them)
     * with their entered lengths and, unless dryRun or refused, stores the plane distance at this focus setting with
     * the gravity now, so G-SCALE-3 can tell when the phone has tilted since. Reports the numbers under "in_app".
     * For the Measure UI as well as the calibrate intent.
     */
    InAppCalibration.Result inAppCalibrate(String runId, float[][] segments, double[] lengthsMm, double[] focusesD,
            boolean dryRun)
            throws JSONException {
        java.util.List<InAppCalibration.Drag> drags = new java.util.ArrayList<>();
        for (int i = 0; i < segments.length; i++) {
            InAppCalibration.Drag d = measure.drag(segments[i][0], segments[i][1], segments[i][2], segments[i][3],
                    lengthsMm[i]);
            if (d == null) throw new IllegalStateException("no live preview frame");
            drags.add(d);
        }
        // The panel's drags are judged at the focus each was added at (issue #127); a scripted run's at the frame's.
        drags = InAppCalibration.atFocus(drags, focusesD);
        Plane pl = measure.latestPlane();
        double atD = focusesD == null || drags.isEmpty() ? (pl == null ? Double.NaN : pl.focusD) : drags.get(0).focusD;
        double thin = pl == null || !(atD > 0) ? Double.NaN : 1000.0 / atD * pl.down[2];
        if (focusesD != null) Log.i(TAG, String.format(Locale.US, "calibrate drags at focus %s D; frame focus %.3f D",
                java.util.Arrays.toString(focusesD), pl == null ? Double.NaN : pl.focusD));
        InAppCalibration.Result r = InAppCalibration.evaluate(drags, !cam.controls.afAuto, thin);
        org.json.JSONArray hs = new org.json.JSONArray(), px = new org.json.JSONArray();
        for (int i = 0; i < drags.size(); i++) {
            if (i < r.heights.length) hs.put(r.heights[i]);
            px.put(drags.get(i).px);
        }
        JSONObject j = new JSONObject().put("accepted", r.accepted).put("dry_run", dryRun)
                .put("reason", r.reason == null ? JSONObject.NULL : r.reason)
                .put("height_mm", Plane.json(r.heightMm)).put("spread", Plane.json(r.spread))
                .put("focus_d", Plane.json(r.focusD)).put("thin_height_mm", Plane.json(thin))
                .put("heights_mm", hs).put("segment_px", px).put("drags", drags.size()).put("saved", false);
        // G-SCALE-4: the plane model the drags were measured on; the height applies only on it
        String planeFrom = pl != null && pl.fromImage ? "image" : "gravity";
        j.put("plane_from", planeFrom);
        if (r.accepted && !dryRun) {
            if (pl == null || pl.gravityDown == null)
                throw new IllegalStateException("no gravity: an in-app calibration stores the gravity it was made at");
            org.json.JSONArray g = new org.json.JSONArray().put(pl.gravityDown[0]).put(pl.gravityDown[1])
                    .put(pl.gravityDown[2]);
            calibration.addHeight(cam.cameraId(), r.focusD, r.heightMm, runId, new JSONObject()
                    .put("gravity_ref", g).put("source", "in_app").put("drags", drags.size()).put("spread", r.spread)
                    .put("plane_from", planeFrom));
            j.put("saved", true).put("gravity_ref", g);
        }
        report.put("in_app", j);
        return r;
    }

    /**
     * G-UX-18: Measure mode's calibration panel. The size hint uses the calibration's own threshold, and every check
     * runs inAppCalibrate in a run of its own, so it leaves a report like a shutter photo; the panel shows the outcome
     * in the calibration's words.
     */
    private final io.github.foadsf.holoscope.ui.CalibrationHost calibrationHost =
            new io.github.foadsf.holoscope.ui.CalibrationHost() {
                @Override
                public double segmentPx(float x0, float y0, float x1, float y1) {
                    InAppCalibration.Drag d = measure.drag(x0, y0, x1, y1, 1.0);
                    return d == null ? Double.NaN : d.px;
                }

                @Override
                public double focusD() {
                    Plane pl = measure.latestPlane();
                    return pl == null ? Double.NaN : pl.focusD;
                }

                @Override
                public boolean longEnough(double px) {
                    return px >= InAppCalibration.MIN_SEGMENT_PX;
                }

                @Override
                public Outcome calibrate(float[][] segments, double[] lengthsMm, double[] focusesD, boolean save) {
                    if (runningAction != null) return new Outcome(false, getString(R.string.busy));
                    String runId = newRunId();
                    begin(runId, "calibrate");
                    try {
                        report.source(Report.SOURCE_USER).param("source", "measure_ui").param("dry_run", !save);
                        InAppCalibration.Result r = inAppCalibrate(runId, segments, lengthsMm, focusesD, !save);
                        String id = cam.cameraId();
                        if (id != null) report.put("calibration", calibration.get(id).put("camera", id));
                        String text = calibrationText(r, save);
                        if (r.accepted) {
                            finishRun("ok");
                        } else {
                            report.warn("in-app calibration refused: " + r.reason);
                            finishRun("failed");
                        }
                        return new Outcome(r.accepted, text);
                    } catch (Exception e) {
                        failRun("calibrate: " + e.getMessage());
                        return new Outcome(false, "Not calibrated: " + e.getMessage());
                    }
                }
            };

    /** The panel's line for an in-app calibration result: accepted (checked or saved), or the refusal's own reason. */
    static String calibrationText(InAppCalibration.Result r, boolean saved) {
        if (!r.accepted) return "Not calibrated: " + r.reason;
        if (saved) return String.format(Locale.US, "Saved: plane distance %.2f mm at %.2f D. Lengths at this focus "
                + "are now calibrated.", r.heightMm, r.focusD);
        return String.format(Locale.US, "Check passed: plane distance %.2f mm at %.2f D; the drags agree within "
                + "%.2f %%. Save stores it for this focus.", r.heightMm, r.focusD, 100 * r.spread);
    }

    /** Runs next once a preview frame at focus wantD (any when < 0) has a plane model, or at the deadline anyway. */
    private void awaitLiveFocus(double wantD, long deadlineMs, Runnable next) {
        Plane pl = measure.latestPlane();
        boolean ready = pl != null && (wantD < 0 || Calibration.focusMatches(pl.focusD, wantD));
        if (ready || SystemClock.elapsedRealtime() > deadlineMs) {
            ui.postDelayed(next, ready ? 300 : 0);  // a few more frames at the settled focus
            return;
        }
        ui.postDelayed(() -> awaitLiveFocus(wantD, deadlineMs, next), 100);
    }

    /** The steps and scores of a focus search, and of its coarse pass. */
    interface ReferenceSearchDone {
        void run(double peak, float[] steps, double[] scores, float[] coarseSteps, double[] coarseScores,
                 boolean atRangeEnd);
    }

    /** The last search's peak (diopters), where the next search starts; NaN before the first. */
    private double lastGoodFocusD = Double.NaN;
    /** The last search's pass ("local" or "full") and its duration, for the report. */
    private String lastSearchPass = "full";
    private double lastSearchMs;

    /**
     * The focus search a shot uses (from #62's G-SCALE-0 (d) fix, made quick): from the last good focus, LOCAL_STEPS
     * across ±LOCAL_HALF_RANGE_D around it; a peak inside them is the answer. Otherwise (no last focus, or the peak is
     * at an end) the full search: COARSE_STEPS over the lens's own range [0, minFocus], then FINE_STEPS across
     * ±FINE_HALF_RANGE_D around the best coarse step. A sample counts only from a frame whose own result shows the lens
     * STATIONARY at the step (one per step, no fixed waits), and a best sample at an end of a pass is no peak.
     */
    private void referenceSearch(ReferenceSearchDone done) {
        final float hi = cam.minFocusDiopters();
        final long t0 = SystemClock.elapsedRealtimeNanos();
        ReferenceSearchDone timed = (p, s, v, cs, cv, end) -> {
            lastSearchMs = (SystemClock.elapsedRealtimeNanos() - t0) / 1e6;
            if (!Double.isNaN(p)) lastGoodFocusD = p;
            done.run(p, s, v, cs, cv, end);
        };
        if (!Double.isNaN(lastGoodFocusD)) {
            float[] r = FocusSearch.localRange(lastGoodFocusD, hi);
            cam.focusSearch(r[0], r[1], FocusSearch.LOCAL_STEPS, FocusSearch.LOCAL_FLAT_RATIO, false, (lp, ls, lv) -> {
                if (!Double.isNaN(lp)) {
                    lastSearchPass = "local";
                    timed.run(lp, ls, lv, null, null, false);
                } else {
                    fullSearch(hi, timed);
                }
            });
        } else {
            fullSearch(hi, timed);
        }
    }

    private void fullSearch(float hi, ReferenceSearchDone done) {
        lastSearchPass = "full";
        cam.focusSearch(0, hi, FocusSearch.COARSE_STEPS, FocusSearch.FLAT_RATIO, false, (cp, cs, cv) -> {
            if (cs.length == 0) {
                done.run(cp, cs, cv, cs, cv, false);
                return;
            }
            float[] r = FocusSearch.fineRange(FocusSearch.bestStep(cs, cv), hi);
            cam.focusSearch(r[0], r[1], FocusSearch.FINE_STEPS, FocusSearch.FLAT_RATIO, false, (fp, fs, fv) -> done.run(fp, fs, fv, cs, cv,
                    FocusSearch.atRangeEnd(fs, fv, r[0], r[1], hi)));
        });
    }
    private JSONObject searchJson(double peak, float[] steps, double[] scores, float[] cSteps, double[] cScores,
                                         boolean atRangeEnd, int dropped) throws JSONException {
        JSONArray s = new JSONArray(), v = new JSONArray(), cs = new JSONArray(), cv = new JSONArray();
        for (int i = 0; i < steps.length; i++) {
            s.put(steps[i]);
            v.put(scores[i]);
        }
        JSONObject o = new JSONObject().put("peak_diopters", Double.isNaN(peak) ? JSONObject.NULL : peak)
                .put("steps", s).put("scores", v).put("dropped_steps", dropped).put("at_range_end", atRangeEnd);
        o.put("pass", lastSearchPass).put("elapsed_ms", lastSearchMs);
        if (cSteps != null) {
            for (int i = 0; i < cSteps.length; i++) {
                cs.put(cSteps[i]);
                cv.put(cScores[i]);
            }
            o.put("coarse_steps", cs).put("coarse_scores", cv);
        }
        return o;
    }

    /** A photo's focus search, then next; from the UI shutter (refuse), no peak fails the run instead of shooting. */
    private void runFocusSearchThen(Runnable next, boolean refuse) {
        referenceSearch((peak, steps, scores, cSteps, cScores, atEnd) -> ui.post(() -> {
            if (report != null) {
                try {
                    report.put("focus_search", searchJson(peak, steps, scores, cSteps, cScores, atEnd,
                            cam.lastSearchDropped()));
                } catch (JSONException ignored) {
                }
                if (atEnd) report.warn("best focus at the end of the lens's range: no focus peak");
                if (steps.length == 0) report.warn((cam.manualFocus() ? "no analysis stream" : "fixed-focus camera")
                        + ": no focus search; photo at the current focus");
                else if (Double.isNaN(peak) && !refuse) report.warn("no focus peak found; photo at the current focus");
            }
            refreshButtons();
            screen.focusLocked(!Double.isNaN(peak));
            if (refuse && steps.length > 0 && Double.isNaN(peak)) {
                setStatus(getString(R.string.no_focus_peak));
                if (report != null) failRun("no focus peak found: set the focus by hand");
                return;
            }
            ui.post(next);  // no fixed wait: the search parked the lens at the peak and waited for it
        }));
    }

    private void runFocusSearch(Intent it) {
        boolean fromIntent = it != null;
        String runId = sanitiseRunId(fromIntent ? it.getStringExtra("run_id") : null);  // AN-1
        if (runningAction != null) return;
        begin(runId, "focus_search");
        if (!fromIntent) report.source(Report.SOURCE_USER);
        float hi = fromIntent ? (float) num(it, "hi", cam.minFocusDiopters()) : cam.minFocusDiopters();
        float lo = fromIntent ? (float) num(it, "lo", Math.max(0, hi - 4f)) : Math.max(0, hi - 4f);
        int n = fromIntent ? (int) num(it, "n", 21) : 21;
        if (fromIntent) {  // the window (G-SCALE-2 prerequisite 1): given, or the centre box
            float[] d = CameraController.DEFAULT_FOCUS_REGION;
            if (it.hasExtra("roi_x") || it.hasExtra("roi_y") || it.hasExtra("roi_size"))
                cam.setFocusRegion((float) num(it, "roi_x", d[0]), (float) num(it, "roi_y", d[1]),
                        (float) num(it, "roi_size", d[2]));
            else cam.clearFocusRegion();
        }
        float[] roi = cam.focusRegion();
        report.param("lo", lo).param("hi", hi).param("n", n).param("roi_x", roi[0]).param("roi_y", roi[1])
                .param("roi_size", roi[2]);
        setStatus("searching focus…");
        final long t0 = SystemClock.elapsedRealtimeNanos();
        cam.focusSearch(lo, hi, n, (peak, steps, scores) -> ui.post(() -> {
            if (!isRunning(runId)) return;  // this run already ended (timed out, or failed on a camera error)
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
            screen.focusLocked(!Double.isNaN(peak));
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
                if (!isRunning(runId)) return;  // ended meanwhile (camera lost or error): report is gone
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
