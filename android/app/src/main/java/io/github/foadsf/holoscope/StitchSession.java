package io.github.foadsf.holoscope;

import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.SystemClock;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

import io.github.foadsf.holoscope.ui.StitchOverlay;

/**
 * One Stitch run: tracks the view on the live frames, takes a full-resolution tile (halved) at each grid position
 * of the plan as the view arrives and holds still, then registers and blends the tiles into stitch_RUN.png and
 * writes the report. The view moves by hand (the specimen slides, or the phone moves), or, with drive "crop", by
 * panning the zoomed crop: nothing on the bench moves, and the tracker still measures the image motion.
 */
final class StitchSession implements CameraController.LumaSink {
    private static final String TAG = "holoscope";

    interface Host {
        CameraController cam();

        File outDir();

        void begin(String runId, String action);

        /** runId's report while it runs; afterwards a detached one (Report.of), never null (issue #85). */
        Report report(String runId);

        /** Ends run runId with this status (UI thread); ignored once it has ended. */
        void finishRun(String runId, String status);

        void setStatus(String s);

        void ui(Runnable r);

        void uiDelayed(Runnable r, long ms);

        void show(StitchOverlay.State s);

        boolean isRunning(String runId);
    }

    static final String DRIVE_HAND = "hand", DRIVE_CROP = "crop";
    /** The crop drive's zoom: room to pan a 3 × 3 grid at 30 % overlap ((1 − 1/z) ≥ 2 · 0.7 / z). */
    static final float CROP_ZOOM = 3f;
    /** The crop drive moves the view at most this far per tick, live-frame pixels (the tracker follows ±192). */
    static final double DRIVE_STEP_PX = 24;
    static final long DRIVE_TICK_MS = 100;
    /** A run that has not finished after this long is cancelled. */
    static final long TIMEOUT_MS_DEFAULT = 600_000;

    private final Host host;
    final String runId;
    private final StitchPlan plan;
    private final String drive;
    private final StitchTracker tracker = new StitchTracker();
    private final List<StitchMosaic.Tile> tiles = new ArrayList<>();
    private final List<double[]> tileViews = new ArrayList<>();
    private final boolean[] taken;
    private double[][] targets;
    private int next, fw, fh;
    private boolean capturing;
    private volatile boolean done;
    private double cmdX, cmdY;
    private final float zoomBefore, panXBefore, panYBefore;
    private final boolean aeLockBefore, awbLockBefore;
    private long tStart, tFirstTile = -1, tLastShutter = -1;

    private StitchSession(Host host, String runId, StitchPlan plan, String drive) {
        this.host = host;
        this.runId = runId;
        this.plan = plan;
        this.drive = drive;
        this.taken = new boolean[plan.count()];
        CameraController.Controls c = host.cam().controls;
        zoomBefore = c.zoom;
        panXBefore = c.panX;
        panYBefore = c.panY;
        aeLockBefore = c.aeLock;
        awbLockBefore = c.awbLock;
    }

    /** Starts a run from the shutter (it == null: defaults) or an intent; the host's begin() makes it the run. */
    static StitchSession start(Host host, String runId, Intent it) {
        int cols = it == null ? 3 : (int) CaptureActions.num(it, "cols", 3);
        int rows = it == null ? 3 : (int) CaptureActions.num(it, "rows", 3);
        double overlap = it == null ? 0.3 : CaptureActions.num(it, "overlap", 0.3);
        String drive = it == null || it.getStringExtra("drive") == null ? DRIVE_HAND : it.getStringExtra("drive");
        long timeout = it == null ? TIMEOUT_MS_DEFAULT : (long) (CaptureActions.num(it, "timeout_s", 600) * 1000);
        StitchSession s = new StitchSession(host, runId, new StitchPlan(cols, rows, overlap), drive);
        host.begin(runId, "stitch");
        Report r = host.report(runId);
        r.param("cols", s.plan.cols).param("rows", s.plan.rows).param("overlap", s.plan.overlap).param("drive", drive)
                .param("timeout_s", timeout / 1000);
        CameraController cam = host.cam();
        // exposure and white balance held for the run, so the tiles match where they overlap
        cam.controls.aeLock = true;
        cam.controls.awbLock = true;
        cam.applyControls();
        if (DRIVE_CROP.equals(drive)) {
            float z = (float) (it == null ? CROP_ZOOM : CaptureActions.num(it, "zoom", CROP_ZOOM));
            r.param("zoom", z);
            cam.controls.zoom = Math.min(cam.maxZoom(), Math.max(z, 1f));
            cam.controls.panX = 0;
            cam.controls.panY = 0;
            cam.applyControls();
            // track from frames at the new zoom only
            host.uiDelayed(() -> {
                if (s.done) return;
                cam.lumaSink = s;
                s.driveTick();
            }, 800);
        } else {
            cam.lumaSink = s;
        }
        s.tStart = SystemClock.elapsedRealtime();
        host.uiDelayed(() -> {
            if (!s.done && host.isRunning(runId)) s.cancel("timed out after " + timeout / 1000 + " s");
        }, timeout);
        host.setStatus(String.format(Locale.US, "Stitch: hold still for tile 1 of %d", s.plan.count()));
        return s;
    }

    boolean running() {
        return !done;
    }

    @Override
    public void onLuma(byte[] y, int w, int h, long ts) {
        if (done) return;
        boolean ok = tracker.update(y, w, h, w);
        final double x = tracker.x, yy = tracker.y;
        final int steady = tracker.steady;
        host.ui(() -> onTracked(w, h, ok, x, yy, steady));
    }

    private void onTracked(int w, int h, boolean ok, double x, double y, int steady) {
        if (done) return;
        if (targets == null) {
            fw = w;
            fh = h;
            targets = new double[plan.count()][];
            for (int k = 0; k < plan.count(); k++) targets[k] = plan.target(k, fw, fh);
        }
        host.show(new StitchOverlay.State(fw, fh, x, y, targets, plan.cells, taken.clone(), next, !ok));
        if (!capturing && plan.shouldTake(next, x, y, steady, fw, fh)) takeTile(x, y);
    }

    /** The shutter during a run: take the next tile now, where the view is. */
    void shutter() {
        if (done || capturing || next >= plan.count() || targets == null) return;
        takeTile(tracker.x, tracker.y);
    }

    /** The crop drive: steps the crop toward the next tile's position, a little per tick, so the tracker keeps up. */
    private void driveTick() {
        if (done) return;
        CameraController cam = host.cam();
        int[] act = cam.activeArraySize();
        if (targets != null && !capturing && next < plan.count() && act != null) {
            double[] t = targets[next];
            double ddx = t[0] - cmdX, ddy = t[1] - cmdY, d = Math.hypot(ddx, ddy);
            if (d > 0) {
                double f = Math.min(1, DRIVE_STEP_PX / d);
                cmdX += ddx * f;
                cmdY += ddy * f;
            }
            // live-frame pixels to a share of the crop's free margin
            float z = Math.max(1f, Math.min(cam.maxZoom(), cam.controls.zoom));
            double cropW = act[0] / z, cropH = act[1] / z;
            double mx = (act[0] - cropW) / 2, my = (act[1] - cropH) / 2;
            cam.controls.panX = (float) (mx > 0 ? cmdX * cropW / fw / mx : 0);
            cam.controls.panY = (float) (my > 0 ? cmdY * cropH / fh / my : 0);
            cam.applyControls();
        }
        host.uiDelayed(this::driveTick, DRIVE_TICK_MS);
    }

    private void takeTile(double x, double y) {
        final int k = next;
        capturing = true;
        final long t0 = SystemClock.elapsedRealtime();
        if (tFirstTile < 0) tFirstTile = t0;
        tLastShutter = t0;
        host.setStatus(String.format(Locale.US, "Stitch: taking tile %d of %d…", k + 1, plan.count()));
        host.cam().takePhoto(new CameraController.PhotoCallback() {
            @Override
            public void onPhoto(CameraController.Photo p) {
                new Thread(() -> {
                    try {
                        StitchMosaic.Tile t = tileFrom(p, x, y);
                        host.ui(() -> tileTaken(k, t, x, y, SystemClock.elapsedRealtime() - t0));
                    } catch (Exception e) {
                        Log.e(TAG, "stitch tile", e);
                        host.ui(() -> tileFailed("tile " + (k + 1) + ": " + e));
                    }
                }, "stitch-tile").start();
            }

            @Override
            public void onFailed(String reason) {
                host.ui(() -> tileFailed("tile " + (k + 1) + ": " + reason));
            }
        });
    }

    /** Even tile dimensions from a decoded bitmap, or null when it is undecodable or under 2 px (AN-3: a 1-px-wide
     * bitmap made w = 0 after the & ~1 mask and getPixels threw). Pure; unit-tested. */
    static int[] tileDims(int w, int h) {
        if (w < 2 || h < 2) return null;
        return new int[]{w & ~1, h & ~1};
    }

    /** A photo halved to a tile, at the view position (x, y) scaled from live-frame to tile pixels. */
    private StitchMosaic.Tile tileFrom(CameraController.Photo p, double x, double y) {
        byte[] nv21;
        int w, h;
        if (p.nv21 != null) {
            int[] sz = new int[2];
            nv21 = StitchMosaic.halveNv21(p.nv21, p.width, p.height, sz);
            w = sz[0];
            h = sz[1];
        } else {
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inSampleSize = 2;
            Bitmap b = BitmapFactory.decodeByteArray(p.jpeg, 0, p.jpeg.length, o);
            int[] wh = tileDims(b == null ? 0 : b.getWidth(), b == null ? 0 : b.getHeight());
            if (wh == null) throw new IllegalStateException("tile JPEG undecodable");
            w = wh[0];
            h = wh[1];
            int[] px = new int[w * h];
            b.getPixels(px, 0, w, 0, 0, w, h);
            b.recycle();
            nv21 = StitchMosaic.argbToNv21(px, w, h);
        }
        return new StitchMosaic.Tile(nv21, w, h, x * w / fw, y * h / fh);
    }

    private void tileTaken(int k, StitchMosaic.Tile t, double x, double y, long ms) {
        if (done) return;
        tiles.add(t);
        tileViews.add(new double[]{x, y, ms});
        taken[k] = true;
        next = k + 1;
        capturing = false;
        if (next >= plan.count()) {
            finish();
            return;
        }
        host.setStatus(String.format(Locale.US, "Stitch: tile %d of %d taken; bring the yellow frame onto the picture",
                next, plan.count()));
    }

    private void tileFailed(String why) {
        if (done) return;
        capturing = false;
        host.report(runId).warn(why);
        host.setStatus("Stitch: " + why + "; trying again");
    }

    /** Stops tracking and puts the camera's crop back. */
    private void stopLive() {
        done = true;
        CameraController cam = host.cam();
        if (cam.lumaSink == this) cam.lumaSink = null;
        cam.controls.zoom = zoomBefore;
        cam.controls.panX = panXBefore;
        cam.controls.panY = panYBefore;
        cam.controls.aeLock = aeLockBefore;
        cam.controls.awbLock = awbLockBefore;
        cam.applyControls();
        host.show(null);
    }

    void cancel(String why) {
        if (done) return;
        stopLive();
        Report r = host.report(runId);
        if (r != null) r.warn("stitch cancelled: " + why);
        host.setStatus("Stitch cancelled: " + why);
        if (host.isRunning(runId)) host.finishRun(runId, "cancelled");
    }

    /** All tiles in: register, blend and save on a worker thread, then end the run. */
    private void finish() {
        stopLive();
        final long tCapture = SystemClock.elapsedRealtime() - tFirstTile;
        host.setStatus(String.format(Locale.US, "Stitch: joining %d tiles…", tiles.size()));
        final Report r = host.report(runId);
        final CameraController cam = host.cam();
        final File dir = host.outDir();
        new Thread(() -> {
            try {
                long t1 = SystemClock.elapsedRealtimeNanos();
                StitchMosaic.Layout l = StitchMosaic.layout(tiles);
                long t2 = SystemClock.elapsedRealtimeNanos();
                StitchMosaic.Image m = StitchMosaic.blend(tiles, l);
                long t3 = SystemClock.elapsedRealtimeNanos();
                String png = "stitch_" + runId + ".png";
                JSONObject meta = meta(cam, m, l);
                int prc = Native.writePngNv21(new File(dir, png).getPath(), m.nv21, m.w, m.h, 0,
                        new String[]{"holoscope", meta.toString(), "Software", "holoscope " + Report.BuildConfigShim.VERSION},
                        1);
                if (prc != 0) throw new java.io.IOException("png write failed " + prc);
                long t4 = SystemClock.elapsedRealtimeNanos();
                r.file("png", png);
                r.put("stitch", result(l, m));
                r.put("image", meta);
                r.timing("capture_ms", tCapture);
                r.timing("register_ms", (t2 - t1) / 1e6);
                r.timing("blend_ms", (t3 - t2) / 1e6);
                r.timing("png_ms", (t4 - t3) / 1e6);
                r.timing("join_ms", (t4 - t1) / 1e6);
                // G-TIME-6's result time: from the last tile's shutter to the saved mosaic
                r.timing("result_ms", SystemClock.elapsedRealtime() - tLastShutter);
                if (l.usedPairs < tiles.size() - 1) {
                    r.warn("only " + l.usedPairs + " tile pairs matched: some tiles are placed by the guide alone");
                }
                host.ui(() -> {
                    host.setStatus("saved " + png);
                    if (host.isRunning(runId)) host.finishRun(runId, "ok");
                });
            } catch (Exception | OutOfMemoryError e) {
                Log.e(TAG, "stitch join", e);
                host.ui(() -> {
                    Report rr = host.report(runId);
                    if (rr != null) rr.warn("stitch: " + e);
                    if (host.isRunning(runId)) host.finishRun(runId, "failed");
                });
            }
        }, "stitch-join").start();
    }

    private JSONObject meta(CameraController cam, StitchMosaic.Image m, StitchMosaic.Layout l) throws JSONException {
        StitchMosaic.Tile t0 = tiles.get(0);
        return new JSONObject().put("schema", "holoscope.image/1").put("mode", "stitch").put("run_id", runId)
                .put("source", host.report(runId).source())
                .put("camera", cam.cameraId()).put("width", m.w).put("height", m.h).put("tiles", tiles.size())
                .put("tile_width", t0.w).put("tile_height", t0.h).put("um_per_px", JSONObject.NULL)
                .put("scale_approximate", false)
                .put("scale_unknown_reason", "stitch: the mosaic carries no scale yet")
                .put("seam_rms_px", Double.isNaN(l.rmsPx) ? JSONObject.NULL : l.rmsPx)
                .put("model", android.os.Build.MODEL).put("app_version", Report.BuildConfigShim.VERSION);
    }

    private JSONObject result(StitchMosaic.Layout l, StitchMosaic.Image m) throws JSONException {
        JSONArray ts = new JSONArray(), ps = new JSONArray();
        for (int k = 0; k < tiles.size(); k++) {
            StitchMosaic.Tile t = tiles.get(k);
            double[] v = tileViews.get(k);
            ts.put(new JSONObject().put("guided_x", t.px).put("guided_y", t.py).put("x", l.x[k]).put("y", l.y[k])
                    .put("ox", m.ox[k]).put("oy", m.oy[k]).put("gain", l.gain[k]).put("view_x", v[0])
                    .put("view_y", v[1]).put("tile_ms", v[2]));
        }
        int rejected = 0;
        for (StitchMosaic.Pair p : l.pairs) {
            if (p.rejected) rejected++;
            ps.put(new JSONObject().put("i", p.i).put("j", p.j).put("dx", p.dx).put("dy", p.dy).put("peak", p.peak)
                    .put("used", p.used).put("rejected", p.rejected));
        }
        return new JSONObject().put("tiles", ts).put("pairs", ps).put("pairs_used", l.usedPairs)
                .put("pairs_rejected", rejected).put("seam_rms_px", Double.isNaN(l.rmsPx) ? JSONObject.NULL : l.rmsPx)
                .put("width", m.w).put("height", m.h).put("tile_width", tiles.get(0).w)
                .put("tile_height", tiles.get(0).h).put("live_frame", new JSONArray(Arrays.asList(fw, fh)))
                .put("tracker_frames", tracker.frames).put("tracker_lost", tracker.lost);
    }
}
