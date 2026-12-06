// holoscope: Photo's sharpened RAW merge (sharpen.hpp).
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/sharpen.hpp"

#include <algorithm>
#include <cmath>
#include <complex>
#include <vector>

#include "holoscope/parallel.hpp"
#include "holoscope/raw_render.hpp"

namespace holoscope {

namespace {

constexpr double kPi = 3.14159265358979323846;

inline int mirror(int i, int n) {
    if (i < 0) i = -i;
    if (i >= n) i = 2 * (n - 1) - i;
    return i;
}

// quad positions (row-major 0..3) of R, G even row, G odd row, B for each layout (as raw_render.cpp)
const int kPos[4][4] = {{0, 1, 2, 3}, {1, 0, 3, 2}, {2, 0, 3, 1}, {3, 1, 2, 0}};

// MHC kernels (Malvar, He, Cutler 2004), /8
const double kG[5][5] = {{0, 0, -1, 0, 0}, {0, 0, 2, 0, 0}, {-1, 2, 4, 2, -1}, {0, 0, 2, 0, 0}, {0, 0, -1, 0, 0}};
const double kRow[5][5] = {{0, 0, .5, 0, 0}, {0, -1, 0, -1, 0}, {-1, 4, 5, 4, -1}, {0, -1, 0, -1, 0}, {0, 0, .5, 0, 0}};
const double kDiag[5][5] = {
    {0, 0, -1.5, 0, 0}, {0, 2, 0, 2, 0}, {-1.5, 0, 6, 0, -1.5}, {0, 2, 0, 2, 0}, {0, 0, -1.5, 0, 0}};

void fft(std::vector<std::complex<double>>& a) {  // in-place radix-2, size a power of two
    const size_t n = a.size();
    for (size_t i = 1, j = 0; i < n; ++i) {
        size_t bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) std::swap(a[i], a[j]);
    }
    for (size_t len = 2; len <= n; len <<= 1) {
        const double ang = -2 * kPi / static_cast<double>(len);
        for (size_t i = 0; i < n; i += len)
            for (size_t k = 0; k < len / 2; ++k) {
                const std::complex<double> wk(std::cos(ang * k), std::sin(ang * k));
                const std::complex<double> u = a[i + k], v = a[i + k + len / 2] * wk;
                a[i + k] = u + v;
                a[i + k + len / 2] = u - v;
            }
    }
}

inline double fftfreq(int k, int n) { return (k < (n + 1) / 2 ? k : k - n) / static_cast<double>(n); }

inline int radial_bin(double f, int bins) { return std::min(static_cast<int>(f / 0.5 * bins), bins - 1); }

}  // namespace

bool demosaic_mhc(const float* in, int w, int h, int cfa, const double gains[4], double white, float* rgb,
                  int threads) {
    if (!in || !rgb || w < 4 || h < 4 || (w & 1) || (h & 1) || cfa < 0 || cfa > 3 || !(white > 0)) return false;
    const int* pos = kPos[cfa];
    // gain of each quad position, and its colour (0 R, 1 G, 2 B)
    double gq[4];
    int cq[4];
    gq[pos[0]] = gains[0] / white, cq[pos[0]] = 0;
    gq[pos[1]] = gains[1] / white, cq[pos[1]] = 1;
    gq[pos[2]] = gains[2] / white, cq[pos[2]] = 1;
    gq[pos[3]] = gains[3] / white, cq[pos[3]] = 2;
    const int rRow = pos[0] >> 1;  // the row parity holding R
    auto at = [&](int y, int x) {
        y = mirror(y, h), x = mirror(x, w);
        return in[static_cast<size_t>(y) * w + x] * gq[(y & 1) * 2 + (x & 1)];
    };
    auto apply = [&](const double (*k)[5], int y, int x, bool transpose) {
        double s = 0;
        for (int i = -2; i <= 2; ++i)
            for (int j = -2; j <= 2; ++j) {
                const double c = transpose ? k[j + 2][i + 2] : k[i + 2][j + 2];
                if (c != 0) s += c * at(y + i, x + j);
            }
        return s / 8;
    };
    parallel_rows(h, 32, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            float* o = rgb + static_cast<size_t>(y) * w * 3;
            const bool inRRow = (y & 1) == rRow;
            for (int x = 0; x < w; ++x) {
                const int c = cq[(y & 1) * 2 + (x & 1)];
                const double v = at(y, x);
                double r, g, b;
                if (c == 1) {
                    g = v;
                    const double hor = apply(kRow, y, x, false), ver = apply(kRow, y, x, true);
                    r = inRRow ? hor : ver;
                    b = inRRow ? ver : hor;
                } else {
                    g = apply(kG, y, x, false);
                    const double d = apply(kDiag, y, x, false);
                    r = c == 0 ? v : d;
                    b = c == 2 ? v : d;
                }
                o[3 * x] = static_cast<float>(r);
                o[3 * x + 1] = static_cast<float>(g);
                o[3 * x + 2] = static_cast<float>(b);
            }
        }
    });
    return true;
}

void rgb_luma(const float* rgb, int w, int h, float* y, int threads) {
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int r = y0; r < y1; ++r)
            for (int x = 0; x < w; ++x) {
                const float* p = rgb + (static_cast<size_t>(r) * w + x) * 3;
                y[static_cast<size_t>(r) * w + x] = static_cast<float>(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]);
            }
    });
}

bool radial_power(const float* y, int w, int h, int n, int bins, double* pobs) {
    if (!y || !pobs || n < 8 || (n & (n - 1)) || n > w || n > h || bins < 2) return false;
    const int oy = h / 2 - n / 2, ox = w / 2 - n / 2;
    double mean = 0;
    for (int i = 0; i < n; ++i)
        for (int j = 0; j < n; ++j) mean += y[static_cast<size_t>(oy + i) * w + ox + j];
    mean /= static_cast<double>(n) * n;
    std::vector<double> win(n);
    double w2 = 0;
    for (int i = 0; i < n; ++i) win[i] = 0.5 - 0.5 * std::cos(2 * kPi * i / (n - 1));
    for (int i = 0; i < n; ++i)
        for (int j = 0; j < n; ++j) w2 += win[i] * win[i] * win[j] * win[j];
    std::vector<std::vector<std::complex<double>>> a(n, std::vector<std::complex<double>>(n));
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) a[i][j] = (y[static_cast<size_t>(oy + i) * w + ox + j] - mean) * win[i] * win[j];
        fft(a[i]);
    }
    std::vector<std::complex<double>> col(n);
    for (int j = 0; j < n; ++j) {
        for (int i = 0; i < n; ++i) col[i] = a[i][j];
        fft(col);
        for (int i = 0; i < n; ++i) a[i][j] = col[i];
    }
    std::vector<double> sum(bins, 0);
    std::vector<long> cnt(bins, 0);
    for (int i = 0; i < n; ++i)
        for (int j = 0; j < n; ++j) {
            const int b = radial_bin(std::hypot(fftfreq(i, n), fftfreq(j, n)), bins);
            sum[b] += std::norm(a[i][j]) / w2;
            ++cnt[b];
        }
    for (int b = 0; b < bins; ++b) pobs[b] = sum[b] / std::max(cnt[b], 1L);
    return true;
}

double noise_from_spectrum(const double* pobs, int bins) {
    const int m = std::max(1, bins / 8);
    std::vector<double> v(pobs + bins - m, pobs + bins);
    std::sort(v.begin(), v.end());
    return m % 2 ? v[m / 2] : 0.5 * (v[m / 2 - 1] + v[m / 2]);
}

bool wiener_kernel(double sigma, const double* pobs, int bins, double pn, int ksize, int grid, float* k) {
    if (!pobs || !k || !(sigma > 0) || bins < 2 || ksize < 1 || !(ksize & 1) || grid < ksize) return false;
    std::vector<double> wr(bins);
    for (int b = 0; b < bins; ++b) {
        const double fc = (b + 0.5) / bins * 0.5;
        const double hb = std::exp(-2 * kPi * kPi * sigma * sigma * fc * fc);
        wr[b] = std::max(0.0, 1 - pn / std::max(pobs[b], 1e-30)) / hb;
    }
    const int r = ksize / 2;
    std::vector<double> acc(static_cast<size_t>(ksize) * ksize, 0);
    for (int u = 0; u < grid; ++u)
        for (int v = 0; v < grid; ++v) {
            const double wv = wr[radial_bin(std::hypot(fftfreq(u, grid), fftfreq(v, grid)), bins)];
            if (wv == 0) continue;
            for (int dy = -r; dy <= r; ++dy)
                for (int dx = -r; dx <= r; ++dx)
                    acc[static_cast<size_t>(dy + r) * ksize + dx + r] +=
                        wv * std::cos(2 * kPi * (static_cast<double>(u) * dy + static_cast<double>(v) * dx) / grid);
        }
    double s = 0;
    for (double a : acc) s += a;
    if (!(std::fabs(s) > 0)) return false;
    for (size_t i = 0; i < acc.size(); ++i) k[i] = static_cast<float>(acc[i] / s);
    return true;
}

bool sharpen_rgb(float* rgb, int w, int h, const float* k, int ksize, int threads) {
    if (!rgb || !k || w < ksize || h < ksize || !(ksize & 1)) return false;
    std::vector<float> y(static_cast<size_t>(w) * h);
    rgb_luma(rgb, w, h, y.data(), threads);
    const int r = ksize / 2;
    parallel_rows(h, 32, threads, [&](int y0, int y1) {
        std::vector<int> xs(static_cast<size_t>(w) + 2 * r);
        for (int x = -r; x < w + r; ++x) xs[x + r] = mirror(x, w);
        for (int row = y0; row < y1; ++row) {
            float* o = rgb + static_cast<size_t>(row) * w * 3;
            for (int x = 0; x < w; ++x) {
                double s = 0;
                for (int i = -r; i <= r; ++i) {
                    const float* yr = y.data() + static_cast<size_t>(mirror(row + i, h)) * w;
                    const float* kr = k + static_cast<size_t>(i + r) * ksize;
                    for (int j = 0; j < ksize; ++j) s += kr[j] * yr[xs[x + j]];
                }
                const float d = static_cast<float>(s) - y[static_cast<size_t>(row) * w + x];
                o[3 * x] += d;
                o[3 * x + 1] += d;
                o[3 * x + 2] += d;
            }
        }
    });
    return true;
}

bool rgb_to_srgb8(const float* rgb, int w, int h, const double ccm[9], uint8_t* out, int threads) {
    if (!rgb || !ccm || !out || w < 1 || h < 1) return false;
    constexpr int kLut = 1 << 14;  // linear [0, 1] in 16384 steps to sRGB 8-bit
    static std::vector<uint8_t> lut;
    if (lut.empty()) {
        std::vector<uint8_t> t(kLut + 1);
        for (int i = 0; i <= kLut; ++i) t[i] = srgb8(static_cast<double>(i) / kLut);
        lut.swap(t);
    }
    auto enc = [&](double v) { return v <= 0 ? lut[0] : v >= 1 ? lut[kLut] : lut[static_cast<int>(v * kLut + 0.5)]; };
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y)
            for (int x = 0; x < w; ++x) {
                const size_t i = (static_cast<size_t>(y) * w + x) * 3;
                const double r = rgb[i], g = rgb[i + 1], b = rgb[i + 2];
                out[i] = enc(ccm[0] * r + ccm[1] * g + ccm[2] * b);
                out[i + 1] = enc(ccm[3] * r + ccm[4] * g + ccm[5] * b);
                out[i + 2] = enc(ccm[6] * r + ccm[7] * g + ccm[8] * b);
            }
    });
    return true;
}

}  // namespace holoscope
