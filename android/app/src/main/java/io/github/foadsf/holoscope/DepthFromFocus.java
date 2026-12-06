package io.github.foadsf.holoscope;

/**
 * Depth from focus and the all-in-focus image, streamed slice by slice through the core (topo_dff.hpp, hsp_dff_*),
 * the one binding for Surface mode and Stack mode. Any image size: the core keeps per-pixel and per-cell accumulators,
 * not the slices. Slices go in focus order; finish() once.
 *
 * <p>Every method that touches the native handle holds this object's lock, so close() from one thread waits for a
 * slice another thread is merging instead of freeing the core's state under it; a call after close() throws.
 *
 * <p>The parameters are python/holoscope/topo/dff.py DffParams except the centroid window (fitHalf), which follows
 * the slice step and the depth of field (window_half there).
 */
public final class DepthFromFocus implements AutoCloseable {
    public static final int STRIDE = 4, WINDOW_R = 6, AIF_R = 2;
    public static final double THRESHOLD = 1.0 / 3, REL_NOISE = 0.03, MIN_RATIO = 1.10, MIN_Z = 6.0;
    /** flags bit of a cell with a depth (topo_dff.hpp); others: 2 edge peak, 4 low contrast, 8 bad fit. */
    public static final int VALID = 1;

    public final int width, height, stride;
    private long h;
    private int slices;
    private boolean colour;

    /** With the default centroid window (DffParams.fit_half = 4). */
    public DepthFromFocus(int width, int height) {
        this(width, height, 4);
    }

    public DepthFromFocus(int width, int height, int fitHalf) {
        this(width, height, STRIDE, WINDOW_R, fitHalf, THRESHOLD);
    }

    /**
     * Every geometry parameter: cell stride and focus-measure box radius in pixels, centroid half-window in slices,
     * and the fit threshold (fraction of the peak above the curve's floor). The noise gates keep their defaults.
     */
    public DepthFromFocus(int width, int height, int stride, int windowR, int fitHalf, double threshold) {
        if (!Native.LOADED) throw new IllegalStateException("native library missing");
        this.width = width;
        this.height = height;
        this.stride = stride;
        h = Native.dffCreate(width, height, stride, windowR, AIF_R, fitHalf, threshold, REL_NOISE, MIN_RATIO, MIN_Z);
        if (h == 0) throw new IllegalArgumentException("hsp_dff_create failed for " + width + "x" + height);
    }

    /**
     * One slice: 8-bit luma, yStride bytes per row, focus in diopters, and the breathing scale that maps the
     * reference slice's coordinates to this slice's (breathingScale).
     */
    public synchronized void addSlice(byte[] y, int yStride, double focusD, double scale) {
        if (h == 0) throw new IllegalStateException("finished");
        int rc = Native.dffAddSlice(h, y, yStride, focusD, scale, 0, 0);
        if (rc != 0) throw new IllegalStateException("hsp_dff_add_slice: " + rc);
        slices++;
    }

    /**
     * One slice in colour: an NV21 frame of this size (Stack mode's photos). Every slice of a run in colour or none;
     * the all-in-focus chroma (Result.aifVu) comes from the slice each 2x2 block chose, nothing else changes.
     */
    public synchronized void addSliceNv21(byte[] nv21, double focusD, double scale) {
        if (h == 0) throw new IllegalStateException("finished");
        int rc = Native.dffAddSliceNv21(h, nv21, width, height, focusD, scale, 0, 0);
        if (rc != 0) throw new IllegalStateException("hsp_dff_add_slice_vu: " + rc);
        colour = true;
        slices++;
    }

    public synchronized int slices() {
        return slices;
    }

    /** Runs the depth estimate and frees the core's state. */
    public synchronized Result finish() {
        if (h == 0) throw new IllegalStateException("finished");
        int[] g = Native.dffGridSize(h);
        if (g == null) throw new IllegalStateException("hsp_dff_grid_size failed");
        Result r = new Result(width, height, g[0], g[1], stride, colour);
        double[] noise = new double[1];
        int rc = Native.dffFinish(h, r.depthD, r.sigmaD, null, r.flags, r.aif, r.aifVu, r.index, noise);
        close();
        if (rc != 0) throw new IllegalStateException("hsp_dff_finish: " + rc);
        r.noiseFloor = noise[0];
        return r;
    }

    @Override
    public synchronized void close() {
        if (h != 0) Native.dffFree(h);
        h = 0;
    }

    /** What finish() gives: the depth grid (one cell per stride x stride pixels) and the all-in-focus luma. */
    public static final class Result {
        public final int width, height, gridW, gridH, stride;
        /** Diopters, NaN where the cell has no depth. */
        public final float[] depthD;
        /** One-sigma uncertainty of depthD, diopters. */
        public final float[] sigmaD;
        public final byte[] flags;
        /** All-in-focus luma, width x height. */
        public final byte[] aif;
        /** All-in-focus chroma (NV21 VU, aif followed by aifVu is an NV21 image); null unless the slices had colour. */
        public final byte[] aifVu;
        /** Slice each pixel of the all-in-focus image came from, width x height. */
        public final byte[] index;
        public double noiseFloor;

        Result(int width, int height, int gridW, int gridH, int stride, boolean colour) {
            this.width = width;
            this.height = height;
            this.gridW = gridW;
            this.gridH = gridH;
            this.stride = stride;
            depthD = new float[gridW * gridH];
            sigmaD = new float[gridW * gridH];
            flags = new byte[gridW * gridH];
            aif = new byte[width * height];
            aifVu = colour ? new byte[2 * ((width + 1) / 2) * ((height + 1) / 2)] : null;
            index = new byte[width * height];
        }

        public boolean valid(int i) {
            return (flags[i] & VALID) != 0 && !Float.isNaN(depthD[i]);
        }
    }

    /**
     * Thin-lens magnification of a slice focused at focusD relative to the reference slice at refD, for a fixed
     * object: a lens focused at D sits v = 1 / (1/f - D) from the sensor (dff.py breathing_scale). Surface and Stack
     * both take the stack's middle slice as the reference.
     */
    public static double breathingScale(double focusD, double refD, double focalLengthM) {
        return (1.0 / (1.0 / focalLengthM - focusD)) / (1.0 / (1.0 / focalLengthM - refD));
    }

    /** Depth of field in diopters at focusD for a circle of confusion of cocPx pixels of pixelM (topo_phone dof_d). */
    public static double dofDiopters(double focusD, double focalLengthM, double fNumber, double pixelM, double cocPx) {
        double v = 1.0 / (1.0 / focalLengthM - focusD);
        return 2.0 * cocPx * pixelM / (focalLengthM / fNumber * v);
    }

    /** Centroid window half-width in slices spanning +-0.8 depth of field, 1..8 (dff.py window_half). */
    public static int fitHalf(double[] focusD, double dofD) {
        if (focusD.length < 2) return 1;
        double[] d = new double[focusD.length - 1];
        for (int i = 1; i < focusD.length; i++) d[i - 1] = Math.abs(focusD[i] - focusD[i - 1]);
        java.util.Arrays.sort(d);
        double med = d.length % 2 == 1 ? d[d.length / 2] : 0.5 * (d[d.length / 2 - 1] + d[d.length / 2]);
        if (med <= 0) return 1;
        return (int) Math.min(8, Math.max(1, Math.ceil(0.8 * dofD / med)));
    }
}
