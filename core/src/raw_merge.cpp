// holoscope: raw noise model, photon transfer and burst merge (see raw_merge.hpp; the merge's integer arithmetic is
// defined in raw_merge_plan.hpp).
//
// Merge outline (a spatial-domain relative of HDR+'s robust temporal merge):
//  1. Each frame becomes a half-resolution grey image G (the sum of each 2x2 Bayer quad above black, normalised to the
//     reference's exposure x ISO), plus a per-quad clipped flag.
//  2. Alignment: a global translation by exhaustive search on a coarse pyramid level, refined level by level, then a
//     per-tile search around it on G (sum of absolute differences). Offsets are whole quads, so every shifted sample
//     keeps its CFA colour.
//  3. Robustness: per quad, the 3x3-quad sum of (aligned G - reference G) against its standard deviation predicted by
//     the noise model; weight 1 up to 3 sigma, 0 beyond 5 sigma.
//  4. Per raw sample: the weighted mean of the unclipped aligned samples (exposure-normalised); in a bracket the
//     weights are also inverse variances from the noise model at the level of the longest unclipped exposure.
// Every stage is integer arithmetic, so the result does not depend on the thread count, and the Vulkan path
// (core/vulkan/merge_vk.cpp) gives the same bits.
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/raw_merge.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <limits>
#include <map>
#include <numeric>
#include <tuple>

#include "holoscope/parallel.hpp"
#include "holoscope/raw_merge_plan.hpp"

namespace holoscope {

namespace {

inline int phase(int x, int y) { return ((y & 1) << 1) | (x & 1); }

double median_of(std::vector<double> v) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    const size_t n = v.size();
    return n & 1 ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]);
}

}  // namespace
int ptc_pair(const RawFrame& a, const RawFrame& b, int w, int h, int white, int tile, std::vector<double>& mean,
             std::vector<double>& var) {
    mean.clear();
    var.clear();
    if (!a.data || !b.data || w <= 0 || h <= 0 || tile < 2 || (tile & 1)) return 0;
    const int bx_n = w / tile, by_n = h / tile;
    std::vector<std::vector<double>> rm(static_cast<size_t>(by_n)), rv(static_cast<size_t>(by_n));
    parallel_tasks(by_n, 0, [&](int by) {
        for (int bx = 0; bx < bx_n; ++bx) {
            double sa = 0, sb = 0;
            bool clipped = false;
            for (int y = by * tile; y < (by + 1) * tile && !clipped; ++y) {
                const uint16_t* ra = a.data + static_cast<size_t>(y) * a.stride;
                const uint16_t* rb = b.data + static_cast<size_t>(y) * b.stride;
                for (int x = bx * tile; x < (bx + 1) * tile; ++x) {
                    if (ra[x] >= white - 2 || rb[x] >= white - 2) {
                        clipped = true;
                        break;
                    }
                    sa += ra[x] - a.black[phase(x, y)];
                    sb += rb[x] - b.black[phase(x, y)];
                }
            }
            if (clipped) continue;
            const double n = static_cast<double>(tile) * tile;
            const double k = sb > 0 && sa > 0 ? sa / sb : 1.0;
            double sd = 0, sd2 = 0;
            for (int y = by * tile; y < (by + 1) * tile; ++y) {
                const uint16_t* ra = a.data + static_cast<size_t>(y) * a.stride;
                const uint16_t* rb = b.data + static_cast<size_t>(y) * b.stride;
                for (int x = bx * tile; x < (bx + 1) * tile; ++x) {
                    const double d = (ra[x] - a.black[phase(x, y)]) - k * (rb[x] - b.black[phase(x, y)]);
                    sd += d;
                    sd2 += d * d;
                }
            }
            const double vd = (sd2 - sd * sd / n) / (n - 1);
            rm[static_cast<size_t>(by)].push_back(sa / n);
            rv[static_cast<size_t>(by)].push_back(vd / (1 + k * k));
        }
    });
    for (int by = 0; by < by_n; ++by) {
        mean.insert(mean.end(), rm[static_cast<size_t>(by)].begin(), rm[static_cast<size_t>(by)].end());
        var.insert(var.end(), rv[static_cast<size_t>(by)].begin(), rv[static_cast<size_t>(by)].end());
    }
    return static_cast<int>(mean.size());
}

LineFit fit_ptc(const std::vector<double>& mean, const std::vector<double>& var, int bins) {
    LineFit f;
    const size_t n = std::min(mean.size(), var.size());
    if (n < 16) return f;
    bins = std::max(2, std::min(bins, static_cast<int>(n / 8)));
    std::vector<size_t> idx(n);
    std::iota(idx.begin(), idx.end(), size_t(0));
    std::stable_sort(idx.begin(), idx.end(), [&](size_t i, size_t j) { return mean[i] < mean[j]; });
    std::vector<double> bm, bv;
    for (int k = 0; k < bins; ++k) {
        const size_t lo = n * static_cast<size_t>(k) / static_cast<size_t>(bins);
        const size_t hi = n * static_cast<size_t>(k + 1) / static_cast<size_t>(bins);
        std::vector<double> m, v;
        for (size_t i = lo; i < hi; ++i) {
            m.push_back(mean[idx[i]]);
            v.push_back(var[idx[i]]);
        }
        bm.push_back(median_of(m));
        bv.push_back(median_of(v));
    }
    double sw = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
    for (size_t k = 0; k < bm.size(); ++k) {
        const double wgt = bv[k] > 0 ? 1.0 / (bv[k] * bv[k]) : 0.0;
        sw += wgt;
        sx += wgt * bm[k];
        sy += wgt * bv[k];
        sxx += wgt * bm[k] * bm[k];
        sxy += wgt * bm[k] * bv[k];
    }
    const double det = sw * sxx - sx * sx;
    if (!(det > 0)) return f;
    f.slope = (sw * sxy - sx * sy) / det;
    f.intercept = (sy - f.slope * sx) / sw;
    f.bins = static_cast<int>(bm.size());
    double r2 = 0;
    for (size_t k = 0; k < bm.size(); ++k) {
        const double pred = f.slope * bm[k] + f.intercept;
        const double r = bv[k] > 0 ? (bv[k] - pred) / bv[k] : 0;
        r2 += r * r;
    }
    f.rms_rel = std::sqrt(r2 / static_cast<double>(bm.size()));
    return f;
}

NoiseModel fit_noise_model(const std::vector<double>& iso, const std::vector<double>& slope,
                           const std::vector<double>& intercept) {
    NoiseModel m;
    const size_t n = std::min(iso.size(), std::min(slope.size(), intercept.size()));
    if (n == 0) return m;
    double sxy = 0, sxx = 0;
    for (size_t i = 0; i < n; ++i) {
        sxy += iso[i] * slope[i];
        sxx += iso[i] * iso[i];
    }
    m.shot_per_iso = sxx > 0 ? std::max(0.0, sxy / sxx) : 0;
    // intercept = r * iso^2 + q
    double s1 = 0, sx = 0, sy = 0, sx2 = 0, sxyb = 0;
    for (size_t i = 0; i < n; ++i) {
        const double x = iso[i] * iso[i];
        s1 += 1;
        sx += x;
        sy += intercept[i];
        sx2 += x * x;
        sxyb += x * intercept[i];
    }
    const double det = s1 * sx2 - sx * sx;
    double r = det > 0 ? (s1 * sxyb - sx * sy) / det : 0;
    double q = det > 0 ? (sy - r * sx) / s1 : sy / s1;
    if (r < 0) {
        r = 0;
        q = sy / s1;
    }
    if (q < 0) {
        q = 0;
        r = sx2 > 0 ? std::max(0.0, sxyb / sx2) : 0;
    }
    m.read_per_iso2 = r;
    m.read_floor = q;
    return m;
}


namespace mq {

namespace {

struct IImg {
    int w = 0, h = 0;
    std::vector<int32_t> v;
    int32_t at(int x, int y) const { return v[static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(x)]; }
};

IImg down2(const IImg& s) {
    IImg d;
    d.w = s.w / 2;
    d.h = s.h / 2;
    d.v.resize(static_cast<size_t>(d.w) * static_cast<size_t>(d.h));
    for (int y = 0; y < d.h; ++y)
        for (int x = 0; x < d.w; ++x)
            d.v[static_cast<size_t>(y) * d.w + x] =
                (s.at(2 * x, 2 * y) + s.at(2 * x + 1, 2 * y) + s.at(2 * x, 2 * y + 1) + s.at(2 * x + 1, 2 * y + 1) + 2) >> 2;
    return d;
}

// Candidate offsets in [-r, r]^2 ordered by (|dx| + |dy|, dy, dx): the zero shift first, ties to the smaller shift.
std::vector<std::pair<int, int>> candidates(int r) {
    std::vector<std::pair<int, int>> c;
    for (int dy = -r; dy <= r; ++dy)
        for (int dx = -r; dx <= r; ++dx) c.emplace_back(dx, dy);
    std::stable_sort(c.begin(), c.end(), [](const std::pair<int, int>& a, const std::pair<int, int>& b) {
        const int ma = std::abs(a.first) + std::abs(a.second), mb = std::abs(b.first) + std::abs(b.second);
        if (ma != mb) return ma < mb;
        if (a.second != b.second) return a.second < b.second;
        return a.first < b.first;
    });
    return c;
}

// a * b as a 128-bit (hi, lo) pair.
void mul_u64(uint64_t a, uint64_t b, uint64_t& hi, uint64_t& lo) {
    const uint64_t a0 = a & 0xffffffffu, a1 = a >> 32, b0 = b & 0xffffffffu, b1 = b >> 32;
    const uint64_t p00 = a0 * b0, p01 = a0 * b1, p10 = a1 * b0, p11 = a1 * b1;
    const uint64_t mid = (p00 >> 32) + (p01 & 0xffffffffu) + (p10 & 0xffffffffu);
    lo = (p00 & 0xffffffffu) | (mid << 32);
    hi = p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32);
}

// a * b < c * d, exactly.
bool prod_less(uint64_t a, uint64_t b, uint64_t c, uint64_t d) {
    uint64_t h1, l1, h2, l2;
    mul_u64(a, b, h1, l1);
    mul_u64(c, d, h2, l2);
    return h1 < h2 || (h1 == h2 && l1 < l2);
}

// An unsigned 128-bit value: sums of products that may pass 2^64 (issue #80).
struct U128 {
    uint64_t hi = 0, lo = 0;
};
U128 mul128(uint64_t a, uint64_t b) {
    U128 r;
    mul_u64(a, b, r.hi, r.lo);
    return r;
}
U128 add128(U128 a, U128 b) {
    U128 r;
    r.lo = a.lo + b.lo;
    r.hi = a.hi + b.hi + (r.lo < a.lo ? 1 : 0);
    return r;
}
bool less128(U128 a, U128 b) { return a.hi < b.hi || (a.hi == b.hi && a.lo < b.lo); }
// floor(a / d), d > 0, for a quotient below 2^64 (restoring division; the common case a.hi == 0 is one division)
uint64_t div128(U128 a, uint64_t d) {
    if (a.hi == 0) return a.lo / d;
    uint64_t q = 0;
    U128 r;
    for (int b = 127; b >= 0; --b) {
        r.hi = (r.hi << 1) | (r.lo >> 63);
        r.lo = (r.lo << 1) | ((b >= 64 ? a.hi >> (b - 64) : a.lo >> b) & 1);
        if (r.hi || r.lo >= d) {
            r = add128(r, U128{~uint64_t(0), ~d + 1});  // r - d: r < 2d, so the borrow out of 128 bits cancels
            if (b < 64) q |= uint64_t(1) << b;
        }
    }
    return q;
}

// A region cost: sum / n, +inf when n == 0.
struct Cost {
    uint64_t s = 0;
    uint64_t n = 0;
};
bool less(const Cost& a, const Cost& b) {
    if (a.n == 0) return false;
    if (b.n == 0) return true;
    return prod_less(a.s, b.n, b.s, a.n);
}

// Sum of min(|F(x+dx, y+dy) - R(x, y)|, tau) over x in [m, w-m), y in [m, h-m) where F exists: truncated so that a
// moving object (a ghost) cannot outweigh the scene. Integer sums: the band split does not change the result.
Cost region_cost(const IImg& R, const IImg& F, int dx, int dy, int m, int64_t tau, int threads_max) {
    const int rows = std::max(0, R.h - 2 * m);
    const int bands = (rows + 15) / 16;
    std::vector<uint64_t> bs(static_cast<size_t>(bands), 0), bn(static_cast<size_t>(bands), 0);
    const int threads = threads_max == 1 || static_cast<int64_t>(R.w) * R.h <= (1 << 19) ? 1 : 0;
    const int xa = std::max(m, -dx), xb = std::min(R.w - m, F.w - dx);
    parallel_tasks(bands, threads, [&](int b) {
        uint64_t s = 0, n = 0;
        const int y1 = std::min(R.h - m, m + (b + 1) * 16);
        for (int y = m + b * 16; y < y1; ++y) {
            const int yy = y + dy;
            if (yy < 0 || yy >= F.h || xb <= xa) continue;
            const int32_t* fr = F.v.data() + static_cast<size_t>(yy) * F.w;
            const int32_t* rr = R.v.data() + static_cast<size_t>(y) * R.w;
            for (int x = xa; x < xb; ++x) {
                const int64_t d = std::llabs(static_cast<int64_t>(fr[x + dx]) - rr[x]);
                s += static_cast<uint64_t>(std::min(d, tau));
            }
            n += static_cast<uint64_t>(xb - xa);
        }
        bs[static_cast<size_t>(b)] = s;
        bn[static_cast<size_t>(b)] = n;
    });
    Cost c;
    for (int b = 0; b < bands; ++b) {
        c.s += bs[static_cast<size_t>(b)];
        c.n += bn[static_cast<size_t>(b)];
    }
    return c;
}

// Truncation of the global cost at level l: above noise (6 sigma at the half-resolution level, halved per level as the
// noise of a 4^l-pixel mean) and above a quarter of the level's 1-99 % range, so that sub-pixel residuals of the true
// offset and the scene's own contrast count in full and only outliers (a moving object) are capped.
int64_t level_tau(const IImg& Rl, double tau0, int l) {
    std::vector<int32_t> smp;
    const size_t step = std::max<size_t>(1, Rl.v.size() / 65536);
    for (size_t k = 0; k < Rl.v.size(); k += step) smp.push_back(Rl.v[k]);
    std::sort(smp.begin(), smp.end());
    const int64_t range = smp.empty() ? 0 : static_cast<int64_t>(smp[smp.size() * 99 / 100]) - smp[smp.size() / 100];
    return std::max<int64_t>({1, std::llround(tau0 / static_cast<double>(int64_t(1) << l)), range / 4});
}

using CostCache = std::map<std::tuple<int, int, int, int>, Cost>;

Cost cached_cost(CostCache& cache, const std::vector<IImg>& Rp, const std::vector<IImg>& Fp,
                 const std::vector<int64_t>& taus, int l, int dx, int dy, int m, int threads) {
    const auto key = std::make_tuple(l, dx, dy, m);
    const auto it = cache.find(key);
    if (it != cache.end()) return it->second;
    const Cost c = region_cost(Rp[static_cast<size_t>(l)], Fp[static_cast<size_t>(l)], dx, dy, m,
                               taus[static_cast<size_t>(l)], threads);
    cache.emplace(key, c);
    return c;
}

// Search +-r at level `from` around (sx, sy) (that level's units), then +-1 at each finer level.
std::pair<int, int> refine(const std::vector<IImg>& Rp, const std::vector<IImg>& Fp, const std::vector<int64_t>& taus,
                           int from, int sx, int sy, int r_from, CostCache& cache, int threads) {
    int gx = sx, gy = sy;
    for (int l = from; l >= 0; --l) {
        if (l != from) {
            gx *= 2;
            gy *= 2;
        }
        const int r = l == from ? r_from : 1;
        const int m = std::max(std::abs(gx), std::abs(gy)) + r;
        Cost best;  // +inf
        int bx = gx, by = gy;
        for (const auto& c : candidates(r)) {
            const Cost k = cached_cost(cache, Rp, Fp, taus, l, gx + c.first, gy + c.second, m, threads);
            if (less(k, best)) {
                best = k;
                bx = gx + c.first;
                by = gy + c.second;
            }
        }
        gx = bx;
        gy = by;
    }
    return {gx, gy};
}

int64_t tile_sad(const IImg& R, const IImg& F, int x0, int y0, int t, int dx, int dy, int64_t bound) {
    if (x0 + dx < 0 || y0 + dy < 0 || x0 + dx + t > F.w || y0 + dy + t > F.h) return -1;
    int64_t s = 0;
    for (int y = y0; y < y0 + t; ++y) {
        const int32_t* fr = F.v.data() + static_cast<size_t>(y + dy) * F.w + dx;
        const int32_t* rr = R.v.data() + static_cast<size_t>(y) * R.w;
        for (int x = x0; x < x0 + t; ++x) s += std::llabs(static_cast<int64_t>(fr[x]) - rr[x]);
        // the terms are non-negative: a partial sum at or above the bound cannot win (exact)
        if (bound >= 0 && s >= bound) return s;
    }
    return s;
}

IImg wrap(const Plan& pl, const std::vector<int32_t>& v) {
    IImg g;
    g.w = pl.W0;
    g.h = pl.H0;
    g.v = v;
    return g;
}

}  // namespace

bool make_plan(const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm,
               const MergeParams& p, Plan* pl) {
    const int nf = static_cast<int>(frames.size());
    if (nf < 1 || w < 4 || h < 4 || (w & 1) || (h & 1) || p.ref < 0 || p.ref >= nf || p.tile < 2 || white < 4 ||
        white > 65535)
        return false;
    for (const auto& f : frames) {
        if (!f.data || f.stride < w) return false;
        // Exposure and black levels reach std::llround below; non-finite values are UB there (CO-8).
        if (!std::isfinite(f.exposure_s)) return false;
        for (int k = 0; k < 4; ++k)
            if (!std::isfinite(static_cast<double>(f.black[k]))) return false;
    }
    Plan& P = *pl;
    P = Plan();
    P.nf = nf;
    P.w = w;
    P.h = h;
    P.W0 = w / 2;
    P.H0 = h / 2;
    P.white = white;
    P.clip_at = white - 2;
    P.ref = p.ref;
    P.tile = p.tile;
    P.tx_n = std::max(1, P.W0 / p.tile);
    P.ty_n = std::max(1, P.H0 / p.tile);
    P.search = p.search;
    P.coarse_levels = p.coarse_levels;
    P.coarse_search = p.coarse_search;
    P.align = p.align;
    P.default_noise = !nm.valid();
    const RawFrame& rf = frames[static_cast<size_t>(p.ref)];
    const double ref_e = rf.exposure_s * rf.iso;
    for (int i = 0; i < nf; ++i) {
        const RawFrame& f = frames[static_cast<size_t>(i)];
        const double e = f.exposure_s * f.iso;
        const double g = i == p.ref || !(ref_e > 0 && e > 0) ? 1.0 : e / ref_e;
        const int64_t gq = std::llround(g * 65536.0);
        if (gq < 1024 || gq > (int64_t(1) << 21)) return false;
        P.gq.push_back(gq);
        P.gain.push_back(static_cast<double>(gq) / 65536.0);
        std::array<int32_t, 4> b{};
        for (int k = 0; k < 4; ++k) {
            const int64_t v = std::llround(static_cast<double>(f.black[k]) * 16.0);
            if (v < 0 || v > 16 * static_cast<int64_t>(white)) return false;
            b[static_cast<size_t>(k)] = static_cast<int32_t>(v);
        }
        P.bq.push_back(b);
        P.shot.push_back(P.default_noise ? 1.0 : nm.shot(f.iso));
        P.read.push_back(P.default_noise ? 4.0 : nm.read(f.iso));
        if (P.gq[static_cast<size_t>(i)] != P.gq[0] || f.iso != frames[0].iso) P.uniform = false;
    }
    const double c_margin = 32.0 * (1.0 - 2.0 / 3.14159265358979323846);
    const size_t r = static_cast<size_t>(p.ref);
    for (int i = 0; i < nf; ++i) {
        const size_t k = static_cast<size_t>(i);
        const double gi = P.gain[k], gr = P.gain[r];
        const int64_t a16 = std::llround(16.0 * 1024.0 * (P.read[r] / (gr * gr) + P.read[k] / (gi * gi)));
        const int64_t b16 = std::llround(16.0 * 16.0 * (P.shot[r] / gr + P.shot[k] / gi));
        P.A16.push_back(a16);
        P.B16.push_back(b16);
        P.Ca.push_back(std::llround(c_margin * static_cast<double>(a16)));
        P.Cb.push_back(std::llround(c_margin * static_cast<double>(b16)));
        P.Sh.push_back(std::llround(P.shot[k] / gi * 4096.0));
        P.Rd.push_back(std::llround(P.read[k] / (gi * gi) * 65536.0));
        if (P.gq[k] < P.gq[static_cast<size_t>(P.shortest)]) P.shortest = i;
    }
    const size_t s = static_cast<size_t>(P.shortest);
    for (int ph = 0; ph < 4; ++ph)
        P.clip_out[static_cast<size_t>(ph)] = static_cast<int32_t>(
            rdiv((16 * static_cast<int64_t>(white) - P.bq[s][static_cast<size_t>(ph)]) * 65536, P.gq[s]));
    return true;
}

std::vector<std::pair<int, int>> search_order(int r) { return candidates(r); }

void grey(const Plan& pl, const RawFrame& f, int i, std::vector<int32_t>& G, std::vector<uint8_t>& C, int threads) {
    G.assign(static_cast<size_t>(pl.W0) * pl.H0, 0);
    C.assign(static_cast<size_t>(pl.W0) * pl.H0, 0);
    const auto& b = pl.bq[static_cast<size_t>(i)];
    const int64_t gq = pl.gq[static_cast<size_t>(i)];
    parallel_rows(pl.H0, 16, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            const uint16_t* r0 = f.data + static_cast<size_t>(2 * y) * f.stride;
            const uint16_t* r1 = r0 + f.stride;
            for (int x = 0; x < pl.W0; ++x) {
                const int a = r0[2 * x], bb = r0[2 * x + 1], c = r1[2 * x], d = r1[2 * x + 1];
                const int64_t s = (16 * a - b[0]) + (16 * bb - b[1]) + (16 * c - b[2]) + (16 * d - b[3]);
                const size_t k = static_cast<size_t>(y) * pl.W0 + x;
                G[k] = static_cast<int32_t>(rdiv(s * 65536, gq));
                C[k] = (a >= pl.clip_at || bb >= pl.clip_at || c >= pl.clip_at || d >= pl.clip_at) ? 1 : 0;
            }
        }
    });
}

std::pair<int, int> global_offset(const Plan& pl, const std::vector<int32_t>& Gr, const std::vector<int32_t>& Gi, int i,
                                  int threads) {
    std::vector<IImg> Rp{wrap(pl, Gr)}, Fp{wrap(pl, Gi)};
    for (int l = 0; l < pl.coarse_levels && Rp.back().w >= 32 && Rp.back().h >= 32; ++l) Rp.push_back(down2(Rp.back()));
    while (Fp.size() < Rp.size()) Fp.push_back(down2(Fp.back()));
    int64_t sum = 0;
    for (int32_t v : Gr) sum += v;
    const double Lm = std::max(0.0, static_cast<double>(sum) / static_cast<double>(Gr.size()));
    const size_t k = static_cast<size_t>(i);
    const double tau0 = 6.0 * std::sqrt((static_cast<double>(pl.A16[k]) + static_cast<double>(pl.B16[k]) * Lm) / 16.0);
    const int top = static_cast<int>(Rp.size()) - 1;
    std::vector<int64_t> taus;
    for (int l = 0; l <= top; ++l) taus.push_back(level_tau(Rp[static_cast<size_t>(l)], tau0, l));
    const IImg& Rt = Rp[static_cast<size_t>(top)];
    // the search may not use more than a quarter of the level's size, so the compared region stays large
    const int r = std::max(1, std::min(pl.coarse_search, std::min(Rt.w, Rt.h) / 4));
    CostCache cache;
    const auto a = refine(Rp, Fp, taus, top, 0, 0, r, cache, threads);
    const auto b = refine(Rp, Fp, taus, top, 0, 0, 1, cache, threads);
    std::pair<int, int> best = a;
    const int m = std::max(std::max(std::abs(a.first), std::abs(a.second)), std::max(std::abs(b.first), std::abs(b.second)));
    if (a != b) {
        const Cost ca = cached_cost(cache, Rp, Fp, taus, 0, a.first, a.second, m, threads);
        const Cost cb = cached_cost(cache, Rp, Fp, taus, 0, b.first, b.second, m, threads);
        best = less(ca, cb) ? a : less(cb, ca) ? b
               : (std::abs(a.first) + std::abs(a.second) <= std::abs(b.first) + std::abs(b.second) ? a : b);
    }
    // A shift must earn its place: it is kept only if it lowers the cost by more than 2 % against no shift
    // (49 c0 > 50 c, exactly). Along a direction without texture noise alone picks a random shift.
    if (best.first != 0 || best.second != 0) {
        const int mm = std::max(std::abs(best.first), std::abs(best.second));
        const Cost c0 = cached_cost(cache, Rp, Fp, taus, 0, 0, 0, mm, threads);
        const Cost cb = cached_cost(cache, Rp, Fp, taus, 0, best.first, best.second, mm, threads);
        const bool earns = c0.n && cb.n && prod_less(50 * cb.s, c0.n, 49 * c0.s, cb.n);
        if (!earns) return {0, 0};
    }
    return best;
}

void tile_offsets(const Plan& pl, const std::vector<int32_t>& Gr, const std::vector<uint8_t>& Cr,
                  const std::vector<int32_t>& Gi, int i, std::pair<int, int> go, int32_t* tdx, int32_t* tdy,
                  int threads) {
    const IImg R = wrap(pl, Gr), F = wrap(pl, Gi);
    const auto cand = candidates(pl.search);
    const size_t fi = static_cast<size_t>(i);
    parallel_tasks(pl.ty_n, threads, [&](int ty) {
        for (int tx = 0; tx < pl.tx_n; ++tx) {
            const int x0 = tx * pl.tile, y0 = ty * pl.tile;
            const int t = std::min(pl.tile, std::min(pl.W0 - x0, pl.H0 - y0));
            const size_t o = static_cast<size_t>(ty) * pl.tx_n + tx;
            tdx[o] = go.first;
            tdy[o] = go.second;
            // A reference clipped in the tile carries no position there (a bracket's flat clipped area matches a
            // wrong shift): such a tile keeps the global offset.
            bool ref_clipped = false;
            int64_t lsum = 0;
            for (int y = y0; y < y0 + t; ++y)
                for (int x = x0; x < x0 + t; ++x) {
                    ref_clipped |= Cr[static_cast<size_t>(y) * pl.W0 + x] != 0;
                    lsum += R.at(x, y);
                }
            if (ref_clipped) continue;
            const int64_t sg = tile_sad(R, F, x0, y0, t, go.first, go.second, -1);
            if (sg < 0) continue;  // the global offset pushes the tile partly outside: its inside samples are aligned
            int64_t best = -1;
            int bx = go.first, by = go.second;
            for (const auto& c : cand) {
                const int64_t s = tile_sad(R, F, x0, y0, t, go.first + c.first, go.second + c.second, best);
                if (s >= 0 && (best < 0 || s < best)) {
                    best = s;
                    bx = go.first + c.first;
                    by = go.second + c.second;
                }
            }
            // A tile leaves the global offset only for an improvement noise cannot explain (raw_merge_plan.hpp).
            if (best < 0 || !(20 * best < 19 * sg)) continue;
            // 16 d^2 > Ca t^2 + Cb max(0, Lsum), in 128 bits: either side may pass 2^64 (issue #80)
            const uint64_t d4 = 4 * static_cast<uint64_t>(sg - best);
            const U128 rhs = add128(mul128(static_cast<uint64_t>(pl.Ca[fi]), static_cast<uint64_t>(t) * t),
                                    mul128(static_cast<uint64_t>(pl.Cb[fi]),
                                           static_cast<uint64_t>(std::max<int64_t>(0, lsum))));
            if (less128(rhs, mul128(d4, d4))) {
                tdx[o] = bx;
                tdy[o] = by;
            }
        }
    });
}

namespace {
// Every comparison is a product against a product, exact in 128 bits: S^2 and n V16 times a factor may pass 2^64
// (issue #80). |S| < 2^34 (9 differences of 30-bit greys), so 512 |S| fits 64 bits.
int32_t weight_q8(int64_t S, int n, int64_t V16) {
    if (n == 0) return 0;
    const uint64_t a = S < 0 ? 0 - static_cast<uint64_t>(S) : static_cast<uint64_t>(S);
    if (V16 <= 0) return a == 0 ? kWeightOne : 0;
    const uint64_t v = static_cast<uint64_t>(V16), un = static_cast<uint64_t>(n);
    if (!prod_less(9 * un, v, 4 * a, 4 * a)) return kWeightOne;  // 16 S^2 <= 9 n V16
    if (!prod_less(4 * a, 4 * a, 25 * un, v)) return 0;          // 16 S^2 >= 25 n V16
    // the largest m in [384, 640) with m^2 n V16 <= 2^18 S^2, i.e. m = floor(128 z)
    int lo = 384, hi = 639;
    while (lo < hi) {
        const int mid = (lo + hi + 1) / 2;
        if (!prod_less(512 * a, 512 * a, static_cast<uint64_t>(mid) * static_cast<uint64_t>(mid) * un, v)) lo = mid;
        else hi = mid - 1;
    }
    return 640 - lo;
}
}  // namespace

void weights(const Plan& pl, const std::vector<int32_t>& Gr, const std::vector<uint8_t>& Cr,
             const std::vector<int32_t>& Gi, const std::vector<uint8_t>& Ci, int i, const int32_t* tdx,
             const int32_t* tdy, std::vector<int32_t>& W, int threads) {
    const int W0 = pl.W0, H0 = pl.H0;
    W.assign(static_cast<size_t>(W0) * H0, kWeightOne);
    if (i == pl.ref) return;
    std::vector<int32_t> Dq(static_cast<size_t>(W0) * H0, 0);
    std::vector<uint8_t> Vq(static_cast<size_t>(W0) * H0, 0), Kq(static_cast<size_t>(W0) * H0, 0);
    parallel_rows(H0, 16, threads, [&](int y0, int y1) {
        for (int ny = y0; ny < y1; ++ny) {
            const int ty = std::min(ny / pl.tile, pl.ty_n - 1);
            for (int nx = 0; nx < W0; ++nx) {
                const int tx = std::min(nx / pl.tile, pl.tx_n - 1);
                const size_t t = static_cast<size_t>(ty) * pl.tx_n + tx, k = static_cast<size_t>(ny) * W0 + nx;
                const int sx = nx + tdx[t], sy = ny + tdy[t];
                if (sx < 0 || sy < 0 || sx >= W0 || sy >= H0) continue;
                const size_t ks = static_cast<size_t>(sy) * W0 + sx;
                Vq[k] = 1;
                Kq[k] = Cr[k] || Ci[ks];
                Dq[k] = Gi[ks] - Gr[k];
            }
        }
    });
    const size_t fi = static_cast<size_t>(i);
    parallel_rows(H0, 16, threads, [&](int y0, int y1) {
        for (int qy = y0; qy < y1; ++qy)
            for (int qx = 0; qx < W0; ++qx) {
                int64_t s = 0;
                int n = 0;
                bool clipped = false;
                for (int ny = std::max(0, qy - 1); ny <= std::min(H0 - 1, qy + 1); ++ny)
                    for (int nx = std::max(0, qx - 1); nx <= std::min(W0 - 1, qx + 1); ++nx) {
                        const size_t k = static_cast<size_t>(ny) * W0 + nx;
                        if (!Vq[k]) continue;
                        clipped |= Kq[k] != 0;
                        s += Dq[k];
                        ++n;
                    }
                const size_t q = static_cast<size_t>(qy) * W0 + qx;
                if (n > 0 && clipped) {
                    W[q] = kWeightOne;
                    continue;
                }
                const int64_t L = std::max<int64_t>(0, Gr[q]);
                W[q] = weight_q8(s, n, pl.A16[fi] + pl.B16[fi] * L);
            }
    });
}

void sample_merge(const Plan& pl, const std::vector<RawFrame>& frames, const std::vector<int32_t>& tdx,
                  const std::vector<int32_t>& tdy, const std::vector<std::vector<int32_t>>& W,
                  std::vector<int32_t>& out, std::vector<uint8_t>& clip, int threads) {
    const int w = pl.w, h = pl.h, nf = pl.nf;
    out.assign(static_cast<size_t>(w) * h, 0);
    clip.assign(static_cast<size_t>(w) * h, 0);
    const size_t per_frame = static_cast<size_t>(pl.tx_n) * pl.ty_n;
    parallel_rows(h, 16, threads, [&](int y0, int y1) {
        std::vector<int64_t> Y(static_cast<size_t>(nf));
        std::vector<int32_t> wv(static_cast<size_t>(nf));
        std::vector<char> ok(static_cast<size_t>(nf));
        for (int y = y0; y < y1; ++y) {
            const int qy = y / 2;
            const size_t trow = static_cast<size_t>(std::min(qy / pl.tile, pl.ty_n - 1)) * pl.tx_n;
            for (int x = 0; x < w; ++x) {
                const int qx = x / 2, ph = phase(x, y);
                const size_t tk = trow + static_cast<size_t>(std::min(qx / pl.tile, pl.tx_n - 1));
                int anchor = -1;
                for (int i = 0; i < nf; ++i) {
                    const size_t fi = static_cast<size_t>(i);
                    ok[fi] = 0;
                    const int dx = i == pl.ref ? 0 : tdx[fi * per_frame + tk];
                    const int dy = i == pl.ref ? 0 : tdy[fi * per_frame + tk];
                    const int sx = x + 2 * dx, sy = y + 2 * dy;
                    if (sx < 0 || sy < 0 || sx >= w || sy >= h) continue;
                    const RawFrame& f = frames[fi];
                    const int r = f.data[static_cast<size_t>(sy) * f.stride + sx];
                    if (r >= pl.clip_at) continue;
                    wv[fi] = W[fi][static_cast<size_t>(qy) * pl.W0 + qx];
                    if (wv[fi] <= 0) continue;
                    Y[fi] = rdiv((16 * static_cast<int64_t>(r) - pl.bq[fi][static_cast<size_t>(ph)]) * 65536, pl.gq[fi]);
                    ok[fi] = 1;
                    if (anchor < 0 || pl.gq[fi] > pl.gq[static_cast<size_t>(anchor)]) anchor = i;
                }
                const size_t o = static_cast<size_t>(y) * w + x;
                if (anchor < 0) {
                    out[o] = pl.clip_out[static_cast<size_t>(ph)];
                    clip[o] = 1;
                    continue;
                }
                if (pl.uniform) {
                    int64_t num = 0, den = 0;
                    for (int i = 0; i < nf; ++i)
                        if (ok[static_cast<size_t>(i)]) {
                            num += wv[static_cast<size_t>(i)] * Y[static_cast<size_t>(i)];
                            den += wv[static_cast<size_t>(i)];
                        }
                    out[o] = static_cast<int32_t>(rdiv(num, den));
                    continue;
                }
                const uint64_t yh = static_cast<uint64_t>(std::max<int64_t>(0, Y[static_cast<size_t>(anchor)]));
                uint64_t vmax = 0;
                for (int i = 0; i < nf; ++i)
                    if (ok[static_cast<size_t>(i)])
                        vmax = std::max(vmax, static_cast<uint64_t>(pl.Sh[static_cast<size_t>(i)]) * yh +
                                                  static_cast<uint64_t>(pl.Rd[static_cast<size_t>(i)]));
                int sh = 0;
                while ((vmax >> sh) >= (uint64_t(1) << 16)) ++sh;
                // Samples are summed above the pixel's smallest one, so every term is >= 0 for any black level and
                // gain (a fixed bias let a far-below-black sample wrap, issue #80), in 128 bits. The rounded mean is
                // the same integer as with any bias that never wraps: the GPU's, inside its envelope.
                int64_t ymin = INT64_MAX;
                for (int i = 0; i < nf; ++i)
                    if (ok[static_cast<size_t>(i)]) ymin = std::min(ymin, Y[static_cast<size_t>(i)]);
                U128 num;
                uint64_t den = 0;
                for (int i = 0; i < nf; ++i) {
                    const size_t fi = static_cast<size_t>(i);
                    if (!ok[fi]) continue;
                    const uint64_t v = (static_cast<uint64_t>(pl.Sh[fi]) * yh + static_cast<uint64_t>(pl.Rd[fi])) >> sh;
                    const uint64_t inv = (uint64_t(1) << 27) / std::max<uint64_t>(1, v);
                    const uint64_t wt = static_cast<uint64_t>(wv[fi]) * inv;
                    num = add128(num, mul128(wt, static_cast<uint64_t>(Y[fi] - ymin)));
                    den += wt;
                }
                out[o] = static_cast<int32_t>(static_cast<int64_t>(div128(add128(num, U128{0, den / 2}), den)) + ymin);
            }
        }
    });
}

void merge_stats(const Plan& pl, const std::vector<int>& gdx, const std::vector<int>& gdy,
                 const std::vector<int32_t>& tdx, const std::vector<int32_t>& tdy,
                 const std::vector<std::vector<int32_t>>& W, const std::vector<uint8_t>& clip, MergeStats* st) {
    st->frames = pl.nf;
    st->tiles_x = pl.tx_n;
    st->tiles_y = pl.ty_n;
    st->global_dx = gdx;
    st->global_dy = gdy;
    st->tile_dx.assign(tdx.begin(), tdx.end());
    st->tile_dy.assign(tdy.begin(), tdy.end());
    int64_t ws = 0, wn = 0, wz = 0, cl = 0;
    for (int i = 0; i < pl.nf; ++i) {
        if (i == pl.ref) continue;
        for (int32_t v : W[static_cast<size_t>(i)]) {
            ws += v;
            ++wn;
            wz += v == 0;
        }
    }
    for (uint8_t c : clip) cl += c;
    st->mean_weight = wn ? static_cast<double>(ws) / (static_cast<double>(kWeightOne) * static_cast<double>(wn)) : 1.0;
    st->rejected_fraction = wn ? static_cast<double>(wz) / static_cast<double>(wn) : 0.0;
    st->clipped_out = cl;
    st->default_noise = pl.default_noise;
}

}  // namespace mq

bool merge_raw(const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm,
               const MergeParams& p, std::vector<float>& out, std::vector<uint8_t>* clip_mask, MergeStats* st) {
    mq::Plan pl;
    if (!mq::make_plan(frames, w, h, white, nm, p, &pl)) return false;
    using clk = std::chrono::steady_clock;
    auto ms_since = [](clk::time_point t) { return std::chrono::duration<double, std::milli>(clk::now() - t).count(); };
    const int nf = pl.nf;
    auto t_stage = clk::now();
    std::vector<std::vector<int32_t>> G(static_cast<size_t>(nf));
    std::vector<std::vector<uint8_t>> C(static_cast<size_t>(nf));
    for (int i = 0; i < nf; ++i)
        mq::grey(pl, frames[static_cast<size_t>(i)], i, G[static_cast<size_t>(i)], C[static_cast<size_t>(i)], p.threads);
    const double ms_grey = ms_since(t_stage);
    t_stage = clk::now();
    const size_t per_frame = static_cast<size_t>(pl.tx_n) * pl.ty_n;
    std::vector<int32_t> tdx(per_frame * nf, 0), tdy(per_frame * nf, 0);
    std::vector<int> gdx(static_cast<size_t>(nf), 0), gdy(static_cast<size_t>(nf), 0);
    double ms_global = 0;
    const size_t r = static_cast<size_t>(pl.ref);
    if (pl.align && nf > 1) {
        for (int i = 0; i < nf; ++i) {
            if (i == pl.ref) continue;
            const size_t fi = static_cast<size_t>(i);
            const auto t_go = clk::now();
            const auto go = mq::global_offset(pl, G[r], G[fi], i);
            ms_global += ms_since(t_go);
            gdx[fi] = go.first;
            gdy[fi] = go.second;
            mq::tile_offsets(pl, G[r], C[r], G[fi], i, go, tdx.data() + fi * per_frame, tdy.data() + fi * per_frame,
                             p.threads);
        }
    }
    const double ms_align = ms_since(t_stage);
    t_stage = clk::now();
    std::vector<std::vector<int32_t>> W(static_cast<size_t>(nf));
    for (int i = 0; i < nf; ++i) {
        const size_t fi = static_cast<size_t>(i);
        mq::weights(pl, G[r], C[r], G[fi], C[fi], i, tdx.data() + fi * per_frame, tdy.data() + fi * per_frame, W[fi],
                    p.threads);
    }
    const double ms_weights = ms_since(t_stage);
    t_stage = clk::now();
    std::vector<int32_t> q;
    std::vector<uint8_t> clip;
    mq::sample_merge(pl, frames, tdx, tdy, W, q, clip, p.threads);
    out.resize(q.size());
    for (size_t k = 0; k < q.size(); ++k) out[k] = static_cast<float>(q[k]) / 16.0f;
    if (clip_mask) *clip_mask = clip;
    const double ms_merge = ms_since(t_stage);
    if (st) mq::merge_stats(pl, gdx, gdy, tdx, tdy, W, clip, st);
    if (st) {
        st->ms_grey = ms_grey;
        st->ms_align = ms_align;
        st->ms_global = ms_global;
        st->ms_weights = ms_weights;
        st->ms_merge = ms_merge;
    }
    return true;
}

}  // namespace holoscope