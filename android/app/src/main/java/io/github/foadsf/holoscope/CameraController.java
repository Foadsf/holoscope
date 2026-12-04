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
 *     <li>preview + JPEG.</li>
 * </ol>
 * All Camera2 work runs on one handler thread.
 */
final class CameraController {
    private static final String TAG = "holoscope.cam";

    /** Live control state; written by the UI, applied by applyControls(). */
    static final class Controls {
        volatile boolean afAuto = true;
        volatile float focusDiopters = 0;
        volatile boolean aeAuto = true;
        volatile long exposureNs = 10_000_000;
        volatile int iso = 100;
        volatile boolean torch;
        volatile float zoom = 1f;
        volatile boolean ois;
        volatile int flickerHz = 50;   // 0: off; manual exposures ≥ one flicker period are rounded to a multiple
        volatile float evComp;         // AE compensation in EV (auto exposure only)
    }

    interface Listener {
        void onOpened(CameraController c);

        void onResult(TotalCaptureResult r);

        void onError(String message);
    }

    interface PhotoCallback {
        void onPhoto(Photo p);

        void onFailed(String reason);
    }

    interface FocusSearchCallback {
        void onDone(double peakDiopters, float[] steps, double[] scores);
    }

    /** One RAW_SENSOR frame of a burst, still open in the RAW reader, with its capture result and what was asked. */
    static final class RawFrame {
        Image image;
        TotalCaptureResult result;
        long requestedExposureNs, requestedFrameDurationNs;
        long imageArrivalNs, resultArrivalNs;  // elapsedRealtimeNanos when the image and the result reached the app
        int requestedIso;
        float requestedFocusD;
    }

    interface RawCallback {
        /** Frames in capture order; the receiver closes them with releaseRaw() when done. */
        void onBurst(java.util.List<RawFrame> frames, long shutterNs);

        void onFailed(String reason);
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
    private final HandlerThread analysisThread = new HandlerThread("analysis");
    private final Handler analysisHandler;
    private final Object analysisLock = new Object();
    final Handler handler;
    private final GyroRing gyro;

    private SurfaceTexture previewTexture;
    private Surface previewSurface;
    private CameraDevice device;
    private CameraCaptureSession session;
    private ImageReader analysisReader, photoReader, rawReader;
    private boolean rawMode;
    private Runnable onSessionReady;
    private volatile int rawHeld;  // frames handed out and not yet released
    private ImageReader rawReaderRetired;  // closed by releaseRaw() once nothing is held
    private CameraCharacteristics chars;
    private String cameraId;
    private Size previewSize, photoSize;
    private boolean photoJpeg;
    private int configLevel = -1;
    private List<CameraChooser.Lens> ranked = new ArrayList<>();
    private int lensIndex;
    private final List<String> notes = new ArrayList<>();
    private int verifiedResults;
    private int gen;
    private boolean verified;
    private volatile TotalCaptureResult lastResult;
    private volatile double lastFocusScore = -1, lastMeanLuma = -1, lastClipped = -1;
    private volatile int analysisFrames;

    private PhotoCallback pendingPhoto;
    private Photo pendingFrame;

    private FocusSearchCallback searchCb;
    private float[] searchSteps;
    private double[] searchScores;
    private int searchIdx, searchSamples;
    private long searchStepT0;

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

    TotalCaptureResult lastResult() {
        return lastResult;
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
            closeDevice();
            if (previewSurface != null && previewTexture != texture) {
                previewSurface.release();
                previewSurface = null;
            }
            previewTexture = texture;
            notes.clear();
            try {
                ranked = demoteFailed(CameraChooser.rank(DeviceInfo.lenses(cm)));
            } catch (CameraAccessException | RuntimeException e) {
                listener.onError("camera list: " + e.getMessage());
                return;
            }
            if (ranked.isEmpty()) {
                listener.onError("no camera");
                return;
            }
            lensIndex = 0;
            if (preferId != null)
                for (int i = 0; i < ranked.size(); i++) if (ranked.get(i).id.equals(preferId)) lensIndex = i;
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
        return String.format(java.util.Locale.US, "%.3f/%.4f/%.2f", l.focalMm, l.pitchUm, l.minFocusDiopters);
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

    @SuppressLint("MissingPermission")
    private void openLens(final int g) {
        if (g != gen) return;
        closeDevice();
        if (lensIndex >= ranked.size()) {
            listener.onError("no camera could stream: " + notes);
            return;
        }
        cameraId = ranked.get(lensIndex).id;
        try {
            chars = cm.getCameraCharacteristics(cameraId);
            chooseSizes();
            cm.openCamera(cameraId, new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice d) {
                    if (g != gen) {
                        d.close();
                        return;
                    }
                    device = d;
                    configure(0, g);
                }

                @Override
                public void onDisconnected(CameraDevice d) {
                    d.close();
                    if (device == d) device = null;
                }

                @Override
                public void onError(CameraDevice d, int error) {
                    d.close();
                    if (device == d) device = null;
                    if (g == gen) fallback("camera " + cameraId + " error " + error, g, false);
                }
            }, handler);
        } catch (CameraAccessException | RuntimeException e) {
            fallback("camera " + cameraId + ": " + e.getMessage(), g, false);
        }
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

    private void configure(int level, final int g) {
        if (g != gen) return;
        configLevel = level;
        closeSession();
        if (level > 2) {
            fallback("camera " + cameraId + ": no stream configuration accepted", g, true);
            return;
        }
        previewTexture.setDefaultBufferSize(previewSize.getWidth(), previewSize.getHeight());
        if (previewSurface == null) previewSurface = new Surface(previewTexture);
        List<Surface> outs = new ArrayList<>();
        outs.add(previewSurface);
        StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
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
        if (rawMode) {
            Size rs = pick(map.getOutputSizes(ImageFormat.RAW_SENSOR), aspect, Integer.MAX_VALUE);
            if (rs == null) {
                rawMode = false;
                notes.add("camera " + cameraId + ": no RAW_SENSOR stream");
            } else {
                rawReader = ImageReader.newInstance(rs.getWidth(), rs.getHeight(), ImageFormat.RAW_SENSOR, RAW_IMAGES);
                rawReader.setOnImageAvailableListener(this::onRawImage, handler);
                outs.add(rawReader.getSurface());
            }
        }
        photoJpeg = level >= 1;
        Size ps = rawMode ? null : photoJpeg ? pick(map.getOutputSizes(ImageFormat.JPEG), aspect, Integer.MAX_VALUE)
                : pick(map.getOutputSizes(ImageFormat.YUV_420_888), aspect, Integer.MAX_VALUE);
        if (ps != null) {
            photoSize = ps;
            photoReader = ImageReader.newInstance(ps.getWidth(), ps.getHeight(),
                    photoJpeg ? ImageFormat.JPEG : ImageFormat.YUV_420_888, 2);
            photoReader.setOnImageAvailableListener(this::onPhotoImage, handler);
            outs.add(photoReader.getSurface());
        }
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
                    rawStreamOk = rawReader != null && Build.VERSION.SDK_INT < 23;  // prepare() first where it exists
                    java.util.Arrays.fill(cbTotalNs, 0);
                    java.util.Arrays.fill(cbMaxNs, 0);
                    java.util.Arrays.fill(cbCount, 0);
                    if (rawReader != null && Build.VERSION.SDK_INT >= 23) {
                        // RAW buffers are 24 MB; allocated lazily they cost sensor slots in the first burst
                        rawPrepareNs = SystemClock.elapsedRealtimeNanos();
                        rawPrepared = false;
                        rawPrepareMs = Double.NaN;
                        try {
                            s.prepare(rawReader.getSurface());
                            final Runnable ready = onSessionReady;
                            onSessionReady = null;
                            rawReadyAfterPrepare = ready;
                            handler.postDelayed(() -> {
                                if (rawReadyAfterPrepare == ready && ready != null) {
                                    rawReadyAfterPrepare = null;
                                    notes.add("camera " + cameraId + ": RAW prepare did not finish in 5 s");
                                    rawStreamOk = true;
                                    applyControlsNow();
                                    ready.run();
                                }
                            }, 5000);
                        } catch (CameraAccessException | RuntimeException e) {
                            notes.add("camera " + cameraId + ": RAW prepare failed: " + e.getMessage());
                            rawStreamOk = true;
                        }
                    }
                    applyControlsNow();
                    Runnable ready = onSessionReady;
                    onSessionReady = null;
                    if (ready != null) ready.run();
                    final String id = cameraId;
                    handler.postDelayed(() -> {
                        if (!verified && g == gen && id.equals(cameraId))
                            fallback("camera " + id + ": no valid capture results", g, true);
                    }, 3000);
                }

                @Override
                public void onSurfacePrepared(CameraCaptureSession s, Surface surface) {
                    if (g != gen || rawReader == null || surface != rawReader.getSurface()) return;
                    rawPrepared = true;
                    rawPrepareMs = (SystemClock.elapsedRealtimeNanos() - rawPrepareNs) / 1e6;
                    rawStreamOk = true;
                    applyControlsNow();
                    Runnable ready = rawReadyAfterPrepare;
                    rawReadyAfterPrepare = null;
                    if (ready != null) ready.run();
                }

                @Override
                public void onConfigureFailed(CameraCaptureSession s) {
                    if (g != gen) return;
                    notes.add("camera " + cameraId + ": stream set " + configLevel + (rawMode ? " with RAW" : "")
                            + " refused");
                    if (rawMode) {  // RAW is optional: drop it, keep the camera
                        rawMode = false;
                        configure(configLevel, g);
                        return;
                    }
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
        b.set(CaptureRequest.SCALER_CROP_REGION, cropRegion(c.zoom));
        // No sharpening: edge enhancement would raise the measured MTF and draw halos on edges being measured.
        int[] edge = chars.get(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES);
        if (DeviceInfo.has(edge, CaptureRequest.EDGE_MODE_OFF)) b.set(CaptureRequest.EDGE_MODE, CaptureRequest.EDGE_MODE_OFF);
        return b;
    }

    /** Exposure rounded down to a whole number of flicker half-periods (10 ms at 50 Hz) when at least one fits. */
    static long antiFlicker(long exposureNs, int mainsHz) {
        if (mainsHz <= 0) return exposureNs;
        long period = 1_000_000_000L / (2L * mainsHz);
        return exposureNs >= period ? (exposureNs / period) * period : exposureNs;
    }

    Rect cropRegion(float zoom) {
        Rect a = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE);
        if (a == null) return null;
        float z = Math.max(1f, Math.min(maxZoom(), zoom));
        int w = Math.round(a.width() / z), h = Math.round(a.height() / z);
        int x = a.left + (a.width() - w) / 2, y = a.top + (a.height() - h) / 2;
        return new Rect(x & ~1, y & ~1, (x & ~1) + (w & ~1), (y & ~1) + (h & ~1));
    }

    private void applyControlsNow() {
        if (session == null || device == null || rawCb != null) return;  // a RAW burst owns the repeating request
        try {
            CaptureRequest.Builder b = baseRequest(CameraDevice.TEMPLATE_PREVIEW);
            b.addTarget(previewSurface);
            if (analysisReader != null) b.addTarget(analysisReader.getSurface());
            // RAW mode streams RAW all the time (frames are dropped until a burst wants them): a burst then starts
            // with the frames already in the pipeline instead of waiting for them to drain.
            if (rawReader != null && rawStreamOk) b.addTarget(rawReader.getSurface());
            session.setRepeatingRequest(b.build(), repeatingCb, handler);
        } catch (CameraAccessException | RuntimeException e) {
            listener.onError("request: " + e.getMessage());
        }
    }

    private final CameraCaptureSession.CaptureCallback repeatingCb = new CameraCaptureSession.CaptureCallback() {
        @Override
        public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
            final long t0 = SystemClock.elapsedRealtimeNanos();
            try {
                completed(res);
            } finally {
                cbTime(1, t0);
            }
        }

        private void completed(TotalCaptureResult res) {
            lastResult = res;
            if (!verified) {
                Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
                Long exp = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
                boolean ok = ts != null && ts > 0 && (!manualSensor() || (exp != null && exp > 0));
                if (ok && ++verifiedResults >= 5) {
                    verified = true;
                    remember(cameraId, null);
                    listener.onOpened(CameraController.this);
                }
            }
            listener.onResult(res);
            if (rawCb != null && res.get(CaptureResult.SENSOR_TIMESTAMP) != null) {  // a RAW burst is collecting
                rawResults.add(res);
                rawResultArrival.put(res, SystemClock.elapsedRealtimeNanos());
                matchRaw();
            }
        }
    };

    /**
     * Focus and exposure statistics of an analysis frame, computed on the analysis thread: at ~36 ms per frame on the
     * camera thread they delayed capture results and RAW bursts (docs/RAW.md). The lock keeps the reader from being
     * closed while its image is read.
     */
    private void onAnalysis(ImageReader r) {
        final double fs, mean, clip;
        synchronized (analysisLock) {
            Image img;
            try {
                img = r.acquireLatestImage();
            } catch (IllegalStateException e) {
                return;
            }
            if (img == null) return;
            try {
                Image.Plane y = img.getPlanes()[0];
                int w = img.getWidth(), h = img.getHeight(), stride = y.getRowStride();
                ByteBuffer buf = y.getBuffer();
                if (!buf.isDirect() || y.getPixelStride() != 1 || !Native.LOADED) return;
                fs = Native.focusScore(buf, w, h, stride, w * 3 / 8, h * 3 / 8, w * 5 / 8, h * 5 / 8);
                double[] st = Native.lumaStats(buf, w, h, stride);
                mean = st[0];
                clip = st[1];
            } catch (IllegalStateException e) {  // the reader closed under us
                return;
            } finally {
                img.close();
            }
        }
        handler.post(() -> {
            final long t0 = SystemClock.elapsedRealtimeNanos();
            lastFocusScore = fs;
            lastMeanLuma = mean;
            lastClipped = clip;
            analysisFrames++;
            stepSearch();
            cbTime(2, t0);
        });
    }

    /** Steps the lens through [lo, hi] diopters, scores the centre on each, fits the peak and parks the lens there. */
    void focusSearch(float lo, float hi, int n, FocusSearchCallback cb) {
        handler.post(() -> {
            if (!manualFocus() || analysisReader == null) {
                cb.onDone(Double.NaN, new float[0], new double[0]);
                return;
            }
            searchSteps = FocusSearch.steps(lo, hi, n);
            searchScores = new double[searchSteps.length];
            searchIdx = 0;
            searchSamples = 0;
            searchCb = cb;
            controls.afAuto = false;
            controls.focusDiopters = searchSteps[0];
            searchStepT0 = SystemClock.elapsedRealtime();
            applyControlsNow();
        });
    }

    private void stepSearch() {
        if (searchCb == null) return;
        TotalCaptureResult res = lastResult;
        Float fd = res == null ? null : res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        Integer ls = res == null ? null : res.get(CaptureResult.LENS_STATE);
        boolean settled = fd != null && Math.abs(fd - searchSteps[searchIdx]) <= 0.05f
                && (ls == null || ls != CaptureResult.LENS_STATE_MOVING);
        long age = SystemClock.elapsedRealtime() - searchStepT0;
        if (!settled && age < 400) return;
        if (age < 70) return;  // at least two frames after the request
        searchScores[searchIdx] += lastFocusScore;
        if (++searchSamples < 2) return;
        searchScores[searchIdx] /= searchSamples;
        searchSamples = 0;
        if (++searchIdx < searchSteps.length) {
            controls.focusDiopters = searchSteps[searchIdx];
            searchStepT0 = SystemClock.elapsedRealtime();
            applyControlsNow();
            return;
        }
        double peak = FocusSearch.peak(searchSteps, searchScores);
        FocusSearchCallback cb = searchCb;
        searchCb = null;
        if (!Double.isNaN(peak)) controls.focusDiopters = (float) peak;
        applyControlsNow();
        cb.onDone(peak, searchSteps, searchScores);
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
                b.addTarget(previewSurface);
                int[] nr = chars.get(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES);
                if (DeviceInfo.has(nr, CaptureRequest.NOISE_REDUCTION_MODE_HIGH_QUALITY))
                    b.set(CaptureRequest.NOISE_REDUCTION_MODE, CaptureRequest.NOISE_REDUCTION_MODE_HIGH_QUALITY);
                if (photoJpeg) b.set(CaptureRequest.JPEG_QUALITY, (byte) 100);
                pendingPhoto = cb;
                pendingFrame = new Photo();
                pendingFrame.shutterNs = SystemClock.elapsedRealtimeNanos();
                session.capture(b.build(), new CameraCaptureSession.CaptureCallback() {
                    @Override
                    public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
                        if (pendingFrame == null) return;
                        pendingFrame.result = res;
                        maybeDeliverPhoto();
                    }

                    @Override
                    public void onCaptureFailed(CameraCaptureSession s, CaptureRequest r, CaptureFailure f) {
                        failPhoto("capture failed (reason " + f.getReason() + ")");
                    }
                }, handler);
                handler.postDelayed(() -> {
                    if (pendingPhoto == cb) failPhoto("timeout");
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

    private void maybeDeliverPhoto() {
        Photo p = pendingFrame;
        if (p == null || p.result == null || (p.nv21 == null && p.jpeg == null)) return;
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
        f.payloadBytes = pixelFormat == FrameHeader.PIX_NV21 ? FrameHeader.nv21Bytes(w, h) : 0;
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
        if (controls.torch) flags |= FrameHeader.FLAG_LIT_REQUESTED;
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
            if (rawHeld > 0) rawReaderRetired = rawReader;  // frames still being written: close it after them
            else rawReader.close();
            rawReader = null;
        }
        rawPending = null;
    }

    // ---------------------------------------------------------------- RAW burst

    /** Burst frames held at most, plus room for the frames still in the pipeline when a burst ends. */
    static final int RAW_MAX_BURST = 8, RAW_IMAGES = RAW_MAX_BURST + 4;
    /** A burst starts over when two kept frames are further apart than this many frame durations. */
    static final double RAW_GAP_FACTOR = 1.5;
    static final int RAW_MAX_RESTARTS = 3;
    private RawCallback rawCb;
    private java.util.List<RawFrame> rawPending;
    private final java.util.Map<Long, Image> rawImages = new java.util.HashMap<>();
    private final java.util.Map<Long, Long> rawArrival = new java.util.HashMap<>();
    private final java.util.Map<TotalCaptureResult, Long> rawResultArrival = new java.util.IdentityHashMap<>();
    volatile long rawShutterNsPublic;
    private final java.util.ArrayDeque<TotalCaptureResult> rawResults = new java.util.ArrayDeque<>();
    private long rawShutterNs;
    private long rqExp, rqDur;
    private int rqIso, rqN;
    private float rqFocus;
    private boolean rqFocusManual;
    volatile int rawWarmupFrames, rawRestarts;
    /** What the first and the last warm-up frame carried: why they did not count. */
    volatile String rawWarmupFirst, rawWarmupLast;
    volatile boolean rawPrepared;
    volatile double rawPrepareMs = Double.NaN;
    private long rawPrepareNs;
    private Runnable rawReadyAfterPrepare;
    private boolean rawStreamOk;  // the RAW surface may be targeted (prepared, or prepare unavailable)

    boolean rawMode() {
        return rawMode && rawReader != null;
    }

    Size rawSize() {
        return rawReader == null ? null : new Size(rawReader.getWidth(), rawReader.getHeight());
    }

    /** Reconfigures the session with (on) or without (off) a full-size RAW_SENSOR stream; ready runs once it is live. */
    void setRawMode(boolean on, Runnable ready) {
        handler.post(() -> {
            if (device == null) {
                if (ready != null) ready.run();
                return;
            }
            rawMode = on;
            onSessionReady = ready;
            configure(Math.max(0, configLevel), gen);
        });
    }

    /** Burst options (docs/RAW.md): draw the burst on the preview too; ask for the lens shading map. */
    volatile boolean rawWithPreview = true, rawShadingMap = false;

    long rawMinFrameDurationNs() {
        StreamConfigurationMap map = chars == null ? null : chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        return map == null || rawSize() == null ? 0 : map.getOutputMinFrameDuration(ImageFormat.RAW_SENSOR, rawSize());
    }

    long rawStallDurationNs() {
        StreamConfigurationMap map = chars == null ? null : chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        return map == null || rawSize() == null ? 0 : map.getOutputStallDuration(ImageFormat.RAW_SENSOR, rawSize());
    }

    /**
     * n consecutive RAW frames with identical manual settings: the live manual exposure, or the auto exposure's current
     * values locked; focus held at its current distance; frame duration the shortest the RAW stream allows. The RAW
     * request runs as the repeating request (a captureBurst on this phone skipped sensor slots when it took over from
     * the preview request, docs/RAW.md). Frames count once their capture result shows the requested exposure,
     * sensitivity and (manual) focus; a gap of more than RAW_GAP_FACTOR frame durations between kept frames starts the
     * burst over, at most RAW_MAX_RESTARTS times. rawWarmupFrames and rawRestarts say what it took.
     */
    volatile double rawPostDelayMs, rawSetRepeatingMs;
    /** Camera-thread time per callback kind while a RAW burst runs: raw image, repeating result, analysis. */
    final long[] cbTotalNs = new long[3], cbMaxNs = new long[3];
    final int[] cbCount = new int[3];

    private void cbTime(int k, long t0) {
        if (rawReader == null) return;  // RAW mode only, from its session start to the burst's end
        long d = SystemClock.elapsedRealtimeNanos() - t0;
        cbTotalNs[k] += d;
        cbCount[k]++;
        if (d > cbMaxNs[k]) cbMaxNs[k] = d;
    }

    void rawBurst(int n, RawCallback cb) {
        final long tCall = SystemClock.elapsedRealtimeNanos();
        handler.post(() -> {
            rawPostDelayMs = (SystemClock.elapsedRealtimeNanos() - tCall) / 1e6;
            if (session == null || rawReader == null) {
                cb.onFailed("RAW stream not configured");
                return;
            }
            if (rawCb != null || rawHeld > 0) {
                cb.onFailed("busy");
                return;
            }
            if (n < 1 || n > RAW_MAX_BURST) {
                cb.onFailed("burst length must be 1.." + RAW_MAX_BURST);
                return;
            }
            TotalCaptureResult last = lastResult;
            Long e0 = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Integer i0 = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
            Float f0 = last == null ? null : last.get(CaptureResult.LENS_FOCUS_DISTANCE);
            long exp = controls.aeAuto ? (e0 == null ? 10_000_000L : e0) : controls.exposureNs;
            int iso = controls.aeAuto ? (i0 == null ? 100 : i0) : controls.iso;
            float focus = controls.afAuto ? (f0 == null ? 0f : f0) : controls.focusDiopters;
            long dur = Math.max(rawMinFrameDurationNs(), exp);
            try {
                CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
                b.addTarget(rawReader.getSurface());
                if (rawWithPreview) b.addTarget(previewSurface);
                b.set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO);
                b.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_OFF);
                b.set(CaptureRequest.SENSOR_EXPOSURE_TIME, exp);
                b.set(CaptureRequest.SENSOR_SENSITIVITY, iso);
                b.set(CaptureRequest.SENSOR_FRAME_DURATION, dur);
                rqFocusManual = manualFocus();
                if (rqFocusManual) {
                    b.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF);
                    b.set(CaptureRequest.LENS_FOCUS_DISTANCE, focus);
                }
                b.set(CaptureRequest.FLASH_MODE, controls.torch ? CaptureRequest.FLASH_MODE_TORCH
                        : CaptureRequest.FLASH_MODE_OFF);
                if (rawShadingMap)
                    b.set(CaptureRequest.STATISTICS_LENS_SHADING_MAP_MODE,
                            CaptureRequest.STATISTICS_LENS_SHADING_MAP_MODE_ON);
                drainRaw();
                rawCb = cb;
                rawPending = new ArrayList<>();
                rqExp = exp;
                rqDur = dur;
                rqIso = iso;
                rqFocus = focus;
                rqN = n;
                rawWarmupFrames = 0;
                rawRestarts = 0;
                rawWarmupFirst = rawWarmupLast = null;
                rawShutterNs = tCall;
                final long tSet = SystemClock.elapsedRealtimeNanos();
                session.setRepeatingRequest(b.build(), new CameraCaptureSession.CaptureCallback() {
                    @Override
                    public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
                        repeatingCb.onCaptureCompleted(s, r, res);  // live readouts, and the burst's frames
                    }

                    @Override
                    public void onCaptureFailed(CameraCaptureSession s, CaptureRequest r, CaptureFailure f) {
                        if (rawCb != null) restartRaw("capture failed (reason " + f.getReason() + ")");
                    }

                    @Override
                    public void onCaptureBufferLost(CameraCaptureSession s, CaptureRequest r, Surface target,
                                                    long frameNumber) {
                        if (rawCb != null && rawReader != null && target == rawReader.getSurface())
                            restartRaw("RAW buffer lost");
                    }
                }, handler);
                rawSetRepeatingMs = (SystemClock.elapsedRealtimeNanos() - tSet) / 1e6;
                handler.postDelayed(() -> {
                    if (rawCb == cb) failRaw("RAW burst timeout");
                }, 6000);
            } catch (CameraAccessException | RuntimeException e) {
                failRaw(String.valueOf(e.getMessage()));
            }
        });
    }

    /** Latest timestamp of a RAW image closed outside a burst: results up to it have no image any more. */
    private long rawClosedTs = Long.MIN_VALUE;

    /** Closes every RAW image not handed out. */
    private void drainRaw() {
        for (java.util.Map.Entry<Long, Image> e : rawImages.entrySet()) {
            rawClosedTs = Math.max(rawClosedTs, e.getKey());
            e.getValue().close();
        }
        rawImages.clear();
        rawResults.clear();
        rawArrival.clear();
        rawResultArrival.clear();
        if (rawReader == null) return;
        while (true) {
            Image img;
            try {
                img = rawReader.acquireNextImage();
            } catch (IllegalStateException e) {
                return;
            }
            if (img == null) return;
            rawClosedTs = Math.max(rawClosedTs, img.getTimestamp());
            img.close();
        }
    }

    private void onRawImage(ImageReader r) {
        final long t0 = SystemClock.elapsedRealtimeNanos();
        try {
            onRawImageImpl(r);
        } finally {
            cbTime(0, t0);
        }
    }

    private void onRawImageImpl(ImageReader r) {
        while (true) {
            Image img;
            try {
                img = r.acquireNextImage();
            } catch (IllegalStateException e) {
                break;
            }
            if (img == null) break;
            if (rawCb == null) {
                rawClosedTs = Math.max(rawClosedTs, img.getTimestamp());
                img.close();
            } else {
                rawImages.put(img.getTimestamp(), img);
                rawArrival.put(img.getTimestamp(), SystemClock.elapsedRealtimeNanos());
            }
        }
        matchRaw();
    }

    private boolean settled(TotalCaptureResult res) {
        Long e = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer iso = res.get(CaptureResult.SENSOR_SENSITIVITY);
        Float fd = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
        if (e == null || iso == null || Math.abs(e - rqExp) > Math.max(1000, rqExp / 100) || iso != rqIso) return false;
        return !rqFocusManual || fd == null || Math.abs(fd - rqFocus) <= 0.05f;
    }

    /** Pairs RAW images with capture results in capture order, keeping settled frames until n are consecutive. */
    private void matchRaw() {
        while (rawCb != null && !rawResults.isEmpty()) {
            TotalCaptureResult res = rawResults.peek();
            long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
            if (ts <= rawClosedTs) {  // its image went before the burst began
                rawResults.poll();
                continue;
            }
            Image img = rawImages.remove(ts);
            if (img == null) {
                boolean later = false;
                for (java.util.Iterator<java.util.Map.Entry<Long, Image>> it = rawImages.entrySet().iterator();
                     it.hasNext(); ) {
                    java.util.Map.Entry<Long, Image> e = it.next();
                    if (e.getKey() < ts) {  // an image whose result never came
                        e.getValue().close();
                        it.remove();
                    } else {
                        later = true;
                    }
                }
                if (!later) return;  // this result's image is still on its way
                rawResults.poll();  // a later image arrived first: this result's RAW buffer is gone
                restartRaw("RAW frame missing");
                continue;
            }
            rawResults.poll();
            if (!settled(res)) {
                img.close();
                rawWarmupFrames++;
                rawWarmupLast = String.format(java.util.Locale.US, "exposure_ns=%s iso=%s focus_d=%s",
                        res.get(CaptureResult.SENSOR_EXPOSURE_TIME), res.get(CaptureResult.SENSOR_SENSITIVITY),
                        res.get(CaptureResult.LENS_FOCUS_DISTANCE));
                if (rawWarmupFirst == null) rawWarmupFirst = rawWarmupLast;
                if (!rawPending.isEmpty()) restartRaw("settings changed");
                continue;
            }
            if (!rawPending.isEmpty()) {
                long prev = rawPending.get(rawPending.size() - 1).image.getTimestamp();
                if (ts - prev > RAW_GAP_FACTOR * rqDur) {
                    restartRaw(String.format(java.util.Locale.US, "gap of %.1f ms", (ts - prev) / 1e6));
                    if (rawCb == null) {
                        img.close();
                        return;
                    }
                }
            }
            RawFrame f = new RawFrame();
            f.image = img;
            f.result = res;
            Long ia = rawArrival.remove(ts), ra = rawResultArrival.remove(res);
            f.imageArrivalNs = ia == null ? 0 : ia;
            f.resultArrivalNs = ra == null ? 0 : ra;
            f.requestedExposureNs = rqExp;
            f.requestedFrameDurationNs = rqDur;
            f.requestedIso = rqIso;
            f.requestedFocusD = rqFocus;
            rawPending.add(f);
            if (rawPending.size() >= rqN) {
                java.util.List<RawFrame> frames = rawPending;
                RawCallback cb = rawCb;
                rawCb = null;
                rawPending = null;
                rawHeld += frames.size();
                drainRaw();
                applyControlsNow();  // back to the preview request
                cb.onBurst(frames, rawShutterNs);
                return;
            }
        }
    }

    private void restartRaw(String why) {
        if (rawPending != null) for (RawFrame f : rawPending) f.image.close();
        if (rawPending != null) rawPending.clear();
        if (++rawRestarts > RAW_MAX_RESTARTS) failRaw("no " + rqN + " consecutive RAW frames after "
                + RAW_MAX_RESTARTS + " restarts (last: " + why + ")");
        else Log.i(TAG, "RAW burst restarted: " + why);
    }

    private void failRaw(String why) {
        RawCallback cb = rawCb;
        rawCb = null;
        if (rawPending != null) for (RawFrame f : rawPending) f.image.close();
        rawPending = null;
        drainRaw();
        applyControlsNow();
        if (cb != null) cb.onFailed(why);
    }

    /** Closes a frame handed out by rawBurst (any thread). */
    void releaseRaw(RawFrame f) {
        handler.post(() -> {
            if (f.image != null) {
                f.image.close();
                f.image = null;
                rawHeld--;
            }
            if (rawHeld <= 0 && rawReaderRetired != null) {
                rawReaderRetired.close();
                rawReaderRetired = null;
            }
        });
    }

    private void closeDevice() {
        closeSession();
        if (device != null) {
            device.close();
            device = null;
        }
    }

    /** Closes the camera (keeps the thread for a later open()). */
    void close() {
        handler.post(() -> {
            gen++;
            closeDevice();
            if (previewSurface != null) {
                previewSurface.release();
                previewSurface = null;
            }
            searchCb = null;
            failPhoto("closed");
        });
    }

    void shutdown() {
        close();
        handler.post(thread::quitSafely);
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
