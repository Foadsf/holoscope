package io.github.foadsf.holoscope;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.graphics.SurfaceTexture;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CameraMetadata;
import android.hardware.camera2.CaptureFailure;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.camera2.params.BlackLevelPattern;
import android.hardware.camera2.params.RggbChannelVector;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Log;
import android.util.Range;
import android.util.Size;
import android.view.Surface;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * Camera2 control for the live view and single captures. Picks a camera with CameraChooser, verifies it live (a
 * camera whose characteristics lie may refuse to stream or report no exposure; then the next one is tried), and
 * configures the richest stream set the device accepts:
 * <ol>
 *     <li>preview + 640×480 YUV analysis + full-resolution YUV (FULL devices),</li>
 *     <li>preview + 640×480 YUV analysis + full-resolution JPEG (LIMITED / LEGACY),</li>
 *     <li>preview + JPEG,</li>
 *     <li>one YUV stream and no preview (a camera that configures only one stream, such as a bridged camera that
 *     delivers two cameras' crops side by side in each frame); its size is setStreamSize's, or the largest YUV size up
 *     to 2 MP. The analysis callbacks and record get its frames at full size; photo is not available.</li>
 * </ol>
 * The last set draws nothing on the screen, so a camera picked by rank that reaches only it is not the live view while
 * another lens is left to try (useSingleStream): it is remembered as failed and the next lens opens. A camera asked for
 * by id (the "camera" extra) keeps the single stream.
 * All Camera2 work runs on one handler thread.
 */
final class CameraController {
    private static final String TAG = "holoscope.cam";

    /** Live control state; written by the UI, applied by applyControls(). */
    static final class Controls {
        volatile boolean afAuto = true;
        volatile float focusDiopters = 0;
        volatile boolean aeAuto = true;
        /** Holds auto exposure and white balance where they are (Stitch mode, so tiles match). */
        volatile boolean aeLock, awbLock;
        volatile long exposureNs = 10_000_000;
        volatile int iso = 100;
        volatile boolean torch;
        volatile float zoom = 1f;
        /**
         * Where the zoomed crop sits, from −1 to 1 of its free margin on each side (0: centred). Stitch mode's crop
         * drive moves it to bring the view to each tile without anything moving on the bench.
         */
        volatile float panX, panY;
        volatile boolean ois;
        volatile int flickerHz = 50;   // 0: off; manual exposures ≥ one flicker period are rounded to a multiple
        volatile float evComp;         // AE compensation in EV (auto exposure only)
        volatile int ledPeriod;        // LED interleave (FlashPlan): one lit frame in ledPeriod, 0 = off; manual exposure
        volatile boolean linearTonemap;  // TONEMAP_MODE_CONTRAST_CURVE through (0,0) and (1,1) where offered
    }

    interface Listener {
        void onOpened(CameraController c);

        void onResult(TotalCaptureResult r);

        void onError(String message);

        /**
         * The open camera was taken by another client, or went away while it opened. The controller has closed it and
         * opens nothing by itself; {@link #open} opens it again. Called on the camera thread.
         */
        void onLost(String why);
    }

    interface PhotoCallback {
        void onPhoto(Photo p);

        void onFailed(String reason);
    }

    interface FocusSearchCallback {
        void onDone(double peakDiopters, float[] steps, double[] scores);
    }

    /** One still frame: NV21 pixels (YUV path) or JPEG bytes, its capture result and its header. */
    static final class Photo {
        byte[] nv21;
        byte[] jpeg;
        int width, height;
        FrameHeader header;
        TotalCaptureResult result;
        long shutterNs, imageNs;
    }

    final Controls controls = new Controls();
    private final Context ctx;
    private final CameraManager cm;
    private final Listener listener;
    private final HandlerThread thread = new HandlerThread("camera");
    /** Focus and exposure statistics of the analysis frames run here, not on the camera thread (36 ms per frame). */
    private final HandlerThread analysisThread = new HandlerThread("analysis");
    private final Handler analysisHandler;
    private final Object analysisLock = new Object();
    final Handler handler;
    private final GyroRing gyro;

    private SurfaceTexture previewTexture;
    private Surface previewSurface;
    private CameraDevice device;
    private CameraCaptureSession session;
    private ImageReader analysisReader, photoReader;
    private CameraCharacteristics chars;
    private String cameraId;
    private Size previewSize, photoSize;
    private boolean photoJpeg;
    private int configLevel = -1;
    private List<CameraChooser.Lens> ranked = new ArrayList<>();
    private java.util.Map<String, CameraChooser.Measured> measured = new java.util.HashMap<>();
    private int lensIndex;
    /** Appended on the camera thread (fallbacks, RAW timeouts), read on the UI thread (report "camera.notes"): a
     * plain ArrayList could throw ConcurrentModificationException or return a torn snapshot (AN-10). */
    private final List<String> notes = new java.util.concurrent.CopyOnWriteArrayList<>();
    private int verifiedResults;
    private int gen;
    private boolean verified;
    private volatile TotalCaptureResult lastResult;
    private volatile double lastFocusScore = -1, lastMeanLuma = -1, lastClipped = -1;
    private volatile int analysisFrames;

    private PhotoCallback pendingPhoto;
    private Photo pendingFrame;

    // RAW mode (capture engine): the session is preview + analysis + full-size RAW16 instead of the full-size YUV.
    private boolean rawMode;
    private ImageReader rawReader;
    private Runnable afterConfigure;
    private RawBurstRun burstRun;
    private Runnable primeCheck;

    private FocusSearchCallback searchCb;
    private float[] searchSteps;
    /** Focus search: the contrast of each tile of a TILES x TILES grid over the whole frame, per step (auto-range). */
    static final int TILES = 4;
    private volatile boolean searching;
    private volatile double[] lastTileScores;
    private volatile double[][] lastSearchTiles;
    private int searchIdx, searchSamples, searchDropped;
    private long searchStepT0, searchRequestSeq;
    private double searchScoreSum, searchFocusSum, searchOffset;
    private final java.util.ArrayList<Float> searchX = new java.util.ArrayList<>();
    private final java.util.ArrayList<Double> searchY = new java.util.ArrayList<>();
    /** Per kept step, its mean tile contrasts (TILES x TILES), in step with searchX. */
    private final java.util.ArrayList<double[]> searchT = new java.util.ArrayList<>();
    private double[] searchTileSum;
    /** The latest analysed frame's sensor timestamp (camera thread). */
    private long lastFocusTs = -1;

    // The recent capture results, by sensor timestamp, so that a scored frame is judged by its own result
    // (G-SCALE-0 (d)). Written and read on the camera thread.
    private static final int RING = 64;
    private final long[] ringTs = new long[RING], ringSeq = new long[RING];
    private final float[] ringFocus = new float[RING];
    private final int[] ringLensState = new int[RING];
    private int ringNext;
    private long resultSeq;

    private void rememberResult(TotalCaptureResult res) {
        Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
        if (ts == null) return;
        Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        Integer ls = res.get(CaptureResult.LENS_STATE);
        int i = ringNext;
        ringTs[i] = ts;
        ringSeq[i] = ++resultSeq;
        ringFocus[i] = fd == null ? Float.NaN : fd;
        ringLensState[i] = ls == null ? -1 : ls;
        ringNext = (i + 1) % RING;
    }

    /** The ring index of the result with this sensor timestamp, or -1. */
    private int resultIndex(long ts) {
        for (int i = 0; i < RING; i++) if (ringSeq[i] > 0 && ringTs[i] == ts) return i;
        return -1;
    }

    CameraController(Context ctx, Listener listener, GyroRing gyro) {
        this.ctx = ctx.getApplicationContext();
        this.cm = (CameraManager) ctx.getSystemService(Context.CAMERA_SERVICE);
        this.listener = listener;
        this.gyro = gyro;
        thread.start();
        handler = new Handler(thread.getLooper());
        analysisThread.start();
        analysisHandler = new Handler(analysisThread.getLooper());
    }

    String cameraId() {
        return cameraId;
    }

    Context context() {
        return ctx;
    }

    CameraCharacteristics characteristics() {
        return chars;
    }

    Size previewSize() {
        return previewSize;
    }

    int sensorOrientation() {
        Integer o = chars == null ? null : chars.get(CameraCharacteristics.SENSOR_ORIENTATION);
        return o == null ? 90 : o;
    }

    boolean backFacing() {
        Integer f = chars == null ? null : chars.get(CameraCharacteristics.LENS_FACING);
        return f == null || f != CameraCharacteristics.LENS_FACING_FRONT;
    }

    Size photoSize() {
        return photoSize;
    }

    boolean photoIsJpeg() {
        return photoJpeg;
    }

    int configLevel() {
        return configLevel;
    }

    List<String> notes() {
        return new ArrayList<>(notes);
    }

    /**
     * Where the opened camera's place in the ranking came from (report "camera.choice", docs/gates/CAPTURE.md G-CAM-4):
     * source "measured" (the probe's table, with its evidence path) or "characteristics", the object pixel used, and
     * its rank in the order the controller tries (after cameras that failed before were moved last).
     */
    org.json.JSONObject choice() throws org.json.JSONException {
        org.json.JSONObject j = new org.json.JSONObject();
        for (CameraChooser.Lens l : ranked) {
            if (!l.id.equals(cameraId)) continue;
            CameraChooser.Measured m = CameraChooser.measuredFor(l, measured);
            double v = CameraChooser.objectPixelUm(l, measured);
            j.put("source", CameraChooser.source(l, measured))
                    .put("object_pixel_um", Double.isInfinite(v) ? org.json.JSONObject.NULL : v)
                    .put("evidence", m == null ? org.json.JSONObject.NULL : m.evidence)
                    .put("rank", ranked.indexOf(l));
        }
        return j;
    }

    private static final String MEASURED_KEY = "measured_";

    /** The probe's measured table for these lenses: entries whose characteristics still match the stored ones. */
    static java.util.Map<String, CameraChooser.Measured> measuredTable(Context ctx, List<CameraChooser.Lens> lenses) {
        android.content.SharedPreferences sp = ctx.getSharedPreferences("cameras", Context.MODE_PRIVATE);
        java.util.Map<String, CameraChooser.Measured> out = new java.util.HashMap<>();
        for (CameraChooser.Lens l : lenses) {
            String v = sp.getString(MEASURED_KEY + l.id, null);
            if (v == null) continue;
            String[] p = v.split("\\|", 3);  // fingerprint | µm | evidence
            if (p.length < 3 || !p[0].equals(CameraChooser.fingerprint(l))) continue;
            try {
                out.put(l.id, new CameraChooser.Measured(Double.parseDouble(p[1]), p[2]));
            } catch (NumberFormatException ignored) {
                // a corrupt entry is no measurement
            }
        }
        return out;
    }

    /**
     * Replaces the measured table with um (id -> µm) and its evidence path. Every id must be one of these lenses;
     * otherwise nothing is stored and IllegalArgumentException names the unknown id.
     */
    static void storeMeasured(Context ctx, List<CameraChooser.Lens> lenses, java.util.Map<String, Double> um,
                              String evidence) {
        java.util.Map<String, CameraChooser.Lens> byId = new java.util.HashMap<>();
        for (CameraChooser.Lens l : lenses) byId.put(l.id, l);
        for (String id : um.keySet())
            if (!byId.containsKey(id)) throw new IllegalArgumentException("no camera " + id);
        android.content.SharedPreferences sp = ctx.getSharedPreferences("cameras", Context.MODE_PRIVATE);
        android.content.SharedPreferences.Editor e = sp.edit();
        for (String k : sp.getAll().keySet()) if (k.startsWith(MEASURED_KEY)) e.remove(k);
        String ev = evidence == null ? "" : evidence.replace('|', '/');
        for (java.util.Map.Entry<String, Double> m : um.entrySet())
            e.putString(MEASURED_KEY + m.getKey(), CameraChooser.fingerprint(byId.get(m.getKey())) + "|" + m.getValue()
                    + "|" + ev);
        e.commit();
    }

    static void clearMeasured(Context ctx) {
        storeMeasured(ctx, new ArrayList<CameraChooser.Lens>(), new java.util.HashMap<String, Double>(), null);
    }

    TotalCaptureResult lastResult() {
        return lastResult;
    }

    /** The last focus search's tile contrasts, [step][tile] (TILES x TILES, row-major); null before one. */
    double[][] lastSearchTiles() {
        return lastSearchTiles;
    }

    double lastFocusScore() {
        return lastFocusScore;
    }

    double lastMeanLuma() {
        return lastMeanLuma;
    }

    double lastClipped() {
        return lastClipped;
    }

    int analysisFrames() {
        return analysisFrames;
    }

    boolean manualSensor() {
        int[] caps = chars == null ? null : chars.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);
        return DeviceInfo.has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR);
    }

    boolean manualFocus() {
        Float minF = chars == null ? null : chars.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        return minF != null && minF > 0 && manualSensor();
    }

    float minFocusDiopters() {
        Float minF = chars == null ? null : chars.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
        return minF == null ? 0 : minF;
    }

    boolean hasFlash() {
        Boolean f = chars == null ? null : chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
        return f != null && f;
    }

    /** CONTROL_ZOOM_RATIO_RANGE (API 30+); null before API 30 or when the camera has none. */
    Range<Float> zoomRatioRange() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R || chars == null) return null;
        return chars.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE);
    }

    private boolean zoomByRatioLogged;

    /** Zoom by CONTROL_ZOOM_RATIO: from API 30, on a camera whose ratio range goes past 1, and only with no pan. */
    static boolean zoomByRatio(int sdk, Float ratioUpper, float panX, float panY) {
        return sdk >= 30 && ratioUpper != null && ratioUpper > 1f && panX == 0f && panY == 0f;
    }

    /**
     * A crop the HAL reports with a zoom ratio, {left, top, width, height} in the zoomed field's coordinates (the
     * whole activeW x activeH array standing for the centred 1/ratio of the sensor), as the sensor crop it is.
     */
    static int[] sensorCrop(int[] crop, float ratio, int activeW, int activeH) {
        if (!(ratio > 0f) || ratio == 1f) return crop.clone();
        float cx = activeW / 2f, cy = activeH / 2f;
        int l = Math.round(cx + (crop[0] - cx) / ratio), t = Math.round(cy + (crop[1] - cy) / ratio);
        int r = Math.round(cx + (crop[0] + crop[2] - cx) / ratio), bo = Math.round(cy + (crop[1] + crop[3] - cy) / ratio);
        return new int[]{l, t, r - l, bo - t};
    }

    float maxZoom() {
        Float z = chars == null ? null : chars.get(CameraCharacteristics.SCALER_AVAILABLE_MAX_DIGITAL_ZOOM);
        return z == null ? 1f : Math.max(1f, z);
    }

    Range<Long> exposureRange() {
        return chars == null ? null : chars.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);
    }

    Range<Integer> isoRange() {
        return chars == null ? null : chars.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);
    }

    /** Opens the best camera (or preferId when given and present) with the preview drawn into texture. */
    void open(SurfaceTexture texture, String preferId) {
        handler.post(() -> {
            final int g = ++gen;  // any callback of an earlier open() is now stale and ignored
            inUseRetries = 0;
            closeDevice();
            if (previewSurface != null && previewTexture != texture) {
                previewSurface.release();
                previewSurface = null;
            }
            previewTexture = texture;
            notes.clear();
            try {
                List<CameraChooser.Lens> lenses = DeviceInfo.lenses(cm);
                measured = measuredTable(ctx, lenses);
                ranked = demoteFailed(CameraChooser.rank(lenses, measured));
            } catch (CameraAccessException | RuntimeException e) {
                listener.onError("camera list: " + e.getMessage());
                return;
            }
            if (ranked.isEmpty()) {
                listener.onError("no camera");
                return;
            }
            lensIndex = 0;
            requestedId = null;
            if (preferId != null)
                for (int i = 0; i < ranked.size(); i++)
                    if (ranked.get(i).id.equals(preferId)) {
                        lensIndex = i;
                        requestedId = preferId;
                    }
            openLens(g);
        });
    }

    /** Lenses that refused to stream on an earlier run (same characteristics) go last; they are still tried. */
    private List<CameraChooser.Lens> demoteFailed(List<CameraChooser.Lens> in) {
        android.content.SharedPreferences sp = ctx.getSharedPreferences("cameras", Context.MODE_PRIVATE);
        List<CameraChooser.Lens> good = new ArrayList<>(), bad = new ArrayList<>();
        for (CameraChooser.Lens l : in) {
            String why = sp.getString("failed_" + l.id, null);
            if (why != null && why.startsWith(fingerprint(l) + "|")) {
                bad.add(l);
                notes.add("camera " + l.id + " tried last: failed before (" + why.substring(why.indexOf('|') + 1) + ")");
            } else {
                good.add(l);
            }
        }
        good.addAll(bad);
        return good;
    }

    private static String fingerprint(CameraChooser.Lens l) {
        return CameraChooser.fingerprint(l);
    }

    private void remember(String id, String why) {
        for (CameraChooser.Lens l : ranked) {
            if (!l.id.equals(id)) continue;
            android.content.SharedPreferences.Editor e = ctx.getSharedPreferences("cameras", Context.MODE_PRIVATE).edit();
            if (why == null) e.remove("failed_" + id);
            else e.putString("failed_" + id, fingerprint(l) + "|" + why);
            e.apply();
        }
    }

    // Devices requested from the camera service and not yet reported closed (onClosed). An open waits until this is
    // zero: every intent pauses and resumes the activity, and on API 21 an openCamera overlapping the previous device's
    // close fails with ERROR_CAMERA_IN_USE and takes the camera service down for the rest of the run.
    private int liveDevices;
    private int waitingGen = -1;
    private int inUseRetries;
    static final long CLOSE_WAIT_MS = 3000;
    static final int IN_USE_RETRIES = 3;

    private void openLens(final int g) {
        if (g != gen) return;
        closeDevice();
        if (liveDevices > 0) {
            waitingGen = g;  // onClosed resumes it; the timeout bounds the wait if a close is never reported
            handler.postDelayed(() -> {
                if (waitingGen == g) {
                    waitingGen = -1;
                    Log.w(TAG, "camera close not reported in " + CLOSE_WAIT_MS + " ms; opening anyway");
                    openLensNow(g);
                }
            }, CLOSE_WAIT_MS);
            return;
        }
        openLensNow(g);
    }

    private void deviceClosed() {
        if (liveDevices > 0) liveDevices--;
        if (liveDevices == 0 && waitingGen >= 0) {
            int g = waitingGen;
            waitingGen = -1;
            openLensNow(g);
        }
    }

    @SuppressLint("MissingPermission")
    private void openLensNow(final int g) {
        if (g != gen) return;
        if (lensIndex >= ranked.size()) {
            listener.onError("no camera could stream: " + notes);
            return;
        }
        cameraId = ranked.get(lensIndex).id;
        try {
            chars = cm.getCameraCharacteristics(cameraId);
            chooseSizes();
            liveDevices++;
            cm.openCamera(cameraId, new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice d) {
                    if (g != gen) {
                        d.close();
                        return;
                    }
                    inUseRetries = 0;
                    device = d;
                    configure(0, g);
                }

                @Override
                public void onDisconnected(CameraDevice d) {
                    boolean opened = device == d;
                    d.close();
                    if (opened) device = null;
                    onDeviceEvent(disconnectEvent(g == gen, opened), "camera " + cameraId + " disconnected", g);
                }

                @Override
                public void onError(CameraDevice d, int error) {
                    boolean opened = device == d;
                    d.close();
                    if (opened) device = null;
                    onDeviceEvent(errorEvent(g == gen, opened, error, inUseRetries),
                            "camera " + cameraId + " error " + error, g);
                }

                @Override
                public void onClosed(CameraDevice d) {
                    deviceClosed();
                }
            }, handler);
        } catch (CameraAccessException | RuntimeException e) {
            deviceClosed();
            fallback("camera " + cameraId + ": " + e.getMessage(), g, false);
        }
    }

    /** What a camera device's state callback leads to. */
    enum DeviceEvent { IGNORE, RETRY, FALLBACK, LOST }

    /**
     * onDisconnected: the device of an open that is still current ({@code currentGen}), opened or not. Another client
     * took the camera (the camera service logs EVICT), or the device went away while it opened (onOpened is then
     * skipped). Either way it is lost, not a lens that cannot stream: the listener is told and decides when to reopen.
     */
    static DeviceEvent disconnectEvent(boolean currentGen, boolean opened) {
        return currentGen ? DeviceEvent.LOST : DeviceEvent.IGNORE;
    }

    /**
     * onError, {@code retries} in-use retries so far: in use is retried, then the next lens is tried; any other error
     * tries the next lens. The same whether or not the device had opened: an error is not a taken camera (another
     * client takes it through onDisconnected), and the API 21 legacy shim reports the camera service dying under an
     * open device as error 1 (in use), which a retry answers at once where a wait for the next resume would not.
     */
    static DeviceEvent errorEvent(boolean currentGen, boolean opened, int error, int retries) {
        if (!currentGen) return DeviceEvent.IGNORE;
        boolean busy = error == CameraDevice.StateCallback.ERROR_CAMERA_IN_USE
                || error == CameraDevice.StateCallback.ERROR_MAX_CAMERAS_IN_USE;
        return busy && retries < IN_USE_RETRIES ? DeviceEvent.RETRY : DeviceEvent.FALLBACK;
    }

    private void onDeviceEvent(DeviceEvent e, String why, int g) {
        switch (e) {
            case RETRY:
                long wait = 250L << inUseRetries++;
                Log.w(TAG, why + " (in use); retry in " + wait + " ms");
                handler.postDelayed(() -> openLens(g), wait);
                break;
            case FALLBACK:
                fallback(why, g, false);
                break;
            case LOST:
                lost(why);
                break;
            default:
                break;
        }
    }

    /** The camera was taken: close what is left, end a waiting still or burst, and tell the listener. */
    private void lost(String why) {
        Log.w(TAG, why + "; camera lost");
        notes.add(why);
        gen++;  // callbacks of this open are stale from here; the listener's next open() starts afresh
        closeDevice();
        resetRawMode();
        abandonSearch();
        failPhoto("camera lost: " + why);
        listener.onLost(why);
    }

    private void fallback(String why, int g, boolean rememberIt) {
        if (g != gen) return;
        Log.w(TAG, why);
        notes.add(why);
        if (rememberIt) remember(cameraId, why);
        lensIndex++;
        openLens(g);
    }

    private void chooseSizes() {
        StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        Size[] prev = map == null ? null : map.getOutputSizes(SurfaceTexture.class);
        Size[] yuv = map == null ? null : map.getOutputSizes(ImageFormat.YUV_420_888);
        Size[] jpg = map == null ? null : map.getOutputSizes(ImageFormat.JPEG);
        Size arr = chars.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        double aspect = arr != null ? arr.getWidth() / (double) arr.getHeight() : 4.0 / 3.0;
        previewSize = pick(prev, aspect, 1920 * 1440);
        photoSize = pick(yuv, aspect, Integer.MAX_VALUE);
        Size jpeg = pick(jpg, aspect, Integer.MAX_VALUE);
        if (photoSize == null) photoSize = jpeg;
        if (previewSize == null) previewSize = new Size(640, 480);
    }

    /** Largest size with the sensor's aspect (±2 %) not above maxPixels; else the largest not above it. */
    /** "1440x1080" -> Size, null when unreadable. */
    static Size parseSize(String s) {
        int[] wh = parseWxH(s);
        return wh == null ? null : new Size(wh[0], wh[1]);
    }

    /** "1440x1080" -> {1440, 1080}, null when unreadable or not positive. */
    static int[] parseWxH(String s) {
        String[] p = s.trim().toLowerCase(java.util.Locale.US).split("x");
        if (p.length != 2) return null;
        try {
            int w = Integer.parseInt(p[0].trim()), h = Integer.parseInt(p[1].trim());
            return w > 0 && h > 0 ? new int[]{w, h} : null;
        } catch (NumberFormatException e) {
            return null;
        }
    }

    static Size pick(Size[] sizes, double aspect, long maxPixels) {
        if (sizes == null) return null;
        Size best = null, any = null;
        for (Size s : sizes) {
            long px = (long) s.getWidth() * s.getHeight();
            if (px > maxPixels) continue;
            if (any == null || px > (long) any.getWidth() * any.getHeight()) any = s;
            if (Math.abs(s.getWidth() / (double) s.getHeight() - aspect) / aspect > 0.02) continue;
            if (best == null || px > (long) best.getWidth() * best.getHeight()) best = s;
        }
        return best != null ? best : any;
    }

    /** Stream set 3: true while the session has the single YUV stream only (no preview surface). */
    private boolean singleStream;
    /** Capture results and analysis images since the session was configured (for the verification message). */
    private volatile int resultsSeen, imagesSeen, resultsNoTs, resultsNoExp;
    private volatile Size streamSizeHint;

    /** Size of stream set 3's single YUV stream (null: the largest YUV size up to 2 MP). Takes effect at the next open. */
    void setStreamSize(Size s) {
        streamSizeHint = s;
    }

    boolean singleStream() {
        return singleStream;
    }

    /** The camera id the current open() was asked for and found among the lenses; null when it picks by rank. */
    private String requestedId;

    /**
     * Whether a camera that accepts only the single-stream set (no preview: the live view stays black) is used: yes
     * when it was asked for by id, or when no lens after it is left to try; otherwise the next lens is opened.
     */
    static boolean useSingleStream(boolean requested, int lensIndex, int lensCount) {
        return requested || lensIndex + 1 >= lensCount;
    }

    private void addPreview(CaptureRequest.Builder b) {
        if (!singleStream && previewSurface != null) b.addTarget(previewSurface);
    }

    private void configureSingle(StreamConfigurationMap map, final int g) {
        Size[] sizes = map == null ? null : map.getOutputSizes(ImageFormat.YUV_420_888);
        Size a = null;
        Size hint = streamSizeHint;
        if (sizes != null) {
            for (Size s : sizes) {
                if (hint != null) {
                    if (s.equals(hint)) a = s;
                } else if ((long) s.getWidth() * s.getHeight() <= 2_000_000L
                        && (a == null || (long) s.getWidth() * s.getHeight() > (long) a.getWidth() * a.getHeight())) {
                    a = s;
                }
            }
        }
        if (a == null) {
            notes.add("camera " + cameraId + ": no YUV size for the single stream" + (hint == null ? "" : " " + hint));
            configure(4, g);
            return;
        }
        notes.add("camera " + cameraId + ": single YUV stream " + a);
        analysisReader = ImageReader.newInstance(a.getWidth(), a.getHeight(), ImageFormat.YUV_420_888, 3);
        analysisReader.setOnImageAvailableListener(this::onAnalysis, analysisHandler);
        List<Surface> outs = new ArrayList<>();
        outs.add(analysisReader.getSurface());
        createSession(outs, g);
    }

    private void configure(int level, final int g) {
        if (g != gen) return;
        configLevel = level;
        closeSession();
        if (level > 3) {
            fallback("camera " + cameraId + ": no stream configuration accepted", g, true);
            return;
        }
        StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        if (map == null) {  // dereferenced below: the camera thread died with a NullPointerException (issue #104)
            fallback("camera " + cameraId + ": no stream configuration map", g, true);
            return;
        }
        if (level == 3 && !useSingleStream(cameraId.equals(requestedId), lensIndex, ranked.size())) {
            // no preview surface means a black live view; a bridged camera with lying characteristics ranks first on a
            // fresh install (no stored failure, no measured table) and left the released APK's live view black
            fallback("camera " + cameraId + ": no live preview (accepts only a single YUV stream)", g, true);
            return;
        }
        singleStream = level == 3;
        if (singleStream) {
            configureSingle(map, g);
            return;
        }
        previewTexture.setDefaultBufferSize(previewSize.getWidth(), previewSize.getHeight());
        if (previewSurface == null) previewSurface = new Surface(previewTexture);
        List<Surface> outs = new ArrayList<>();
        outs.add(previewSurface);
        Size arr = chars.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        double aspect = arr != null ? arr.getWidth() / (double) arr.getHeight() : 4.0 / 3.0;
        if (level <= 1) {
            Size a = pick(map.getOutputSizes(ImageFormat.YUV_420_888), aspect, 640 * 480);
            if (a != null) {
                analysisReader = ImageReader.newInstance(a.getWidth(), a.getHeight(), ImageFormat.YUV_420_888, 3);
                analysisReader.setOnImageAvailableListener(this::onAnalysis, analysisHandler);
                outs.add(analysisReader.getSurface());
            }
        }
        photoJpeg = level >= 1;
        Size ps = photoJpeg ? pick(map.getOutputSizes(ImageFormat.JPEG), aspect, Integer.MAX_VALUE)
                : pick(map.getOutputSizes(ImageFormat.YUV_420_888), aspect, Integer.MAX_VALUE);
        Size rs = rawMode && level == 0 ? rawSize() : null;
        if (rs != null) {
            // RAW mode: the RAW16 stream takes the full-size slot (preview + YUV analysis + RAW is guaranteed on
            // RAW-capable devices; a fourth full-size YUV stream is not)
            ps = null;
            rawReader = ImageReader.newInstance(rs.getWidth(), rs.getHeight(), ImageFormat.RAW_SENSOR, 6);
            rawReader.setOnImageAvailableListener(this::onRawImage, handler);
            outs.add(rawReader.getSurface());
        } else if (rawMode) {
            notes.add("camera " + cameraId + ": RAW mode refused at stream set " + level);
        }
        if (ps != null) {
            photoSize = ps;
            photoReader = ImageReader.newInstance(ps.getWidth(), ps.getHeight(),
                    photoJpeg ? ImageFormat.JPEG : ImageFormat.YUV_420_888, 2);
            photoReader.setOnImageAvailableListener(this::onPhotoImage, handler);
            outs.add(photoReader.getSurface());
        }
        createSession(outs, g);
    }

    private void createSession(List<Surface> outs, final int g) {
        final int level = configLevel;
        try {
            //noinspection deprecation: the List<Surface> form is the only one on API 21-27
            device.createCaptureSession(outs, new CameraCaptureSession.StateCallback() {
                @Override
                public void onConfigured(CameraCaptureSession s) {
                    if (g != gen) {
                        s.close();
                        return;
                    }
                    session = s;
                    verifiedResults = 0;
                    verified = false;
                    resultsSeen = 0;
                    imagesSeen = 0;
                    resultsNoTs = 0;
                    resultsNoExp = 0;
                    Runnable after = afterConfigure;
                    afterConfigure = null;
                    rawStreamOk = rawReader != null && Build.VERSION.SDK_INT < 23;
                    rawPrepared = false;
                    rawPrepareMs = Double.NaN;
                    if (rawReader != null && Build.VERSION.SDK_INT >= 23) {
                        // RAW buffers (24 MB each) allocated lazily cost sensor slots in the first burst: allocate
                        // them now and run `after` once they are ready (5 s at most)
                        rawPrepareNs = SystemClock.elapsedRealtimeNanos();
                        try {
                            s.prepare(rawReader.getSurface());
                            rawAfterPrepare = after;
                            final Runnable a0 = after;
                            handler.postDelayed(() -> {
                                if (g == gen && rawAfterPrepare == a0 && !rawPrepared) {
                                    notes.add("camera " + cameraId + ": RAW prepare did not finish in 5 s");
                                    rawAfterPrepare = null;
                                    rawStreamOk = true;
                                    applyControlsNow();
                                    if (a0 != null) a0.run();
                                }
                            }, 5000);
                            after = null;
                        } catch (CameraAccessException | RuntimeException e) {
                            notes.add("camera " + cameraId + ": RAW prepare failed: " + e.getMessage());
                            rawStreamOk = true;
                        }
                    }
                    applyControlsNow();
                    if (after != null) after.run();
                    final String id = cameraId;
                    // a single-stream camera (a bridge that starts two cameras) may take longer to deliver
                    final long waitMs = singleStream ? 8000 : 3000;
                    handler.postDelayed(() -> {
                        if (!verified && g == gen && id.equals(cameraId))
                            fallback("camera " + id + ": no valid capture results (" + resultsSeen + " results, "
                                    + imagesSeen + " images in " + waitMs + " ms; " + resultsNoTs + " without timestamp, " + resultsNoExp
                                    + " without exposure)", g, true);
                    }, waitMs);
                }

                @Override
                public void onSurfacePrepared(CameraCaptureSession s, Surface surface) {
                    if (g != gen || rawReader == null || surface != rawReader.getSurface()) return;
                    rawPrepared = true;
                    rawPrepareMs = (SystemClock.elapsedRealtimeNanos() - rawPrepareNs) / 1e6;
                    rawStreamOk = true;
                    applyControlsNow();
                    Runnable a = rawAfterPrepare;
                    rawAfterPrepare = null;
                    if (a != null) a.run();
                }

                @Override
                public void onConfigureFailed(CameraCaptureSession s) {
                    if (g != gen) return;
                    notes.add("camera " + cameraId + ": stream set " + configLevel + " refused");
                    configure(configLevel + 1, g);
                }
            }, handler);
        } catch (CameraAccessException | RuntimeException e) {
            if (g != gen) return;
            notes.add("camera " + cameraId + ": stream set " + level + " failed: " + e.getMessage());
            configure(level + 1, g);
        }
    }

    void applyControls() {
        handler.post(this::applyControlsNow);
    }

    private CaptureRequest.Builder baseRequest(int template) throws CameraAccessException {
        CaptureRequest.Builder b = device.createCaptureRequest(template);
        Controls c = controls;
        boolean manual = manualSensor();
        if (!c.afAuto && manualFocus()) {
            b.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF);
            b.set(CaptureRequest.LENS_FOCUS_DISTANCE, Math.max(0f, Math.min(minFocusDiopters(), c.focusDiopters)));
        } else {
            int[] modes = chars.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES);
            int af = DeviceInfo.has(modes, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                    ? CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE
                    : (DeviceInfo.has(modes, CaptureRequest.CONTROL_AF_MODE_AUTO)
                    ? CaptureRequest.CONTROL_AF_MODE_AUTO : CaptureRequest.CONTROL_AF_MODE_OFF);
            b.set(CaptureRequest.CONTROL_AF_MODE, af);
        }
        if (!c.aeAuto && manual) {
            b.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_OFF);
            long e = antiFlicker(c.exposureNs, c.flickerHz);
            Range<Long> er = exposureRange();
            if (er != null) e = Math.max(er.getLower(), Math.min(er.getUpper(), e));
            b.set(CaptureRequest.SENSOR_EXPOSURE_TIME, e);
            int iso = c.iso;
            Range<Integer> ir = isoRange();
            if (ir != null) iso = Math.max(ir.getLower(), Math.min(ir.getUpper(), iso));
            b.set(CaptureRequest.SENSOR_SENSITIVITY, iso);
            b.set(CaptureRequest.SENSOR_FRAME_DURATION, Math.max(33_333_333L, e));
        } else {
            b.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON);
            b.set(CaptureRequest.CONTROL_AE_LOCK, c.aeLock);
            b.set(CaptureRequest.CONTROL_AE_ANTIBANDING_MODE, c.flickerHz == 60
                    ? CaptureRequest.CONTROL_AE_ANTIBANDING_MODE_60HZ
                    : c.flickerHz == 50 ? CaptureRequest.CONTROL_AE_ANTIBANDING_MODE_50HZ
                    : CaptureRequest.CONTROL_AE_ANTIBANDING_MODE_AUTO);
            Range<Integer> evr = chars.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE);
            android.util.Rational step = chars.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP);
            if (evr != null && step != null && step.floatValue() > 0) {
                int n = Math.round(c.evComp / step.floatValue());
                b.set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION, Math.max(evr.getLower(), Math.min(evr.getUpper(), n)));
            }
        }
        b.set(CaptureRequest.FLASH_MODE, c.torch && hasFlash() ? CaptureRequest.FLASH_MODE_TORCH
                : CaptureRequest.FLASH_MODE_OFF);
        int[] ois = chars.get(CameraCharacteristics.LENS_INFO_AVAILABLE_OPTICAL_STABILIZATION);
        if (ois != null && ois.length > 1)
            b.set(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE, c.ois
                    ? CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE_ON : CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE_OFF);
        b.set(CaptureRequest.CONTROL_AWB_LOCK, c.awbLock);
        Rect crop = cropRegion(c.zoom, c.panX, c.panY);
        Range<Float> zr = zoomRatioRange();
        boolean byRatio = false;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && zr != null) {
            // #113 part 2: the HAL zooms (and may pick a lens) by the ratio; its 3A and crop coordinates are then those
            // of the zoomed field, the whole active array standing for it. A pan needs the crop region (Stitch).
            Rect a = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
            byRatio = a != null && zoomByRatio(Build.VERSION.SDK_INT, zr.getUpper(), c.panX, c.panY);
            float z = byRatio ? Math.max(Math.max(1f, zr.getLower()), Math.min(zr.getUpper(), c.zoom)) : 1f;
            b.set(CaptureRequest.CONTROL_ZOOM_RATIO, z);
            if (byRatio) crop = new Rect(0, 0, a.width(), a.height());
            if (byRatio != zoomByRatioLogged) {
                zoomByRatioLogged = byRatio;
                Log.i(TAG, String.format(java.util.Locale.US, "zoom by %s (ratio range %.2f-%.2f)",
                        byRatio ? "CONTROL_ZOOM_RATIO" : "crop region", zr.getLower(), zr.getUpper()));
            }
        }
        b.set(CaptureRequest.SCALER_CROP_REGION, crop);
        Integer maxAf = chars.get(CameraCharacteristics.CONTROL_MAX_REGIONS_AF);
        if (focusRegionSet && (c.afAuto || !manualFocus()) && crop != null && maxAf != null && maxAf > 0) {
            // the tapped box, from analysis-buffer coordinates (which cover the crop region) to the active array
            float half = focusSize / 2;
            int x0 = crop.left + Math.round(Math.max(0f, focusBx - half) * crop.width());
            int y0 = crop.top + Math.round(Math.max(0f, focusBy - half) * crop.height());
            int x1 = crop.left + Math.round(Math.min(1f, focusBx + half) * crop.width());
            int y1 = crop.top + Math.round(Math.min(1f, focusBy + half) * crop.height());
            if (x1 > x0 && y1 > y0)
                b.set(CaptureRequest.CONTROL_AF_REGIONS, new android.hardware.camera2.params.MeteringRectangle[]{
                        new android.hardware.camera2.params.MeteringRectangle(x0, y0, x1 - x0, y1 - y0,
                                android.hardware.camera2.params.MeteringRectangle.METERING_WEIGHT_MAX)});
        }
        // No sharpening: edge enhancement would raise the measured MTF and draw halos on edges being measured.
        int[] edge = chars.get(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES);
        if (DeviceInfo.has(edge, CaptureRequest.EDGE_MODE_OFF)) b.set(CaptureRequest.EDGE_MODE, CaptureRequest.EDGE_MODE_OFF);
        if (c.linearTonemap && supportsTonemapCurve()) {
            float[] lin = {0f, 0f, 1f, 1f};
            b.set(CaptureRequest.TONEMAP_MODE, CaptureRequest.TONEMAP_MODE_CONTRAST_CURVE);
            b.set(CaptureRequest.TONEMAP_CURVE, new android.hardware.camera2.params.TonemapCurve(lin, lin, lin));
        }
        return b;
    }

    boolean supportsTonemapCurve() {
        int[] modes = chars == null ? null : chars.get(CameraCharacteristics.TONEMAP_AVAILABLE_TONE_MAP_MODES);
        return DeviceInfo.has(modes, CaptureRequest.TONEMAP_MODE_CONTRAST_CURVE);
    }

    // ---------------------------------------------------------------- shake (gyro motion blur)

    private volatile float lastShakePx = Float.NaN;
    private volatile long lastShakeTs;
    /** Gyro clock minus camera clock (ns), measured by G-SHAKE-1 and loaded from shake_cal.json; 0 until then. */
    volatile long gyroOffsetNs;
    private final java.util.ArrayDeque<TotalCaptureResult> shakePending = new java.util.ArrayDeque<>();

    /**
     * The live shake value for the UI: predicted motion blur (RMS radius, sensor pixels) of the latest frame whose
     * exposure the gyro has fully covered, over the current exposure; NaN without a gyroscope. Updated once per frame.
     */
    float shakePx() {
        return lastShakePx;
    }

    /** "Still" for the UI's shake meter: live blur below 0.5 sensor px. NaN shakePx (no gyroscope, or no frame
     *  covered by gyro samples yet) is not still. Moving but usable is 0.5 to 2 px; above 2 px is shaking. */
    static final float STILL_PX = 0.5f, MOVING_PX = 2f;

    boolean stillNow() {
        float s = lastShakePx;
        return !Float.isNaN(s) && s < STILL_PX;
    }

    /** True when the device has a gyroscope for shakePx(). */
    boolean hasGyro() {
        return gyro != null && gyro.newest() != Long.MIN_VALUE;
    }

    // ---------------------------------------------------------------- focus region (tap to focus)

    /** The focus window when none is chosen: {bx, by, size}, the centre box a quarter of the frame wide. */
    static final float[] DEFAULT_FOCUS_REGION = {0.5f, 0.5f, 0.25f};
    private volatile float focusBx = DEFAULT_FOCUS_REGION[0], focusBy = DEFAULT_FOCUS_REGION[1],
            focusSize = DEFAULT_FOCUS_REGION[2];
    private volatile boolean focusRegionSet;

    /**
     * Scores focus on a square box centred at (bx, by), side `size`, all normalised to the preview/analysis buffer
     * (sensor orientation, x right, y down), instead of the centre box; with auto focus it also sets
     * CONTROL_AF_REGIONS on the next request. Any thread.
     */
    void setFocusRegion(float bx, float by, float size) {
        float[] r = clampRegion(bx, by, size);
        focusSize = r[2];
        focusBx = r[0];
        focusBy = r[1];
        focusRegionSet = true;
        applyControls();
    }

    /** Back to the centre box, and no CONTROL_AF_REGIONS. Any thread. */
    void clearFocusRegion() {
        focusSize = DEFAULT_FOCUS_REGION[2];
        focusBx = DEFAULT_FOCUS_REGION[0];
        focusBy = DEFAULT_FOCUS_REGION[1];
        focusRegionSet = false;
        applyControls();
    }

    /** The focus window in use, {bx, by, size}, normalised to the analysis buffer. */
    float[] focusRegion() {
        return new float[]{focusBx, focusBy, focusSize};
    }

    /** The size clamped to [0.05, 1] and the centre moved so the whole box lies inside the frame: {bx, by, size}. */
    static float[] clampRegion(float bx, float by, float size) {
        float s = Math.max(0.05f, Math.min(1f, size)), h = s / 2;
        return new float[]{Math.max(h, Math.min(1 - h, bx)), Math.max(h, Math.min(1 - h, by)), s};
    }

    /** The focus box in pixels {x0, y0, x1, y1} of a w x h analysis frame. */
    int[] focusBox(int w, int h) {
        return focusBox(focusBx, focusBy, focusSize, w, h);
    }

    static int[] focusBox(float bx, float by, float size, int w, int h) {
        float half = size / 2;
        int x0 = Math.round((bx - half) * w), y0 = Math.round((by - half) * h);
        int x1 = Math.round((bx + half) * w), y1 = Math.round((by + half) * h);
        return new int[]{Math.max(0, x0), Math.max(0, y0), Math.min(w, Math.max(x0 + 1, x1)), Math.min(h, Math.max(y0 + 1, y1))};
    }

    /** Burst progress for the shutter, called on the camera thread: frames kept so far of the burst's total. */
    interface BurstProgress {
        void onProgress(int done, int total);
    }

    volatile BurstProgress burstProgress;

    /** Sensor timestamp of the frame shakePx() belongs to. */
    long shakeTimestampNs() {
        return lastShakeTs;
    }

    /** Focal length in sensor pixels (the lens as the newest frame reports it), NaN if unknown. */
    double focalPx() {
        if (chars == null) return Double.NaN;
        double fl = focalMm();
        android.util.SizeF ph = chars.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
        Size arr = chars.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
        if (Double.isNaN(fl) || ph == null || arr == null || arr.getWidth() <= 0) return Double.NaN;
        return fl / (ph.getWidth() / arr.getWidth());
    }

    /** Focal length, mm, of the newest capture result; else the characteristics' first; else NaN (#113 part 3). */
    double focalMm() {
        TotalCaptureResult r = lastResult;
        return lensValue(r == null ? null : r.get(CaptureResult.LENS_FOCAL_LENGTH),
                chars == null ? null : chars.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS), Double.NaN);
    }

    /** f-number of the newest capture result; else the characteristics' first; else NaN (#113 part 3). */
    double fNumber() {
        TotalCaptureResult r = lastResult;
        return lensValue(r == null ? null : r.get(CaptureResult.LENS_APERTURE),
                chars == null ? null : chars.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES), Double.NaN);
    }

    /**
     * A lens value from the frame when it has one (a zoom lens or a variable aperture changes it from frame to
     * frame), else the first the characteristics list, else dflt.
     */
    static double lensValue(Float perFrame, float[] available, double dflt) {
        if (perFrame != null && perFrame > 0f) return perFrame;
        return available != null && available.length > 0 && available[0] > 0f ? available[0] : dflt;
    }

    long gyroNewest() {
        return gyro == null ? Long.MIN_VALUE : gyro.newest();
    }

    /** Gyro samples (gyro clock) over [t0, t1], or null without a gyroscope. */
    GyroRing.Samples gyroWindow(long t0, long t1) {
        return gyro == null ? null : gyro.window(t0, t1, 0);
    }

    /**
     * Predicted blur of a frame from its result: the gyro path over the exposure of its middle row (start = sensor
     * timestamp + skew / 2 + gyroOffsetNs). Null when the gyro does not cover that window (yet).
     */
    ShakeModel.Blur blurOf(TotalCaptureResult res, long offsetNs) {
        if (gyro == null) return null;
        Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP), e = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Long skew = Build.VERSION.SDK_INT >= 23 ? res.get(CaptureResult.SENSOR_ROLLING_SHUTTER_SKEW) : null;
        if (ts == null || e == null || e <= 0) return null;
        long t0 = ts + (skew == null ? 0 : skew / 2) + offsetNs, t1 = t0 + e;
        if (gyro.newest() < t1) return null;
        GyroRing.Samples s = gyro.window(t0, t1, 30_000_000L);
        return ShakeModel.path(s.t, s.x, s.y, s.n, t0, t1, focalPx(), sensorOrientation(), 15_000_000L);
    }

    private void updateShake(TotalCaptureResult res) {
        if (gyro == null) return;
        shakePending.addLast(res);
        while (shakePending.size() > 30) shakePending.removeFirst();
        TotalCaptureResult done = null;
        java.util.Iterator<TotalCaptureResult> it = shakePending.iterator();
        while (it.hasNext()) {
            TotalCaptureResult r = it.next();
            ShakeModel.Blur b = blurOf(r, gyroOffsetNs);
            if (b == null) break;  // later frames are not covered either
            it.remove();
            done = r;
            lastShakePx = (float) b.rmsPx;
        }
        if (done != null) {
            Long ts = done.get(CaptureResult.SENSOR_TIMESTAMP);
            lastShakeTs = ts == null ? 0 : ts;
            if (shakeLog != null) shakeLog.add(new long[]{lastShakeTs, Float.floatToIntBits(lastShakePx)});
        }
    }

    /** While non-null, every live shake value is appended (sensor timestamp, float bits): the G-SHAKE-5 record. */
    volatile java.util.List<long[]> shakeLog;

    // ---------------------------------------------------------------- LED interleave (ported from holoscan-core #18)

    final FlashPlan.Tally ledTally = new FlashPlan.Tally();
    private volatile String ledNote;

    String ledNote() {
        return ledNote;
    }

    /**
     * Lit/unlit interleave: the repeating request becomes a repeating burst of `period` requests (FlashPlan, clamped
     * to 3..8), the first with FLASH_MODE TORCH. The light must not move the exposure, so auto exposure is switched
     * off at what it last reported (anti-flicker rounded) when it is on. 0 turns it off. False without a flash unit or
     * manual sensor control.
     */
    boolean setLedInterleave(int period) {
        if (period <= 0) {
            controls.ledPeriod = 0;
            applyControls();
            return true;
        }
        if (!hasFlash() || !manualSensor()) {
            ledNote = !hasFlash() ? "no flash unit" : "no manual sensor control";
            return false;
        }
        if (controls.aeAuto) {
            TotalCaptureResult r = lastResult;
            Long e = r == null ? null : r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Integer s = r == null ? null : r.get(CaptureResult.SENSOR_SENSITIVITY);
            if (e == null || s == null) {
                ledNote = "no auto exposure result to hold";
                return false;
            }
            controls.exposureNs = e;
            controls.iso = s;
            controls.aeAuto = false;
        }
        controls.torch = false;
        controls.ledPeriod = FlashPlan.period(period);
        applyControls();
        return true;
    }

    // ---------------------------------------------------------------- recording of the analysis stream

    private volatile Recorder recorder;
    private volatile YSink ySink;
    private volatile int recordLeft;
    private volatile Runnable recordDone;
    private final java.util.Map<Long, byte[]> pendingY = new java.util.HashMap<>();
    private final java.util.Map<Long, TotalCaptureResult> pendingRes = new java.util.HashMap<>();
    private int recordDropped;

    /** Size of the analysis stream (what record() writes), null without one. */
    Size analysisSize() {
        ImageReader r = analysisReader;
        return r == null ? null : new Size(r.getWidth(), r.getHeight());
    }

    /**
     * Writes the next `frames` analysis frames (luma, Y8) with their headers to rec, then runs done on the camera
     * thread. Every frame is taken (acquireNextImage) while recording; a frame whose result never arrives is dropped
     * and counted.
     */
    void record(Recorder rec, int frames, Runnable done) {
        handler.post(() -> {
            pendingY.clear();
            pendingRes.clear();
            recordDropped = 0;
            recordLeft = frames;
            recordDone = done;
            recorder = rec;
        });
    }

    /** Receives analysis frames in memory (luma, tight rows) with their capture results, on the camera thread. */
    interface YSink {
        void onFrame(byte[] y, int w, int h, TotalCaptureResult res);
    }

    /** As record(), but hands the next `frames` analysis frames to sink instead of a Recorder. */
    void deliver(YSink sink, int frames, Runnable done) {
        handler.post(() -> {
            pendingY.clear();
            pendingRes.clear();
            recordDropped = 0;
            recordLeft = frames;
            recordDone = done;
            ySink = sink;
        });
    }

    int recordDropped() {
        return recordDropped;
    }

    private void recordMatch(long ts) {
        Recorder rec = recorder;
        YSink sk = ySink;
        if (rec == null && sk == null) return;
        byte[] y = pendingY.get(ts);
        TotalCaptureResult res = pendingRes.get(ts);
        if (y == null || res == null) {
            // keep the maps small: anything older than 10 frames will not be matched any more
            if (pendingY.size() > 10 || pendingRes.size() > 10) {
                long newest = Math.max(maxKey(pendingY), maxKey(pendingRes));
                pruneOlder(pendingY, newest - 400_000_000L);
                pruneOlder(pendingRes, newest - 400_000_000L);
            }
            return;
        }
        pendingY.remove(ts);
        pendingRes.remove(ts);
        Size s = analysisSize();
        if (s == null) return;
        if (rec == null) {
            sk.onFrame(y, s.getWidth(), s.getHeight(), res);
        } else if (rec.backlog() > 60) {
            recordDropped++;
        } else {
            FrameHeader h = header(res, s.getWidth(), s.getHeight(), FrameHeader.PIX_Y8);
            rec.frame(cameraId, h.encode(), y, SystemClock.elapsedRealtimeNanos());
        }
        if (--recordLeft <= 0) {
            recorder = null;
            ySink = null;
            Runnable d = recordDone;
            recordDone = null;
            if (d != null) d.run();
        }
    }

    private static long maxKey(java.util.Map<Long, ?> m) {
        long k = Long.MIN_VALUE;
        for (Long x : m.keySet()) k = Math.max(k, x);
        return k;
    }

    private void pruneOlder(java.util.Map<Long, ?> m, long t) {
        java.util.Iterator<Long> it = m.keySet().iterator();
        while (it.hasNext()) {
            if (it.next() < t) {
                it.remove();
                if (m == pendingY) recordDropped++;
            }
        }
    }

    /** The frame duration the controller requests: at least this, and the exposure when that is longer. */
    static final long MIN_FRAME_NS = 33_333_333L;

    /** antiFlicker with the controller's frame duration, max(MIN_FRAME_NS, exposure), as the ceiling. */
    static long antiFlicker(long exposureNs, int mainsHz) {
        return antiFlicker(exposureNs, mainsHz, Math.max(MIN_FRAME_NS, exposureNs));
    }

    /**
     * Exposure as a whole number of flicker half-periods (10 ms at 50 Hz). A request at most 1 % short of the next
     * whole number (exposure ≥ 0.99 × it) is snapped up to it, unless that would pass maxNs (the frame duration); the
     * snap lengthens a request by at most 1/0.99 − 1 ≈ 1.01 %. Otherwise it is rounded down when at least one period
     * fits, and kept when shorter. An auto exposure of 19.99 ms gives 20 ms, not 10 ms.
     */
    static long antiFlicker(long exposureNs, int mainsHz, long maxNs) {
        if (mainsHz <= 0) return exposureNs;
        long period = 1_000_000_000L / (2L * mainsHz);
        long next = (exposureNs / period + 1) * period;
        if (exposureNs * 100 >= next * 99 && next <= maxNs) return next;
        return exposureNs >= period ? (exposureNs / period) * period : exposureNs;
    }

    Rect cropRegion(float zoom) {
        return cropRegion(zoom, 0, 0);
    }

    /** The crop at this zoom, panned by (panX, panY) of its free margin each side (see Controls.panX). */
    Rect cropRegion(float zoom, float panX, float panY) {
        Rect a = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
        if (a == null) return null;
        float z = Math.max(1f, Math.min(maxZoom(), zoom));
        int w = Math.round(a.width() / z), h = Math.round(a.height() / z);
        float px = Math.max(-1f, Math.min(1f, panX)), py = Math.max(-1f, Math.min(1f, panY));
        int x = a.left + Math.round((a.width() - w) / 2f * (1 + px)), y = a.top + Math.round((a.height() - h) / 2f * (1 + py));
        return new Rect(x & ~1, y & ~1, (x & ~1) + (w & ~1), (y & ~1) + (h & ~1));
    }

    /** The sensor's active array width and height, pixels; null when unknown. */
    int[] activeArraySize() {
        Rect a = chars == null ? null : chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
        return a == null ? null : new int[]{a.width(), a.height()};
    }

    /** Receives each live analysis frame's luma (a copy, w × h, no padding), on the analysis thread. */
    interface LumaSink {
        void onLuma(byte[] y, int w, int h, long timestampNs);
    }

    /** Stitch mode's tracker, while a session runs; null otherwise. */
    volatile LumaSink lumaSink;

    private void applyControlsNow() {
        if (session == null || device == null || burstRun != null) return;  // a RAW burst owns the repeating request
        try {
            CaptureRequest.Builder b = baseRequest(CameraDevice.TEMPLATE_PREVIEW);
            addPreview(b);
            if (analysisReader != null) b.addTarget(analysisReader.getSurface());
            // RAW mode streams RAW all the time (dropped until a burst wants it), so a burst starts with frames already
            // flowing instead of a stream that has to start up
            if (rawReader != null && rawStreamOk) b.addTarget(rawReader.getSurface());
            int period = controls.ledPeriod;
            if (period > 0 && !controls.aeAuto && hasFlash()) {
                // LED interleave: on a camera with per-frame control the HAL applies each request's flash to its frame
                List<CaptureRequest> burst = new ArrayList<>();
                for (int k = 0; k < period; k++) {
                    b.set(CaptureRequest.FLASH_MODE, FlashPlan.requestFlashMode(k));
                    burst.add(b.build());
                }
                session.setRepeatingBurst(burst, repeatingCb, handler);
                Integer sync = chars.get(CameraCharacteristics.SYNC_MAX_LATENCY);
                ledNote = sync != null && sync == CameraCharacteristics.SYNC_MAX_LATENCY_PER_FRAME_CONTROL ? null
                        : "camera lacks per-frame control (sync.maxLatency " + sync + "): bit 0 follows the results";
                return;
            }
            session.setRepeatingRequest(b.build(), repeatingCb, handler);
        } catch (CameraAccessException | RuntimeException e) {
            listener.onError("request: " + e.getMessage());
        }
    }

    private final CameraCaptureSession.CaptureCallback repeatingCb = new CameraCaptureSession.CaptureCallback() {
        @Override
        public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
            lastResult = res;
            resultsSeen++;
            rememberResult(res);
            if (!verified) {
                Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
                Long exp = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
                boolean hasTs = ts != null && ts > 0, hasExp = exp != null && exp > 0;
                if (!hasTs) resultsNoTs++;
                if (!hasExp) resultsNoExp++;
                // a single-stream (bridged) camera's results need not show the exposure its characteristics promise
                boolean ok = hasTs && (singleStream || !manualSensor() || hasExp);
                if (ok && ++verifiedResults >= 5) {
                    verified = true;
                    remember(cameraId, null);
                    listener.onOpened(CameraController.this);
                }
            }
            Runnable pc = primeCheck;
            if (pc != null) pc.run();
            RawBurstRun run = burstRun;
            if (run != null && !(r.getTag() instanceof Integer)) {  // a preview frame finishing while a burst runs
                Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
                if (ts != null) {
                    // a uniform burst counts a preview frame whose result shows its settings (RAW streams in RAW mode)
                    if (run.uniform && rawStreamOk) run.results.put(ts, res);
                    else run.foreign.add(ts);
                    matchBurst();
                }
            }
            updateShake(res);
            if (controls.ledPeriod > 0)
                ledTally.add(r.get(CaptureRequest.FLASH_MODE), res.get(CaptureResult.FLASH_MODE),
                        res.get(CaptureResult.FLASH_STATE));
            if (recorder != null || ySink != null) {
                Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
                if (ts != null) {
                    pendingRes.put(ts, res);
                    recordMatch(ts);
                }
            }
            listener.onResult(res);
        }
    };

    /**
     * Focus and exposure statistics of an analysis frame, on the analysis thread: at ~36 ms per frame on the camera
     * thread they delayed capture results and RAW bursts. The lock keeps the reader from being closed while one of its
     * images is read; the focus search steps on the camera thread with the results.
     */
    private void onAnalysis(ImageReader r) {
        final boolean recording = recorder != null || ySink != null;
        final byte[] copy;
        final long ts;
        double fs = Double.NaN, mean = Double.NaN, clip = Double.NaN;
        double[] tiles = null;
        synchronized (analysisLock) {
            Image img;
            try {
                // while recording every frame is taken, else the latest one
                img = recording ? r.acquireNextImage() : r.acquireLatestImage();
            } catch (IllegalStateException e) {
                return;
            }
            if (img != null) imagesSeen++;
            if (img == null) return;
            try {
                Image.Plane y = img.getPlanes()[0];
                int w = img.getWidth(), h = img.getHeight(), stride = y.getRowStride();
                ByteBuffer buf = y.getBuffer();
                ts = img.getTimestamp();
                if (recording) {
                    // copy only: the statistics (36 ms) would let a 30 fps recording fall behind
                    copy = new byte[w * h];
                    for (int row = 0; row < h; row++) {
                        buf.position(row * stride);
                        buf.get(copy, row * w, w);
                    }
                    buf.rewind();
                } else {
                    copy = null;
                    LumaSink sink = lumaSink;
                    if (sink != null && y.getPixelStride() == 1) {
                        // a copy for the tracker (a few ms per frame), before the statistics read the same buffer
                        byte[] luma = new byte[w * h];
                        for (int row = 0; row < h; row++) {
                            buf.position(row * stride);
                            buf.get(luma, row * w, w);
                        }
                        buf.rewind();
                        sink.onLuma(luma, w, h, ts);
                    }
                    if (!buf.isDirect() || y.getPixelStride() != 1 || !Native.LOADED) return;
                    int[] fr = focusBox(w, h);
                fs = Native.focusScore(buf, w, h, stride, fr[0], fr[1], fr[2], fr[3]);
                    if (searching && searchWantsTiles) {
                        tiles = new double[TILES * TILES];
                        for (int ty = 0; ty < TILES; ty++)
                            for (int tx = 0; tx < TILES; tx++)
                                tiles[ty * TILES + tx] = Native.focusScore(buf, w, h, stride, tx * w / TILES,
                                        ty * h / TILES, (tx + 1) * w / TILES, (ty + 1) * h / TILES);
                    }
                    double[] st = Native.lumaStats(buf, w, h, stride);
                    mean = st[0];
                    clip = st[1];
                }
            } catch (IllegalStateException e) {  // the reader closed under us
                return;
            } finally {
                img.close();
            }
        }
        final double fs0 = fs, mean0 = mean, clip0 = clip;
        final double[] tiles0 = tiles;
        handler.post(() -> {
            if (copy != null) {
                pendingY.put(ts, copy);
                recordMatch(ts);
                return;
            }
            lastFocusScore = fs0;
            if (tiles0 != null) lastTileScores = tiles0;
            lastFocusTs = ts;
            lastMeanLuma = mean0;
            lastClipped = clip0;
            analysisFrames++;
            stepSearch();
        });
    }

    /**
     * Steps the lens through [lo, hi] diopters, scores the centre on each, fits the peak and parks the lens there.
     * G-SCALE-0 (d): a sample counts only from a frame whose own result shows the lens settled at the step
     * (FocusSearch.settled), at the focus that result reports; a step with none within STEP_TIMEOUT_MS is dropped.
     * The callback gets the reported focus of each kept step, its mean score and the peak.
     */
    void focusSearch(float lo, float hi, int n, FocusSearchCallback cb) {
        focusSearch(lo, hi, n, FocusSearch.FLAT_RATIO, true, cb);
    }

    /**
     * focusSearch with the flat-curve ratio its peak uses, and whether to score the TILES x TILES grid per step (only
     * Surface uses it; the whole-frame tiles slow the analysis of every frame while a search runs).
     */
    void focusSearch(float lo, float hi, int n, double flatRatio, boolean tiles, FocusSearchCallback cb) {
        handler.post(() -> {
            searchFlatRatio = flatRatio;
            searchWantsTiles = tiles;
            parking = false;
            prewinding = false;
            if (!manualFocus() || analysisReader == null) {
                cb.onDone(Double.NaN, new float[0], new double[0]);
                return;
            }
            searchSteps = FocusSearch.steps(lo, hi, n);
            searchX.clear();
            searchY.clear();
            searchT.clear();
            lastTileScores = null;
            searching = true;
            searchIdx = 0;
            searchDropped = 0;
            searchCb = cb;
            // No start offset: one read from the last result is stale when a pass starts right after another (the
            // fine pass after the coarse one parks the lens), and it pushed every step outside SAMPLE_TOL (phone run
            // focus1, 2026-12-06). This phone reports the focus it was asked for.
            searchOffset = 0;
            controls.afAuto = false;
            if (FocusSearch.needsPrewind(searchSteps[0])) requestPrewind(searchSteps[0]);  // #113 part 4
            else requestStep();
        });
    }

    /** VCM pre-wind (#113 part 4): settle below target first, so the lens reaches it from far focus as a sweep does. */
    private boolean prewinding;
    private float prewindTarget;

    private void requestPrewind(float target) {
        prewinding = true;
        prewindTarget = FocusSearch.prewindD(target);
        Log.i(TAG, String.format(java.util.Locale.US, "prewind %.3f D before %.3f D", prewindTarget, target));
        controls.focusDiopters = prewindTarget;
        searchStepT0 = SystemClock.elapsedRealtime();
        searchRequestSeq = resultSeq;
        applyControlsNow();
    }

    /** While pre-winding: once a frame shows the lens settled there (or after STEP_TIMEOUT_MS), the park or step 0. */
    private void stepPrewind() {
        int i = resultIndex(lastFocusTs);
        boolean ok = i >= 0 && FocusSearch.settled(ringSeq[i], searchRequestSeq,
                ringLensState[i] < 0 ? null : ringLensState[i], Float.isNaN(ringFocus[i]) ? null : ringFocus[i],
                prewindTarget);
        if (!ok && SystemClock.elapsedRealtime() - searchStepT0 <= FocusSearch.STEP_TIMEOUT_MS) return;
        prewinding = false;
        if (parking) requestPark();
        else requestStep();
    }

    private void requestPark() {
        controls.focusDiopters = (float) parkPeak;
        searchStepT0 = SystemClock.elapsedRealtime();
        searchRequestSeq = resultSeq;
        applyControlsNow();
    }

    /** Asks for the current step's focus and starts counting results from here. */
    private void requestStep() {
        searchSamples = 0;
        searchScoreSum = searchFocusSum = 0;
        searchTileSum = new double[TILES * TILES];
        controls.focusDiopters = searchSteps[searchIdx];
        searchStepT0 = SystemClock.elapsedRealtime();
        searchRequestSeq = resultSeq;
        applyControlsNow();
    }

    /** Steps dropped in the last search for want of a settled frame. */
    int lastSearchDropped() {
        return searchDropped;
    }

    /**
     * Whether a settled frame counts as a search sample: with tiles wanted (Surface), only once tile scores exist.
     * A first frame with no tile row used to count as a NaN sample and poison every tile's mean (AN-7), so Surface
     * fell back to its fixed ±1.5 D span. Pure; unit-tested.
     */
    static boolean countsAsSample(boolean tilesWanted, double[] tileScores) {
        return !tilesWanted || tileScores != null;
    }

    private void stepSearch() {
        if (searchCb == null) return;
        if (prewinding) {
            stepPrewind();
            return;
        }
        if (parking) {
            stepPark();
            return;
        }
        int i = resultIndex(lastFocusTs);
        boolean ok = i >= 0 && FocusSearch.settled(ringSeq[i], searchRequestSeq,
                ringLensState[i] < 0 ? null : ringLensState[i], Float.isNaN(ringFocus[i]) ? null : ringFocus[i],
                (float) (searchSteps[searchIdx] + searchOffset));
        if (ok) {
            if (!countsAsSample(searchWantsTiles, lastTileScores)) return;  // AN-7: no tile scores yet, wait for a
            // frame that has them instead of counting a NaN sample; the step still times out and drops as before
            searchScoreSum += lastFocusScore;
            double[] lt = lastTileScores;
            for (int k = 0; k < TILES * TILES; k++) searchTileSum[k] += lt == null ? Double.NaN : lt[k];
            searchFocusSum += ringFocus[i];
            if (++searchSamples < FocusSearch.SAMPLES_PER_STEP) return;
            searchX.add((float) (searchFocusSum / searchSamples));
            searchY.add(searchScoreSum / searchSamples);
            double[] tm = new double[TILES * TILES];
            for (int k = 0; k < tm.length; k++) tm[k] = searchTileSum[k] / searchSamples;
            searchT.add(tm);
        } else if (SystemClock.elapsedRealtime() - searchStepT0 > FocusSearch.STEP_TIMEOUT_MS) {
            searchDropped++;
        } else {
            return;
        }
        if (++searchIdx < searchSteps.length) {
            requestStep();
            return;
        }
        float[] x = new float[searchX.size()];
        double[] y = new double[searchY.size()];
        for (int k = 0; k < x.length; k++) {
            x[k] = searchX.get(k);
            y[k] = searchY.get(k);
        }
        double peak = FocusSearch.peak(x, y, searchFlatRatio);
        searching = false;
        lastSearchTiles = searchT.toArray(new double[0][]);
        parkPeak = peak;
        parkX = x;
        parkY = y;
        if (Double.isNaN(peak)) {
            finishSearch();
            return;
        }
        // park the lens at the peak and answer once a frame shows it settled there (no fixed wait); the sweep ended
        // nearer than the peak, so the lens first goes below it and comes back from far focus (#113 part 4)
        parking = true;
        if (FocusSearch.needsPrewind((float) peak)) requestPrewind((float) peak);
        else requestPark();
    }

    private boolean parking;
    private double searchFlatRatio = FocusSearch.FLAT_RATIO;
    private volatile boolean searchWantsTiles = true;
    private double parkPeak;
    private float[] parkX;
    private double[] parkY;

    /** While parking: done once a frame's own result shows the lens STATIONARY at the peak, or after STEP_TIMEOUT_MS. */
    private void stepPark() {
        int i = resultIndex(lastFocusTs);
        boolean ok = i >= 0 && FocusSearch.settled(ringSeq[i], searchRequestSeq,
                ringLensState[i] < 0 ? null : ringLensState[i], Float.isNaN(ringFocus[i]) ? null : ringFocus[i],
                (float) parkPeak);
        if (ok || SystemClock.elapsedRealtime() - searchStepT0 > FocusSearch.STEP_TIMEOUT_MS) finishSearch();
    }

    /**
     * Close or loss ends a running search with no peak (NaN, no samples): its caller always hears back. It was dropped,
     * which left a shot's pre-search (the shutter's "busy") and Surface's run waiting forever (issue #86).
     */
    private void abandonSearch() {
        FocusSearchCallback cb = searchCb;
        searchCb = null;
        searching = false;
        parking = false;
        prewinding = false;
        if (cb != null) cb.onDone(Double.NaN, new float[0], new double[0]);
    }

    private void finishSearch() {
        parking = false;
        FocusSearchCallback cb = searchCb;
        searchCb = null;
        if (cb != null) cb.onDone(parkPeak, parkX, parkY);
    }

    /** One full-resolution frame with the live controls. */
    void takePhoto(PhotoCallback cb) {
        handler.post(() -> {
            if (session == null || photoReader == null) {
                cb.onFailed("camera not ready");
                return;
            }
            if (pendingPhoto != null) {
                cb.onFailed("busy");
                return;
            }
            try {
                CaptureRequest.Builder b = baseRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
                b.addTarget(photoReader.getSurface());
                addPreview(b);
                int[] nr = chars.get(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES);
                if (DeviceInfo.has(nr, CaptureRequest.NOISE_REDUCTION_MODE_HIGH_QUALITY))
                    b.set(CaptureRequest.NOISE_REDUCTION_MODE, CaptureRequest.NOISE_REDUCTION_MODE_HIGH_QUALITY);
                if (photoJpeg) b.set(CaptureRequest.JPEG_QUALITY, (byte) 100);
                pendingPhoto = cb;
                // Callbacks answer for their own shot only: after a timeout and a retry, the first shot's late result or
                // failure went to the second (issue #104).
                final Photo mine = new Photo();
                mine.shutterNs = SystemClock.elapsedRealtimeNanos();
                pendingFrame = mine;
                session.capture(b.build(), new CameraCaptureSession.CaptureCallback() {
                    @Override
                    public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
                        if (pendingFrame != mine) return;
                        mine.result = res;
                        maybeDeliverPhoto();
                    }

                    @Override
                    public void onCaptureFailed(CameraCaptureSession s, CaptureRequest r, CaptureFailure f) {
                        if (pendingFrame == mine) failPhoto("capture failed (reason " + f.getReason() + ")");
                    }
                }, handler);
                handler.postDelayed(() -> {
                    if (pendingFrame == mine) failPhoto("timeout");
                }, 5000);
            } catch (CameraAccessException | RuntimeException e) {
                failPhoto(String.valueOf(e.getMessage()));
            }
        });
    }

    private void failPhoto(String why) {
        PhotoCallback cb = pendingPhoto;
        pendingPhoto = null;
        pendingFrame = null;
        if (cb != null) cb.onFailed(why);
    }

    private void onPhotoImage(ImageReader r) {
        Image img;
        try {
            img = r.acquireNextImage();
        } catch (IllegalStateException e) {
            return;
        }
        if (img == null) return;
        try {
            if (pendingFrame == null) return;
            Photo p = pendingFrame;
            p.width = img.getWidth();
            p.height = img.getHeight();
            p.imageNs = img.getTimestamp();
            if (img.getFormat() == ImageFormat.JPEG) {
                ByteBuffer b = img.getPlanes()[0].getBuffer();
                p.jpeg = new byte[b.remaining()];
                b.get(p.jpeg);
            } else {
                p.nv21 = toNv21(img);
            }
            maybeDeliverPhoto();
        } finally {
            img.close();
        }
    }

    /**
     * The image is from an earlier capture than the result: its timestamp is before the result's (an image's timestamp
     * is its result's SENSOR_TIMESTAMP). Only that direction counts, so a HAL that stamps JPEGs 0 still delivers.
     */
    private static boolean staleImage(Photo p) {
        Long rts = p.result.get(CaptureResult.SENSOR_TIMESTAMP);
        return rts != null && p.imageNs > 0 && p.imageNs < rts;
    }

    private void maybeDeliverPhoto() {
        Photo p = pendingFrame;
        if (p == null || p.result == null || (p.nv21 == null && p.jpeg == null)) return;
        if (staleImage(p)) {  // an earlier shot's image (it timed out): wait for this shot's own
            p.nv21 = null;
            p.jpeg = null;
            return;
        }
        p.header = header(p.result, p.width, p.height, p.nv21 != null ? FrameHeader.PIX_NV21 : 0);
        PhotoCallback cb = pendingPhoto;
        pendingPhoto = null;
        pendingFrame = null;
        cb.onPhoto(p);
    }

    /** YUV_420_888 to NV21 (Y plane, then V,U interleaved), compact rows; any row and pixel strides. */
    static byte[] toNv21(Image img) {
        int w = img.getWidth(), h = img.getHeight();
        byte[] out = new byte[FrameHeader.nv21Bytes(w, h)];
        Image.Plane[] p = img.getPlanes();
        ByteBuffer y = p[0].getBuffer();
        int ys = p[0].getRowStride();
        for (int r = 0; r < h; r++) {
            y.position(r * ys);
            y.get(out, r * w, w);
        }
        ByteBuffer u = p[1].getBuffer(), v = p[2].getBuffer();
        int us = p[1].getRowStride(), up = p[1].getPixelStride(), vs = p[2].getRowStride(), vp = p[2].getPixelStride();
        int cw = (w + 1) / 2, ch = (h + 1) / 2, o = w * h;
        byte[] urow = new byte[us], vrow = new byte[vs];
        for (int r = 0; r < ch; r++) {
            u.position(r * us);
            v.position(r * vs);
            u.get(urow, 0, Math.min(us, u.remaining()));
            v.get(vrow, 0, Math.min(vs, v.remaining()));
            for (int c = 0; c < cw; c++) {
                out[o++] = vrow[c * vp];
                out[o++] = urow[c * up];
            }
        }
        return out;
    }

    // ---------------------------------------------------------------- RAW bursts (capture engine)

    /** One frame of a RAW burst: exposure, ISO, focus (NaN = keep the current focus control) and LED. */
    static final class FrameSpec {
        long exposureNs;
        int iso;
        float focusD = Float.NaN;
        boolean torch;

        FrameSpec(long exposureNs, int iso, float focusD, boolean torch) {
            this.exposureNs = exposureNs;
            this.iso = iso;
            this.focusD = focusD;
            this.torch = torch;
        }

        boolean sameAs(FrameSpec o) {
            return exposureNs == o.exposureNs && iso == o.iso && torch == o.torch
                    && (Float.isNaN(focusD) ? Float.isNaN(o.focusD) : focusD == o.focusD);
        }
    }

    /** A capture result's settings, for reports: exposure, ISO, focus, lens state, flash. */
    static String describe(TotalCaptureResult r) {
        return "exposure " + r.get(CaptureResult.SENSOR_EXPOSURE_TIME) + " ns, iso " + r.get(CaptureResult.SENSOR_SENSITIVITY)
                + ", focus " + r.get(CaptureResult.LENS_FOCUS_DISTANCE) + ", lens_state " + r.get(CaptureResult.LENS_STATE)
                + ", flash " + r.get(CaptureResult.FLASH_MODE) + ", frame_duration " + r.get(CaptureResult.SENSOR_FRAME_DURATION);
    }

    /** Receives a RAW burst on the camera thread. onFrame must copy what it needs: the Image is closed after it. */
    interface RawSink {
        void onPrimed(boolean settled, String note);

        void onFrame(int index, Image img, TotalCaptureResult res);

        /** The frames delivered so far do not count any more (a gap or a stale frame): drop them. */
        void onRestart(String why);

        void onDone();

        void onFailed(String why);
    }

    private static final class RawBurstRun {
        RawSink sink;
        List<FrameSpec> specs;
        int n, delivered, warmup, restarts;
        long lastTs, lastDurNs, firstBurstTs;  // firstBurstTs: the burst's first frame; older images are the preview's
        boolean uniform;                        // every request the same: any frame showing the settings counts
        String lastWarmup;                      // what a warm-up frame showed (why it did not count)
        final java.util.HashSet<Long> foreign = new java.util.HashSet<>();  // timestamps of preview-request frames
        final java.util.TreeMap<Long, Image> images = new java.util.TreeMap<>();
        final java.util.TreeMap<Long, TotalCaptureResult> results = new java.util.TreeMap<>();
    }

    /** A burst starts over when two kept frames are further apart than this many frame durations. */
    static final double RAW_GAP_FACTOR = 1.5;
    static final int RAW_MAX_RESTARTS = 3;
    /** RAW surface prepared (buffers allocated) and how long it took; the last burst's warm-up frames and restarts. */
    volatile boolean rawPrepared;
    volatile double rawPrepareMs = Double.NaN;
    volatile int lastBurstWarmup, lastBurstRestarts;
    private long rawPrepareNs;
    private Runnable rawAfterPrepare;
    private boolean rawStreamOk;  // the RAW surface may be targeted (prepared, or prepare unavailable)

    /** Largest RAW_SENSOR output size, null without RAW. */
    Size rawSize() {
        if (chars == null) return null;
        int[] caps = chars.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);
        if (!DeviceInfo.has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_RAW)) return null;
        StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        Size[] s = map == null ? null : map.getOutputSizes(ImageFormat.RAW_SENSOR);
        return pick(s, 0, Integer.MAX_VALUE);
    }

    /** The stream configuration's minimum frame duration for RAW16 at rawSize() (0 if unknown). */
    long rawMinFrameNs() {
        Size s = rawSize();
        StreamConfigurationMap map = chars == null ? null : chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        return s == null || map == null ? 0 : map.getOutputMinFrameDuration(ImageFormat.RAW_SENSOR, s);
    }

    boolean supportsRaw() {
        return rawSize() != null && manualSensor();
    }

    /** True while the session has the RAW stream. */
    boolean rawActive() {
        return rawReader != null && session != null;
    }

    /** Reconfigures the session with (or without) the full-size RAW16 stream, then runs ready on the camera thread. */
    void setRawMode(boolean on, Runnable ready) {
        handler.post(() -> {
            if (device == null) {
                rawMode = on;  // the next open configures for it (it stayed true: no photo stream after a reopen; #84)
                ready.run();
                return;
            }
            if (on == rawMode && (!on || rawReader != null)) {
                ready.run();
                return;
            }
            rawMode = on;
            afterConfigure = ready;
            configure(0, gen);
        });
    }

    /**
     * Captures specs as one captureBurst of RAW16 frames (with the preview). First the repeating request is set to the
     * first frame's exposure, ISO and focus, and the burst starts once the results show them with the lens stationary
     * (or after 2.5 s, reported through onPrimed). Exposures are rounded as the live controls are (anti-flicker).
     */
    /** G-TIME-4 clock of the last burst (elapsedRealtimeNanos): the request ("shutter"), the repeating burst set,
     *  and the last frame (image and result) received. */
    volatile long burstShutterNs, burstSubmitNs, burstLastFrameNs;

    private void setControlsTo(FrameSpec f) {
        controls.aeAuto = false;
        controls.exposureNs = f.exposureNs;
        controls.iso = f.iso;
        controls.torch = f.torch;
        if (!Float.isNaN(f.focusD) && manualFocus()) {
            controls.afAuto = false;
            controls.focusDiopters = f.focusD;
        }
    }

    /**
     * The live view takes a burst's first settings (manual exposure, ISO, focus, torch) ahead of the burst, so the
     * frames already in the pipeline when the shutter fires show them and count (a uniform burst).
     */
    void holdForBurst(FrameSpec f) {
        handler.post(() -> {
            setControlsTo(f);
            applyControlsNow();
        });
    }

    /** Live-view RAW images that mean the RAW stream is flowing (camera thread). */
    static final int RAW_FLOWING = 3;
    private Runnable rawFlowing;
    private int rawLiveImages;

    /**
     * Runs r on the camera thread once the live view has delivered RAW_FLOWING RAW images in a row since this call (the
     * RAW stream runs, so a burst starts with frames in flight), or after timeoutMs; at once without a RAW stream.
     */
    void whenRawFlowing(final Runnable r, long timeoutMs) {
        handler.post(() -> {
            if (rawReader == null || session == null) {
                r.run();
                return;
            }
            final java.util.concurrent.atomic.AtomicBoolean done = new java.util.concurrent.atomic.AtomicBoolean();
            final Runnable go = () -> {
                if (done.compareAndSet(false, true)) r.run();
            };
            rawLiveImages = 0;
            rawFlowing = go;
            handler.postDelayed(() -> {
                if (rawFlowing == go) {
                    rawFlowing = null;
                    notes.add("camera " + cameraId + ": RAW stream not flowing after " + timeoutMs + " ms");
                }
                go.run();
            }, timeoutMs);
        });
    }

    void rawBurst(final List<FrameSpec> specs, final RawSink sink) {
        burstShutterNs = SystemClock.elapsedRealtimeNanos();
        burstSubmitNs = burstLastFrameNs = 0;
        handler.post(() -> {
            if (session == null || rawReader == null) {
                sink.onFailed("RAW stream not configured");
                return;
            }
            if (burstRun != null || specs.isEmpty()) {
                sink.onFailed(specs.isEmpty() ? "empty burst" : "busy");
                return;
            }
            setControlsTo(specs.get(0));
            // No priming wait: the burst's requests replace the preview at once, and the frames already in flight count
            // as soon as their results show the first request's settings with the lens stationary (matchBurst); the
            // controls are set too so the live view holds the burst's settings afterwards.
            submitBurst(specs, sink);
        });
    }

    long appliedExposure(long ns) {
        long e = antiFlicker(ns, controls.flickerHz);
        Range<Long> er = exposureRange();
        return er == null ? e : Math.max(er.getLower(), Math.min(er.getUpper(), e));
    }

    int appliedIso(int iso) {
        Range<Integer> ir = isoRange();
        return ir == null ? iso : Math.max(ir.getLower(), Math.min(ir.getUpper(), iso));
    }

    private void submitBurst(List<FrameSpec> specs, RawSink sink) {
        if (session == null || rawReader == null) {
            sink.onFailed("session lost before the burst");
            return;
        }
        try {
            long minFrame = rawMinFrameNs();
            List<CaptureRequest> reqs = new ArrayList<>();
            for (int k = 0; k < specs.size(); k++) {
                FrameSpec f = specs.get(k);
                CaptureRequest.Builder b = baseRequest(CameraDevice.TEMPLATE_PREVIEW);
                long e = appliedExposure(f.exposureNs);
                b.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_OFF);
                b.set(CaptureRequest.SENSOR_EXPOSURE_TIME, e);
                b.set(CaptureRequest.SENSOR_SENSITIVITY, appliedIso(f.iso));
                b.set(CaptureRequest.SENSOR_FRAME_DURATION, Math.max(minFrame, e));
                if (!Float.isNaN(f.focusD) && manualFocus()) {
                    b.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF);
                    b.set(CaptureRequest.LENS_FOCUS_DISTANCE, Math.max(0f, Math.min(minFocusDiopters(), f.focusD)));
                }
                b.set(CaptureRequest.FLASH_MODE, f.torch && hasFlash() ? CaptureRequest.FLASH_MODE_TORCH
                        : CaptureRequest.FLASH_MODE_OFF);
                b.addTarget(rawReader.getSurface());
                addPreview(b);
                b.setTag(k);
                reqs.add(b.build());
            }
            RawBurstRun run = new RawBurstRun();
            run.sink = sink;
            run.specs = specs;
            run.uniform = true;
            for (FrameSpec f : specs) run.uniform &= f.sameAs(specs.get(0));
            run.n = reqs.size();
            burstRun = run;
            // A repeating burst, not captureBurst: on the SM-N950F a captureBurst taking over from the preview
            // request skipped sensor slots. The requests repeat until n consecutive frames are in (matchBurst).
            burstSubmitNs = SystemClock.elapsedRealtimeNanos();
            session.setRepeatingBurst(reqs, new CameraCaptureSession.CaptureCallback() {
                @Override
                public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
                    repeatingCb.onCaptureCompleted(s, r, res);  // live readouts carry on
                    if (burstRun != run) return;
                    Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
                    if (ts != null) {
                        if (!run.uniform && (run.firstBurstTs == 0 || ts < run.firstBurstTs)) run.firstBurstTs = ts;
                        run.results.put(ts, res);
                    }
                    matchBurst();
                }

                @Override
                public void onCaptureFailed(CameraCaptureSession s, CaptureRequest r, CaptureFailure f) {
                    if (burstRun == run) restartBurst(run, "frame " + r.getTag() + " failed (reason " + f.getReason() + ")");
                }

                @Override
                public void onCaptureBufferLost(CameraCaptureSession s, CaptureRequest r, Surface t, long frame) {
                    if (burstRun == run && t == rawReader.getSurface()) restartBurst(run, "RAW buffer lost, frame " + r.getTag());
                }
            }, handler);
            long budgetMs = 4000 + (RAW_MAX_RESTARTS + 2) * specs.size()
                    * Math.max(100, Math.max(minFrame, appliedExposure(specs.get(0).exposureNs)) / 500_000);
            handler.postDelayed(() -> {
                if (burstRun == run) failBurst("timeout: " + run.delivered + " of " + run.n + " frames, " + run.warmup
                        + " warm-up frames" + (run.lastWarmup == null ? "" : ", the last showed " + run.lastWarmup));
            }, budgetMs);
        } catch (CameraAccessException | RuntimeException e) {
            burstRun = null;
            applyControlsNow();
            sink.onFailed("burst: " + e.getMessage());
        }
    }

    /** True when a result shows the request's exposure (1 % or 20 us), ISO and, for a manual focus, its focus. */
    private boolean resultMatches(TotalCaptureResult res, FrameSpec f) {
        Long e = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer s = res.get(CaptureResult.SENSOR_SENSITIVITY);
        Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        long want = appliedExposure(f.exposureNs);
        boolean focusOk = Float.isNaN(f.focusD) || !manualFocus()
                || (fd != null && Math.abs(fd - Math.max(0f, Math.min(minFocusDiopters(), f.focusD))) <= 0.05f);
        Integer ls = res.get(CaptureResult.LENS_STATE);
        return e != null && Math.abs(e - want) <= Math.max(want / 100, 20_000) && s != null && s == appliedIso(f.iso)
                && focusOk && (ls == null || ls == CaptureResult.LENS_STATE_STATIONARY);
    }

    private void restartBurst(RawBurstRun run, String why) {
        if (burstRun != run) return;
        if (++run.restarts > RAW_MAX_RESTARTS) {
            failBurst("gave up after " + RAW_MAX_RESTARTS + " restarts: " + why);
            return;
        }
        if (run.delivered > 0) run.sink.onRestart(why);
        BurstProgress bp = burstProgress;
        if (bp != null && run.delivered > 0) bp.onProgress(0, run.n);
        run.delivered = 0;
        run.lastTs = 0;
    }

    private void onRawImage(ImageReader r) {
        Image img;
        try {
            img = r.acquireNextImage();
        } catch (IllegalStateException e) {
            return;
        }
        if (img == null) return;
        if (burstRun == null) {
            img.close();
            Runnable w = rawFlowing;
            if (w != null && ++rawLiveImages >= RAW_FLOWING) {
                rawFlowing = null;
                w.run();
            }
            return;
        }
        burstRun.images.put(img.getTimestamp(), img);
        matchBurst();
    }

    /**
     * Pairs RAW images with the burst's results in timestamp order. Frames before the first one whose result shows
     * request 0's settings are warm-up and closed; after that, frame k must be request k with its settings applied and
     * follow the previous one within RAW_GAP_FACTOR frame durations, or the burst starts over (RAW_MAX_RESTARTS).
     */
    private void matchBurst() {
        RawBurstRun run = burstRun;
        if (run == null) return;
        // RAW images of the preview request (RAW mode streams RAW all the time) are not the burst's
        java.util.Iterator<java.util.Map.Entry<Long, Image>> ii = run.images.entrySet().iterator();
        while (ii.hasNext()) {
            java.util.Map.Entry<Long, Image> e = ii.next();
            if (run.foreign.remove(e.getKey()) || (run.firstBurstTs != 0 && e.getKey() < run.firstBurstTs)) {
                e.getValue().close();
                ii.remove();
            }
        }
        while (!run.results.isEmpty() && burstRun == run) {
            java.util.Map.Entry<Long, TotalCaptureResult> e = run.results.firstEntry();
            long ts = e.getKey();
            // Results come in capture order: an image older than the oldest result left has lost its result (a failed
            // capture) and would hold one of the reader's 6 buffers until the burst ended (issue #104).
            while (!run.images.isEmpty() && run.images.firstKey() < ts) run.images.pollFirstEntry().getValue().close();
            Image img = run.images.remove(ts);
            if (img == null) {
                if (!run.images.isEmpty() && run.images.lastKey() > ts) {  // a newer image is here: this one is lost
                    run.results.pollFirstEntry();
                    if (run.delivered > 0) restartBurst(run, "RAW image of a frame lost");
                    continue;
                }
                break;
            }
            run.results.pollFirstEntry();
            TotalCaptureResult res = e.getValue();
            Object tag = res.getRequest().getTag();
            // A uniform burst takes any frame showing its settings, a preview frame in flight included; a bracket
            // takes its own requests in order (k is the request's index, -1 for a preview frame).
            int k = tag instanceof Integer ? (Integer) tag : -1;
            if (run.uniform) k = run.delivered;
            if (run.delivered > 0) {
                // consecutive frames only for a uniform burst: changing the exposure between frames stretches a
                // frame's slot on some sensors, which a bracket does not need to avoid
                boolean gap = run.uniform && ts - run.lastTs > RAW_GAP_FACTOR * Math.max(1, run.lastDurNs);
                boolean stale = k < 0 || k >= run.specs.size() || !resultMatches(res, run.specs.get(k));
                if (k != run.delivered || gap || stale) {
                    restartBurst(run, gap ? "gap of " + (ts - run.lastTs) / 1_000_000 + " ms before frame " + k
                            : k != run.delivered ? "frame " + k + " out of order"
                            : "frame " + k + " settings not applied (" + describe(res) + ")");
                    if (burstRun != run) {
                        img.close();
                        return;
                    }
                    if (run.uniform) k = 0;
                }
            }
            if (run.delivered == 0 && (k != 0 || !resultMatches(res, run.specs.get(0)))) {
                run.warmup++;
                if (run.warmup == 1 || run.warmup % 30 == 0) run.lastWarmup = describe(res);
                img.close();
                continue;
            }
            try {
                run.sink.onFrame(k, img, res);
            } catch (RuntimeException ex) {
                img.close();
                failBurst("frame handler: " + ex);
                return;
            }
            img.close();
            run.delivered++;
            BurstProgress bp = burstProgress;
            if (bp != null) bp.onProgress(run.delivered, run.n);
            run.lastTs = ts;
            Long d = res.get(CaptureResult.SENSOR_FRAME_DURATION);
            run.lastDurNs = d == null ? rawMinFrameNs() : d;
            if (run.delivered >= run.n) {
                burstLastFrameNs = SystemClock.elapsedRealtimeNanos();
                endBurst(run);
                run.sink.onPrimed(true, run.warmup + " warm-up frames, " + run.restarts + " restarts"
                        + (run.uniform ? "" : " (bracket)") + (run.lastWarmup == null ? "" : "; a warm-up frame showed " + run.lastWarmup));
                run.sink.onDone();
                return;
            }
        }
    }

    /** The burst is over: the preview request takes the stream back. */
    private void endBurst(RawBurstRun run) {
        burstRun = null;
        lastBurstWarmup = run.warmup;
        lastBurstRestarts = run.restarts;
        for (Image i : run.images.values()) i.close();
        run.images.clear();
        applyControlsNow();
    }

    private void failBurst(String why) {
        RawBurstRun run = burstRun;
        if (run == null) return;
        endBurst(run);
        run.sink.onFailed(why);
    }

    /** The FrameV1 header for a frame of this size from its capture result. */
    FrameHeader header(TotalCaptureResult res, int w, int h, int pixelFormat) {
        FrameHeader f = new FrameHeader();
        Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
        f.tSensorNs = ts == null ? 0 : ts;
        Long e = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        f.exposureNs = e == null ? 0 : e;
        Long d = res.get(CaptureResult.SENSOR_FRAME_DURATION);
        f.frameDurationNs = d == null ? 0 : d;
        Long skew = Build.VERSION.SDK_INT >= 23 ? res.get(CaptureResult.SENSOR_ROLLING_SHUTTER_SKEW) : null;
        f.skewNs = skew == null ? 0 : skew;
        f.frameNumber = res.getFrameNumber();
        Integer iso = res.get(CaptureResult.SENSOR_SENSITIVITY);
        f.iso = iso == null ? 0 : iso;
        Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        f.focusDiopters = fd == null ? 0 : fd;
        Float fl = res.get(CaptureResult.LENS_FOCAL_LENGTH);
        f.focalMm = fl == null ? (float) DeviceInfo.focalMm(chars) : fl;
        Float ap = res.get(CaptureResult.LENS_APERTURE);
        f.aperture = ap == null ? 0 : ap;
        f.width = w;
        f.height = h;
        f.rowStride = w;
        f.pixelFormat = pixelFormat;
        f.payloadBytes = pixelFormat == FrameHeader.PIX_NV21 ? FrameHeader.nv21Bytes(w, h)
                : pixelFormat == FrameHeader.PIX_Y8 ? w * h : 0;
        Integer ls = res.get(CaptureResult.LENS_STATE);
        f.lensState = ls == null ? FrameHeader.LENS_UNKNOWN
                : ls == CaptureResult.LENS_STATE_MOVING ? FrameHeader.LENS_MOVING : FrameHeader.LENS_STATIONARY;
        BlackLevelPattern bl = chars.get(CameraCharacteristics.SENSOR_BLACK_LEVEL_PATTERN);
        float[] dyn = Build.VERSION.SDK_INT >= 28 ? res.get(CaptureResult.SENSOR_DYNAMIC_BLACK_LEVEL) : null;
        for (int i = 0; i < 4; i++)
            f.blackLevel[i] = dyn != null && dyn.length == 4 ? dyn[i]
                    : bl != null ? bl.getOffsetForIndex(i % 2, i / 2) : 0;
        RggbChannelVector g = res.get(CaptureResult.COLOR_CORRECTION_GAINS);
        if (g != null) {
            f.wbGains[0] = g.getRed();
            f.wbGains[1] = g.getGreenEven();
            f.wbGains[2] = g.getGreenOdd();
            f.wbGains[3] = g.getBlue();
        }
        int flags = 0;
        Integer fm = res.get(CaptureResult.FLASH_MODE);
        if (fm != null && fm == CaptureResult.FLASH_MODE_TORCH) flags |= FrameHeader.FLAG_TORCH;
        Integer fs = res.get(CaptureResult.FLASH_STATE);
        if (fs != null && fs == CaptureResult.FLASH_STATE_FIRED) flags |= FrameHeader.FLAG_FLASH_FIRED;
        Integer aes = res.get(CaptureResult.CONTROL_AE_STATE);
        if (aes != null && aes == CaptureResult.CONTROL_AE_STATE_LOCKED) flags |= FrameHeader.FLAG_AE_LOCKED;
        Integer aem = res.get(CaptureResult.CONTROL_AE_MODE);
        if (aem != null && aem == CaptureResult.CONTROL_AE_MODE_OFF) flags |= FrameHeader.FLAG_MANUAL_EXPOSURE;
        Integer afm = res.get(CaptureResult.CONTROL_AF_MODE);
        if (afm != null && afm == CaptureResult.CONTROL_AF_MODE_OFF && f.lensState != FrameHeader.LENS_MOVING
                && Math.abs(f.focusDiopters - controls.focusDiopters) <= 0.05f) flags |= FrameHeader.FLAG_FOCUS_HELD;
        Integer om = res.get(CaptureResult.LENS_OPTICAL_STABILIZATION_MODE);
        if (om != null && om == CaptureResult.LENS_OPTICAL_STABILIZATION_MODE_ON) flags |= FrameHeader.FLAG_OIS_ON;
        // what this frame's own request asked for (an interleave lights one request in a burst)
        Integer rqf = res.getRequest().get(CaptureRequest.FLASH_MODE);
        if (rqf != null && rqf == CaptureRequest.FLASH_MODE_TORCH) flags |= FrameHeader.FLAG_LIT_REQUESTED;
        f.flags = flags;
        Integer tsrc = chars.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE);
        f.timestampSource = tsrc != null && tsrc == CameraMetadata.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME ? 1 : 0;
        f.gyroNorm = gyro == null ? Float.NaN : gyro.normAt(f.tSensorNs + f.exposureNs / 2 + f.skewNs / 2);
        return f;
    }

    private void closeSession() {
        if (session != null) {
            try {
                session.close();
            } catch (RuntimeException ignored) {
            }
            session = null;
        }
        if (analysisReader != null) {
            synchronized (analysisLock) {  // not while the analysis thread reads one of its images
                analysisReader.close();
            }
            analysisReader = null;
        }
        if (photoReader != null) {
            photoReader.close();
            photoReader = null;
        }
        if (rawReader != null) {
            rawReader.close();
            rawReader = null;
        }
        if (burstRun != null) failBurst("session closed");
        primeCheck = null;
    }

    private void closeDevice() {
        closeSession();
        if (device != null) {
            device.close();
            device = null;
        }
    }

    /**
     * After close or loss (camera thread): the next open configures the photo streams, not RAW, and whatever waited on a
     * RAW reconfigure or prepare runs now and finds no camera, as setRawMode's ready does without a device. rawMode used
     * to stay true, so a reopened camera had no photo stream ("photo: camera not ready"), and a waiting callback ran
     * on the next open's session or, for a prepare, never (issue #84).
     */
    private void resetRawMode() {
        rawMode = false;
        rawFlowing = null;
        Runnable a = afterConfigure, p = rawAfterPrepare;
        afterConfigure = null;
        rawAfterPrepare = null;
        if (a != null) a.run();
        if (p != null) p.run();
    }

    /** Closes the camera (keeps the thread for a later open()). */
    void close() {
        handler.post(() -> {
            gen++;
            closeDevice();
            resetRawMode();
            if (previewSurface != null) {
                previewSurface.release();
                previewSurface = null;
            }
            abandonSearch();
            failPhoto("closed");
        });
    }

    void shutdown() {
        close();
        handler.post(thread::quitSafely);
        analysisThread.quitSafely();
    }

    static String describe(Size s) {
        return s == null ? "none" : s.getWidth() + "x" + s.getHeight();
    }

    @Override
    public String toString() {
        return "camera " + cameraId + " preview " + describe(previewSize) + " photo " + describe(photoSize)
                + (photoJpeg ? " (jpeg)" : " (yuv)") + " config " + configLevel + " notes " + Arrays.toString(notes.toArray());
    }
}
