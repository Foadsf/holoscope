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

    // RAW mode (capture engine): the session is preview + analysis + full-size RAW16 instead of the full-size YUV.
    private boolean rawMode;
    private ImageReader rawReader;
    private Runnable afterConfigure;
    private RawBurstRun burstRun;
    private Runnable primeCheck;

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
                analysisReader.setOnImageAvailableListener(this::onAnalysis, handler);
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
                    applyControlsNow();
                    Runnable after = afterConfigure;
                    afterConfigure = null;
                    if (after != null) after.run();
                    final String id = cameraId;
                    handler.postDelayed(() -> {
                        if (!verified && g == gen && id.equals(cameraId))
                            fallback("camera " + id + ": no valid capture results", g, true);
                    }, 3000);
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
        if (session == null || device == null) return;
        try {
            CaptureRequest.Builder b = baseRequest(CameraDevice.TEMPLATE_PREVIEW);
            b.addTarget(previewSurface);
            if (analysisReader != null) b.addTarget(analysisReader.getSurface());
            session.setRepeatingRequest(b.build(), repeatingCb, handler);
        } catch (CameraAccessException | RuntimeException e) {
            listener.onError("request: " + e.getMessage());
        }
    }

    private final CameraCaptureSession.CaptureCallback repeatingCb = new CameraCaptureSession.CaptureCallback() {
        @Override
        public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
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
            Runnable pc = primeCheck;
            if (pc != null) pc.run();
            listener.onResult(res);
        }
    };

    private void onAnalysis(ImageReader r) {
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
            lastFocusScore = Native.focusScore(buf, w, h, stride, w * 3 / 8, h * 3 / 8, w * 5 / 8, h * 5 / 8);
            double[] st = Native.lumaStats(buf, w, h, stride);
            lastMeanLuma = st[0];
            lastClipped = st[1];
            analysisFrames++;
            stepSearch();
        } finally {
            img.close();
        }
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
    }

    /** Receives a RAW burst on the camera thread. onFrame must copy what it needs: the Image is closed after it. */
    interface RawSink {
        void onPrimed(boolean settled, String note);

        void onFrame(int index, Image img, TotalCaptureResult res);

        void onDone();

        void onFailed(String why);
    }

    private static final class RawBurstRun {
        RawSink sink;
        int n, delivered;
        final java.util.Map<Long, Image> images = new java.util.HashMap<>();
        final java.util.Map<Long, TotalCaptureResult> results = new java.util.HashMap<>();
    }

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
    void rawBurst(final List<FrameSpec> specs, final RawSink sink) {
        handler.post(() -> {
            if (session == null || rawReader == null) {
                sink.onFailed("RAW stream not configured");
                return;
            }
            if (burstRun != null || specs.isEmpty()) {
                sink.onFailed(specs.isEmpty() ? "empty burst" : "busy");
                return;
            }
            final FrameSpec f0 = specs.get(0);
            controls.aeAuto = false;
            controls.exposureNs = f0.exposureNs;
            controls.iso = f0.iso;
            controls.torch = f0.torch;
            if (!Float.isNaN(f0.focusD) && manualFocus()) {
                controls.afAuto = false;
                controls.focusDiopters = f0.focusD;
            }
            applyControlsNow();
            final long t0 = SystemClock.elapsedRealtime();
            final long wantExp = appliedExposure(f0.exposureNs);
            final int wantIso = appliedIso(f0.iso);
            final int[] good = {0};
            primeCheck = () -> {
                TotalCaptureResult r = lastResult;
                Long e = r == null ? null : r.get(CaptureResult.SENSOR_EXPOSURE_TIME);
                Integer s = r == null ? null : r.get(CaptureResult.SENSOR_SENSITIVITY);
                Float fd = r == null ? null : r.get(CaptureResult.LENS_FOCUS_DISTANCE);
                Integer ls = r == null ? null : r.get(CaptureResult.LENS_STATE);
                boolean ok = e != null && Math.abs(e - wantExp) <= Math.max(wantExp / 100, 20_000) && s != null
                        && s == wantIso && (controls.afAuto || (fd != null && Math.abs(fd - controls.focusDiopters) <= 0.05f))
                        && (ls == null || ls == CaptureResult.LENS_STATE_STATIONARY);
                good[0] = ok ? good[0] + 1 : 0;
                long age = SystemClock.elapsedRealtime() - t0;
                if (good[0] >= 3 || age > 2500) {
                    primeCheck = null;
                    sink.onPrimed(good[0] >= 3, good[0] >= 3 ? "settled after " + age + " ms"
                            : "not settled after " + age + " ms: exposure " + e + " iso " + s + " focus " + fd
                            + " lens_state " + ls);
                    submitBurst(specs, sink);
                }
            };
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
                b.addTarget(previewSurface);
                b.setTag(k);
                reqs.add(b.build());
            }
            RawBurstRun run = new RawBurstRun();
            run.sink = sink;
            run.n = reqs.size();
            burstRun = run;
            session.captureBurst(reqs, new CameraCaptureSession.CaptureCallback() {
                @Override
                public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
                    if (burstRun != run) return;
                    Long ts = res.get(CaptureResult.SENSOR_TIMESTAMP);
                    if (ts != null) run.results.put(ts, res);
                    matchBurst();
                }

                @Override
                public void onCaptureFailed(CameraCaptureSession s, CaptureRequest r, CaptureFailure f) {
                    if (burstRun == run) failBurst("frame " + r.getTag() + " failed (reason " + f.getReason() + ")");
                }

                @Override
                public void onCaptureBufferLost(CameraCaptureSession s, CaptureRequest r, Surface t, long frame) {
                    if (burstRun == run && t == rawReader.getSurface()) failBurst("RAW buffer lost, frame " + r.getTag());
                }
            }, handler);
            long budgetMs = 4000 + specs.size() * Math.max(100, Math.max(minFrame, appliedExposure(specs.get(0).exposureNs)) / 500_000);
            handler.postDelayed(() -> {
                if (burstRun == run) failBurst("timeout: " + run.delivered + " of " + run.n + " frames");
            }, budgetMs);
        } catch (CameraAccessException | RuntimeException e) {
            burstRun = null;
            sink.onFailed("burst: " + e.getMessage());
        }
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
            return;
        }
        burstRun.images.put(img.getTimestamp(), img);
        matchBurst();
    }

    private void matchBurst() {
        RawBurstRun run = burstRun;
        if (run == null) return;
        java.util.Iterator<java.util.Map.Entry<Long, TotalCaptureResult>> it = run.results.entrySet().iterator();
        while (it.hasNext()) {
            java.util.Map.Entry<Long, TotalCaptureResult> e = it.next();
            Image img = run.images.remove(e.getKey());
            if (img == null) continue;
            it.remove();
            Object tag = e.getValue().getRequest().getTag();
            try {
                run.sink.onFrame(tag instanceof Integer ? (Integer) tag : run.delivered, img, e.getValue());
            } catch (RuntimeException ex) {
                img.close();
                failBurst("frame handler: " + ex);
                return;
            }
            img.close();
            run.delivered++;
        }
        if (run.delivered >= run.n && burstRun == run) {
            burstRun = null;
            run.sink.onDone();
        }
    }

    private void failBurst(String why) {
        RawBurstRun run = burstRun;
        burstRun = null;
        if (run == null) return;
        for (Image i : run.images.values()) i.close();
        run.images.clear();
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
            analysisReader.close();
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
