package io.github.foadsf.holoscope;

/**
 * Stitch mode's numerics, pure Java so they run in unit tests: a radix-2 FFT, phase correlation of two square patches,
 * and patch extraction from a luma plane (block means, mean removed, Hann window).
 */
final class StitchMath {
    private StitchMath() {
    }

    /** In-place complex FFT of length n (a power of two); inverse scales by 1/n. */
    static void fft(double[] re, double[] im, int off, int stride, int n, boolean inverse) {
        for (int i = 1, j = 0; i < n; i++) {
            int bit = n >> 1;
            for (; (j & bit) != 0; bit >>= 1) j ^= bit;
            j ^= bit;
            if (i < j) {
                int a = off + i * stride, b = off + j * stride;
                double t = re[a];
                re[a] = re[b];
                re[b] = t;
                t = im[a];
                im[a] = im[b];
                im[b] = t;
            }
        }
        for (int len = 2; len <= n; len <<= 1) {
            double ang = 2 * Math.PI / len * (inverse ? 1 : -1);
            double wr = Math.cos(ang), wi = Math.sin(ang);
            for (int i = 0; i < n; i += len) {
                double cr = 1, ci = 0;
                for (int k = 0; k < len / 2; k++) {
                    int a = off + (i + k) * stride, b = off + (i + k + len / 2) * stride;
                    double xr = re[b] * cr - im[b] * ci, xi = re[b] * ci + im[b] * cr;
                    re[b] = re[a] - xr;
                    im[b] = im[a] - xi;
                    re[a] += xr;
                    im[a] += xi;
                    double t = cr * wr - ci * wi;
                    ci = cr * wi + ci * wr;
                    cr = t;
                }
            }
        }
        if (inverse) {
            for (int i = 0; i < n; i++) {
                re[off + i * stride] /= n;
                im[off + i * stride] /= n;
            }
        }
    }

    /** In-place 2-D FFT of an n × n row-major complex image. */
    static void fft2(double[] re, double[] im, int n, boolean inverse) {
        for (int r = 0; r < n; r++) fft(re, im, r * n, 1, n, inverse);
        for (int c = 0; c < n; c++) fft(re, im, c, n, n, inverse);
    }

    /**
     * Phase correlation of two n × n patches: {dx, dy, peak}, where b(x, y) ≈ a(x − dx, y − dy), so (dx, dy) is how far
     * the content moved from a to b, to a fraction of a pixel (a parabola through the peak and its neighbours). peak is
     * the correlation peak's height (1 for a pure shift of identical content, near 0 for no match). Shifts beyond ±n/2
     * wrap.
     */
    static double[] phaseCorrelate(double[] a, double[] b, int n) {
        double[] ar = a.clone(), ai = new double[n * n], br = b.clone(), bi = new double[n * n];
        fft2(ar, ai, n, false);
        fft2(br, bi, n, false);
        for (int i = 0; i < n * n; i++) {
            // conj(A) · B, normalised to unit magnitude
            double r = ar[i] * br[i] + ai[i] * bi[i], im = ar[i] * bi[i] - ai[i] * br[i];
            double m = Math.hypot(r, im);
            if (m > 1e-12) {
                ar[i] = r / m;
                ai[i] = im / m;
            } else {
                ar[i] = 0;
                ai[i] = 0;
            }
        }
        fft2(ar, ai, n, true);
        int best = 0;
        for (int i = 1; i < n * n; i++) if (ar[i] > ar[best]) best = i;
        int px = best % n, py = best / n;
        double c = ar[best];
        double l = ar[py * n + (px + n - 1) % n], r = ar[py * n + (px + 1) % n];
        double u = ar[((py + n - 1) % n) * n + px], d = ar[((py + 1) % n) * n + px];
        double sx = sub(l, c, r), sy = sub(u, c, d);
        double dx = (px > n / 2 ? px - n : px) + sx, dy = (py > n / 2 ? py - n : py) + sy;
        return new double[]{dx, dy, c};
    }

    private static double sub(double l, double c, double r) {
        double den = l - 2 * c + r;
        if (den >= 0) return 0;
        double s = 0.5 * (l - r) / den;
        return Math.max(-0.5, Math.min(0.5, s));
    }

    /**
     * An n × n patch of block means of f × f pixels of a luma plane, starting at (x0, y0), with the mean removed and a
     * Hann window applied; pixels outside the plane count as the patch mean. mean[0] (when given) gets the patch's
     * mean luma before removal.
     */
    static double[] patch(byte[] y, int w, int h, int stride, double x0, double y0, int f, int n, double[] mean) {
        double[] p = new double[n * n];
        int ix0 = (int) Math.round(x0), iy0 = (int) Math.round(y0);
        double sum = 0;
        int cnt = 0;
        boolean[] in = new boolean[n * n];
        for (int r = 0; r < n; r++) {
            for (int c = 0; c < n; c++) {
                int bx = ix0 + c * f, by = iy0 + r * f;
                if (bx < 0 || by < 0 || bx + f > w || by + f > h) continue;
                double s = 0;
                for (int yy = 0; yy < f; yy++) {
                    int row = (by + yy) * stride + bx;
                    for (int xx = 0; xx < f; xx++) s += y[row + xx] & 0xff;
                }
                s /= f * f;
                p[r * n + c] = s;
                in[r * n + c] = true;
                sum += s;
                cnt++;
            }
        }
        double m = cnt > 0 ? sum / cnt : 0;
        if (mean != null) mean[0] = m;
        double[] win = hann(n);
        for (int r = 0; r < n; r++) {
            for (int c = 0; c < n; c++) {
                int i = r * n + c;
                p[i] = in[i] ? (p[i] - m) * win[r] * win[c] : 0;
            }
        }
        return p;
    }

    private static double[] hann(int n) {
        double[] w = new double[n];
        for (int i = 0; i < n; i++) w[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * (i + 0.5) / n);
        return w;
    }

    /**
     * Solves the symmetric positive-definite system a x = b in place by Gaussian elimination with partial pivoting;
     * returns x, or null when singular.
     */
    static double[] solve(double[][] a, double[] b) {
        int n = b.length;
        for (int k = 0; k < n; k++) {
            int p = k;
            for (int i = k + 1; i < n; i++) if (Math.abs(a[i][k]) > Math.abs(a[p][k])) p = i;
            if (Math.abs(a[p][k]) < 1e-12) return null;
            double[] t = a[k];
            a[k] = a[p];
            a[p] = t;
            double tb = b[k];
            b[k] = b[p];
            b[p] = tb;
            for (int i = k + 1; i < n; i++) {
                double f = a[i][k] / a[k][k];
                for (int j = k; j < n; j++) a[i][j] -= f * a[k][j];
                b[i] -= f * b[k];
            }
        }
        double[] x = new double[n];
        for (int i = n - 1; i >= 0; i--) {
            double s = b[i];
            for (int j = i + 1; j < n; j++) s -= a[i][j] * x[j];
            x[i] = s / a[i][i];
        }
        return x;
    }
}
