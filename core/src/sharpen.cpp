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
    if (!in || !gains || !rgb || w < 4 || h < 4 || (w & 1) || (h & 1) || cfa < 0 || cfa > 3 || !(white > 0)) return false;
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

double prior_amplitude(const double* pobs, int bins, double pn, double sigma) {
    std::vector<double> v;
    for (int b = 0; b < bins; ++b) {
        const double fc = (b + 0.5) / bins * 0.5;
        if (fc < kSharpenBandLo || fc > kSharpenBandHi) continue;
        const double hb = std::exp(-2 * kPi * kPi * sigma * sigma * fc * fc);
        if (!(hb * hb > 0)) continue;  // H^2 below double range: the bin says nothing about the signal (and x/0 = inf)
        v.push_back(std::max(pobs[b] - pn, 1e-30) / (hb * hb) * fc * fc);
    }
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    const size_t m = v.size();
    return m % 2 ? v[m / 2] : 0.5 * (v[m / 2 - 1] + v[m / 2]);
}

bool design_kernel(double sigma, double c, double* k) {
    if (!k || !(sigma > 0) || !(c >= 0)) return false;
    const int n = kSharpenGrid, q = kSharpenKsize / 2;
    const double st = kSharpenTarget * sigma;
    // W(u, v) on the grid; k(dy, dx) = 1/n^2 sum_u cos(2 pi u dy / n) sum_v W(u, v) cos(2 pi v dx / n) (W is even
    // in u and in v, so the sine terms cancel), as numpy's real(ifft2(W)) after fftshift
    std::vector<double> inner(static_cast<size_t>(n) * kSharpenKsize);  // [u][dx]
    std::vector<double> cosv(static_cast<size_t>(n) * kSharpenKsize);   // [v][d]
    for (int v = 0; v < n; ++v)
        for (int d = -q; d <= q; ++d) cosv[static_cast<size_t>(v) * kSharpenKsize + d + q] = std::cos(2 * kPi * v * d / n);
    for (int u = 0; u < n; ++u) {
        const double fu = fftfreq(u, n);
        double* in = inner.data() + static_cast<size_t>(u) * kSharpenKsize;
        for (int v = 0; v < n; ++v) {
            const double f = std::hypot(fftfreq(v, n), fu);
            double w = 1;
            if (u || v) {
                const double h = std::exp(-2 * kPi * kPi * sigma * sigma * f * f);
                const double ht = std::exp(-2 * kPi * kPi * st * st * f * f);
                // where H^2 underflows to 0 with c = 0 the quotient is 0/0 or x/0: the signal is gone, pass nothing
                const double den = h * h + c * f * f;
                w = den > 0 ? ht * h / den : 0.0;
            }
            const double* cv = cosv.data() + static_cast<size_t>(v) * kSharpenKsize;
            for (int j = 0; j < kSharpenKsize; ++j) in[j] += w * cv[j];
        }
    }
    double s = 0;
    for (int dy = -q; dy <= q; ++dy)
        for (int dx = -q; dx <= q; ++dx) {
            double a = 0;
            for (int u = 0; u < n; ++u)
                a += cosv[static_cast<size_t>(u) * kSharpenKsize + dy + q] * inner[static_cast<size_t>(u) * kSharpenKsize + dx + q];
            a /= static_cast<double>(n) * n;
            k[(dy + q) * kSharpenKsize + dx + q] = a;
            s += a;
        }
    if (!(std::fabs(s) > 0)) return false;
    for (int i = 0; i < kSharpenKsize * kSharpenKsize; ++i) k[i] /= s;
    return true;
}

bool separable_terms(const double* k, double* lam, double* vec) {
    if (!k || !lam || !vec) return false;
    const int n = kSharpenKsize;
    std::vector<double> a(k, k + n * n), v(static_cast<size_t>(n) * n, 0);
    for (int i = 0; i < n; ++i) v[i * n + i] = 1;
    for (int i = 0; i < n; ++i)  // symmetrise against rounding
        for (int j = i + 1; j < n; ++j) a[i * n + j] = a[j * n + i] = 0.5 * (a[i * n + j] + a[j * n + i]);
    for (int sweep = 0; sweep < 100; ++sweep) {  // cyclic Jacobi
        double off = 0;
        for (int i = 0; i < n; ++i)
            for (int j = i + 1; j < n; ++j) off += a[i * n + j] * a[i * n + j];
        if (off < 1e-30) break;
        for (int p = 0; p < n; ++p)
            for (int r = p + 1; r < n; ++r) {
                const double apr = a[p * n + r];
                if (std::fabs(apr) < 1e-300) continue;
                const double theta = (a[r * n + r] - a[p * n + p]) / (2 * apr);
                const double t = (theta >= 0 ? 1 : -1) / (std::fabs(theta) + std::sqrt(theta * theta + 1));
                const double cs = 1 / std::sqrt(t * t + 1), sn = t * cs;
                for (int i = 0; i < n; ++i) {
                    const double aip = a[i * n + p], air = a[i * n + r];
                    a[i * n + p] = cs * aip - sn * air;
                    a[i * n + r] = sn * aip + cs * air;
                }
                for (int i = 0; i < n; ++i) {
                    const double api = a[p * n + i], ari = a[r * n + i];
                    a[p * n + i] = cs * api - sn * ari;
                    a[r * n + i] = sn * api + cs * ari;
                }
                for (int i = 0; i < n; ++i) {
                    const double vip = v[i * n + p], vir = v[i * n + r];
                    v[i * n + p] = cs * vip - sn * vir;
                    v[i * n + r] = sn * vip + cs * vir;
                }
            }
    }
    std::vector<int> order(n);
    for (int i = 0; i < n; ++i) order[i] = i;
    std::stable_sort(order.begin(), order.end(),
                     [&](int x, int y) { return std::fabs(a[x * n + x]) > std::fabs(a[y * n + y]); });
    double s = 0;
    for (int t = 0; t < kSharpenRank; ++t) {
        const int e = order[t];
        lam[t] = a[e * n + e];
        double sum = 0;
        for (int i = 0; i < n; ++i) sum += (vec[t * n + i] = v[i * n + e]);
        s += lam[t] * sum * sum;
    }
    if (!(std::fabs(s) > 0)) return false;
    for (int t = 0; t < kSharpenRank; ++t) lam[t] /= s;
    return true;
}

bool sharpen_rgb(float* rgb, int w, int h, const double* lam, const double* vec, int threads) {
    const int ks = kSharpenKsize, q = ks / 2;
    if (!rgb || !lam || !vec || w <= 2 * q || h <= 2 * q) return false;
    const size_t np = static_cast<size_t>(w) * h;
    std::vector<float> y(np), tmp(np), acc(np, 0.f);
    rgb_luma(rgb, w, h, y.data(), threads);
    for (int t = 0; t < kSharpenRank; ++t) {
        float kv[kSharpenKsize];
        for (int j = 0; j < ks; ++j) kv[j] = static_cast<float>(vec[t * ks + j]);
        const float l = static_cast<float>(lam[t]);
        parallel_rows(h, 64, threads, [&](int y0, int y1) {  // along rows
            for (int r = y0; r < y1; ++r) {
                const float* src = y.data() + static_cast<size_t>(r) * w;
                float* dst = tmp.data() + static_cast<size_t>(r) * w;
                for (int x = 0; x < w; ++x) {
                    float s = 0;
                    if (x >= q && x < w - q) {
                        const float* p = src + x - q;
                        for (int j = 0; j < ks; ++j) s += kv[j] * p[j];
                    } else {
                        for (int j = 0; j < ks; ++j) s += kv[j] * src[mirror(x + j - q, w)];
                    }
                    dst[x] = s;
                }
            }
        });
        parallel_rows(h, 64, threads, [&](int y0, int y1) {  // along columns, accumulated
            for (int r = y0; r < y1; ++r) {
                const float* rows[kSharpenKsize];
                for (int j = 0; j < ks; ++j) rows[j] = tmp.data() + static_cast<size_t>(mirror(r + j - q, h)) * w;
                float* dst = acc.data() + static_cast<size_t>(r) * w;
                for (int x = 0; x < w; ++x) {
                    float s = 0;
                    for (int j = 0; j < ks; ++j) s += kv[j] * rows[j][x];
                    dst[x] += l * s;
                }
            }
        });
    }
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int r = y0; r < y1; ++r)
            for (int x = 0; x < w; ++x) {
                const size_t i = static_cast<size_t>(r) * w + x;
                const float d = acc[i] - y[i];
                rgb[3 * i] += d;
                rgb[3 * i + 1] += d;
                rgb[3 * i + 2] += d;
            }
    });
    return true;
}
bool rgb_to_srgb8(const float* rgb, int w, int h, const double ccm[9], uint8_t* out, int threads) {
    if (!rgb || !ccm || !out || w < 1 || h < 1) return false;
    constexpr int kLut = 1 << 14;  // linear [0, 1] in 16384 steps to sRGB 8-bit
    static const std::vector<uint8_t> lut = [] {  // built once, thread-safe (C++11 static initialisation)
        std::vector<uint8_t> t(kLut + 1);
        for (int i = 0; i <= kLut; ++i) t[i] = srgb8(static_cast<double>(i) / kLut);
        return t;
    }();
    // NaN fails every comparison: !(v > 0) sends it to black rather than through the index
    auto enc = [&](double v) { return !(v > 0) ? lut[0] : v >= 1 ? lut[kLut] : lut[static_cast<int>(v * kLut + 0.5)]; };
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
