package io.github.foadsf.holoscope;

import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.os.SystemClock;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * A focus stack in memory from the analysis stream (Surface mode): n slices evenly spaced from lo to hi diopters,
 * each taken once the lens reports STATIONARY within 0.05 D of the request for 3 results (1.5 s at most), at the
 * exposure and ISO in use when it starts, with AF, AE and OIS off; the same settle-then-take as FocusStack (#11), but
 * each slice's luma goes to a callback instead of a capture file. Blocking: call it off the UI thread. The camera
 * controls are restored afterwards.
 */
final class StackCapture {
    static final long SETTLE_TIMEOUT_MS = 1500;
    static final float TOLERANCE_D = 0.05f;

    interface Slice {
        /** Slice i: tight luma rows w x h, requested focus, the focus its capture result reports (null if none). */
        void onSlice(int i, byte[] y, int w, int h, float requestedD, Float reportedD, boolean settled);
    }

    private StackCapture() {
    }

    static final int PHOTO_TIMEOUT_S = 8;

    /**
     * photo: slices are stills from the photo stream (full resolution, NV21) instead of analysis frames. Returns the
     * number of slices delivered (fewer than n if a frame or still did not arrive in time).
     */
    static int run(CameraController cam, float lo, float hi, int n, boolean photo, Slice cb)
            throws InterruptedException {
        CameraController.Controls c = cam.controls;
        boolean afAuto = c.afAuto, aeAuto = c.aeAuto, ois = c.ois;
        float focus = c.focusDiopters;
        long exposure = c.exposureNs;
        int iso = c.iso;
        TotalCaptureResult last = cam.lastResult();
        Long e = last == null ? null : last.get(CaptureResult.SENSOR_EXPOSURE_TIME);
        Integer s = last == null ? null : last.get(CaptureResult.SENSOR_SENSITIVITY);
        if (e != null && s != null) {
            c.aeAuto = false;
            c.exposureNs = e;
            c.iso = s;
        }
        c.afAuto = false;
        c.ois = false;
        int done = 0;
        try {
            for (int i = 0; i < n; i++) {
                final float d = n == 1 ? lo : lo + (hi - lo) * i / (n - 1);
                c.focusDiopters = d;
                cam.applyControls();
                long ts = SystemClock.elapsedRealtime();
                int good = 0;
                long seen = Long.MIN_VALUE;
                while (good < 3 && SystemClock.elapsedRealtime() - ts < SETTLE_TIMEOUT_MS) {
                    SystemClock.sleep(10);
                    TotalCaptureResult r = cam.lastResult();
                    Long fts = r == null ? null : r.get(CaptureResult.SENSOR_TIMESTAMP);
                    if (fts == null || fts == seen) continue;
                    seen = fts;
                    Float fd = r.get(CaptureResult.LENS_FOCUS_DISTANCE);
                    Integer ls = r.get(CaptureResult.LENS_STATE);
                    boolean at = fd != null && Math.abs(fd - d) <= TOLERANCE_D
                            && (ls == null || ls == CaptureResult.LENS_STATE_STATIONARY);
                    good = at ? good + 1 : 0;
                }
                final Object[] got = new Object[4];
                CountDownLatch l = new CountDownLatch(1);
                if (photo) {
                    // a still at the photo size (NV21, tight rows: its first w x h bytes are the luma)
                    cam.takePhoto(new CameraController.PhotoCallback() {
                        @Override
                        public void onPhoto(CameraController.Photo p) {
                            if (p.nv21 != null) {
                                got[0] = p.nv21;
                                got[1] = p.width;
                                got[2] = p.height;
                                got[3] = p.result == null ? null : p.result.get(CaptureResult.LENS_FOCUS_DISTANCE);
                            }
                            l.countDown();
                        }

                        @Override
                        public void onFailed(String reason) {
                            l.countDown();
                        }
                    });
                    if (!l.await(PHOTO_TIMEOUT_S, TimeUnit.SECONDS) || got[0] == null) break;
                } else {
                    cam.deliver((y, w, h, res) -> {
                        got[0] = y;
                        got[1] = w;
                        got[2] = h;
                        got[3] = res.get(CaptureResult.LENS_FOCUS_DISTANCE);
                    }, 1, l::countDown);
                    if (!l.await(3, TimeUnit.SECONDS)) {
                        cam.deliver(null, 0, null);
                        break;
                    }
                }
                // on this thread, so the camera thread is not held up by the caller's processing
                cb.onSlice(i, (byte[]) got[0], (Integer) got[1], (Integer) got[2], d, (Float) got[3], good >= 3);
                done++;
            }
        } finally {
            c.afAuto = afAuto;
            c.aeAuto = aeAuto;
            c.ois = ois;
            c.focusDiopters = focus;
            c.exposureNs = exposure;
            c.iso = iso;
            cam.applyControls();
        }
        return done;
    }
}
