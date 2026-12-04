// holoscope: raw noise model, photon transfer and burst merge (see raw_merge.hpp).
//
// Merge outline (a spatial-domain relative of HDR+'s robust temporal merge):
//  1. Each frame becomes a half-resolution grey image G (mean of each 2x2 Bayer quad above black, divided by the
//     frame's exposure x ISO gain relative to the reference), plus a per-quad clipped flag.
//  2. Alignment: a global translation by exhaustive search on a coarse pyramid level, refined level by level, then a
//     per-tile search around it on G (sum of absolute differences). Offsets are whole quads, so every shifted sample
//     keeps its CFA colour.
//  3. Robustness: per quad, the 3x3-quad mean of (aligned G - reference G) against its standard deviation predicted by
//     the noise model; weight 1 up to z_full sigma, 0 beyond z_zero sigma.
//  4. Per raw sample: inverse-variance weighted mean of the unclipped aligned samples (exposure-normalised), the
//     variances from the noise model at the level of the longest unclipped exposure.
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/raw_merge.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <tuple>
#include <numeric>

#include "holoscope/parallel.hpp"

namespace holoscope {

namespace {

inline int phase(int x, int y) { return ((y & 1) << 1) | (x & 1); }

double median_of(std::vector<double> v) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    const size_t n = v.size();
    return n & 1 ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]);
}

struct Img {
    int w = 0, h = 0;
    std::vector<float> v;
    float at(int x, int y) const { return v[static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(x)]; }
};

Img down2(const Img& s) {
    Img d;
    d.w = s.w / 2;
    d.h = s.h / 2;
    d.v.resize(static_cast<size_t>(d.w) * static_cast<size_t>(d.h));
    for (int y = 0; y < d.h; ++y)
        for (int x = 0; x < d.w; ++x)
            d.v[static_cast<size_t>(y) * d.w + x] =
                ((s.at(2 * x, 2 * y) + s.at(2 * x + 1, 2 * y)) + (s.at(2 * x, 2 * y + 1) + s.at(2 * x + 1, 2 * y + 1))) *
                0.25f;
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

// Mean min(|F(x+dx, y+dy) - R(x, y)|, tau) over x in [m, w-m), y in [m, h-m): truncated so that a moving object
// (a ghost) cannot outweigh the scene.
// Rows are summed in parallel bands of 16 and the band sums added in band order, so the result does not depend on the
// number of threads.
double region_cost(const Img& R, const Img& F, int dx, int dy, int m, double tau) {
    const int rows = std::max(0, R.h - 2 * m);
    const int bands = (rows + 15) / 16;
    std::vector<double> bs(static_cast<size_t>(bands), 0.0);
    std::vector<int64_t> bn(static_cast<size_t>(bands), 0);
    // threads only where they pay: the coarse search calls this hundreds of times on small images
    const int threads = static_cast<int64_t>(R.w) * R.h > (1 << 19) ? 0 : 1;
    parallel_tasks(bands, threads, [&](int b) {
        double s = 0;
        int64_t n = 0;
        const int y1 = std::min(R.h - m, m + (b + 1) * 16);
        // the x range where F(x + dx) exists, once per call: the same samples in the same order as a per-pixel test
        const int xa = std::max(m, -dx), xb = std::min(R.w - m, F.w - dx);
        for (int y = m + b * 16; y < y1; ++y) {
            const int yy = y + dy;
            if (yy < 0 || yy >= F.h || xb <= xa) continue;
            const float* fr = F.v.data() + static_cast<size_t>(yy) * F.w;
            const float* rr = R.v.data() + static_cast<size_t>(y) * R.w;
            for (int x = xa; x < xb; ++x)
                s += std::min(tau, std::fabs(static_cast<double>(fr[x + dx]) - static_cast<double>(rr[x])));
            n += xb - xa;
        }
        bs[static_cast<size_t>(b)] = s;
        bn[static_cast<size_t>(b)] = n;
    });
    double s = 0;
    int64_t n = 0;
    for (int b = 0; b < bands; ++b) {
        s += bs[static_cast<size_t>(b)];
        n += bn[static_cast<size_t>(b)];
    }
    return n ? s / static_cast<double>(n) : std::numeric_limits<double>::infinity();
}

// Truncation of the global cost at level l: above noise (6 sigma; tau0 at the half-resolution level, halved per level
// as the noise of a 4^l-pixel mean) and above a quarter of the scene's 1-99 % range, so that sub-pixel residuals of
// the true offset and the scene's own contrast count in full and only outliers (a moving object) are capped.
double level_tau(const Img& Rl, double tau0, int l) {
    std::vector<float> smp;
    const size_t step = std::max<size_t>(1, Rl.v.size() / 65536);
    for (size_t k = 0; k < Rl.v.size(); k += step) smp.push_back(Rl.v[k]);
    std::sort(smp.begin(), smp.end());
    const double range = smp.empty() ? 0.0 : smp[smp.size() * 99 / 100] - smp[smp.size() / 100];
    return std::max({1e-3, tau0 / static_cast<double>(1 << l), 0.25 * range});
}

// region_cost results of one global search by (level, dx, dy, margin): the two refinements of global_offset often
// walk the same path, and a cost is a pure function of these (the images and taus fixed).
using CostCache = std::map<std::tuple<int, int, int, int>, double>;

double cached_cost(CostCache& cache, const std::vector<Img>& Rp, const std::vector<Img>& Fp,
                   const std::vector<double>& taus, int l, int dx, int dy, int m) {
    const auto key = std::make_tuple(l, dx, dy, m);
    const auto it = cache.find(key);
    if (it != cache.end()) return it->second;
    const double c = region_cost(Rp[static_cast<size_t>(l)], Fp[static_cast<size_t>(l)], dx, dy, m,
                                 taus[static_cast<size_t>(l)]);
    cache.emplace(key, c);
    return c;
}

// Search +-r at level `from` around (sx, sy) (that level's units), then +-1 at each finer level.
std::pair<int, int> refine(const std::vector<Img>& Rp, const std::vector<Img>& Fp, const std::vector<double>& taus,
                           int from, int sx, int sy, int r_from, CostCache& cache) {
    int gx = sx, gy = sy;
    for (int l = from; l >= 0; --l) {
        if (l != from) {
            gx *= 2;
            gy *= 2;
        }
        const int r = l == from ? r_from : 1;
        const int m = std::max(std::abs(gx), std::abs(gy)) + r;
        double best = std::numeric_limits<double>::infinity();
        int bx = gx, by = gy;
        const auto cand = candidates(r);
        // candidates in parallel when each cost is small (region_cost then runs on one thread), the choice in order
        std::vector<double> cost(cand.size());
        std::vector<int> todo;
        for (size_t k = 0; k < cand.size(); ++k) {
            const auto it = cache.find(std::make_tuple(l, gx + cand[k].first, gy + cand[k].second, m));
            if (it != cache.end()) cost[k] = it->second;
            else todo.push_back(static_cast<int>(k));
        }
        const bool small = static_cast<int64_t>(Rp[static_cast<size_t>(l)].w) * Rp[static_cast<size_t>(l)].h <= (1 << 19);
        parallel_tasks(static_cast<int>(todo.size()), small ? 0 : 1, [&](int j) {
            const size_t k = static_cast<size_t>(todo[static_cast<size_t>(j)]);
            cost[k] = region_cost(Rp[static_cast<size_t>(l)], Fp[static_cast<size_t>(l)], gx + cand[k].first,
                                  gy + cand[k].second, m, taus[static_cast<size_t>(l)]);
        });
        for (int k : todo)
            cache.emplace(std::make_tuple(l, gx + cand[static_cast<size_t>(k)].first, gy + cand[static_cast<size_t>(k)].second, m),
                          cost[static_cast<size_t>(k)]);
        for (size_t k = 0; k < cand.size(); ++k) {
            if (cost[k] < best) {
                best = cost[k];
                bx = gx + cand[k].first;
                by = gy + cand[k].second;
            }
        }
        gx = bx;
        gy = by;
    }
    return {gx, gy};
}

// Global translation: a wide search at the coarsest level refined down, and the zero shift refined down (a true
// shift below one coarse pixel, or a periodic scene such as a grid or a ruler, can make the coarse winner an alias).
// The two candidates are compared at full (half-resolution) detail; ties go to the smaller shift.
std::pair<int, int> global_offset(const std::vector<Img>& Rp, const std::vector<Img>& Fp, int coarse_search,
                                  double tau0) {
    const int top = static_cast<int>(Rp.size()) - 1;
    std::vector<double> taus;
    for (int l = 0; l <= top; ++l) taus.push_back(level_tau(Rp[static_cast<size_t>(l)], tau0, l));
    const Img& Rt = Rp[static_cast<size_t>(top)];
    // the search may not use more than a quarter of the level's size, so the compared region stays large
    const int r = std::max(1, std::min(coarse_search, std::min(Rt.w, Rt.h) / 4));
    CostCache cache;
    const auto a = refine(Rp, Fp, taus, top, 0, 0, r, cache);
    const auto b = refine(Rp, Fp, taus, top, 0, 0, 1, cache);
    std::pair<int, int> best = a;
    const int m = std::max(std::max(std::abs(a.first), std::abs(a.second)), std::max(std::abs(b.first), std::abs(b.second)));
    if (a != b) {
        const double ca = cached_cost(cache, Rp, Fp, taus, 0, a.first, a.second, m);
        const double cb = cached_cost(cache, Rp, Fp, taus, 0, b.first, b.second, m);
        best = ca < cb ? a : cb < ca ? b
               : (std::abs(a.first) + std::abs(a.second) <= std::abs(b.first) + std::abs(b.second) ? a : b);
    }
    // A shift must earn its place: it is kept only if it lowers the cost by more than 2 % against no shift. Along a
    // direction without texture (a flat field, a scene varying in one axis) noise alone picks a random shift that
    // would only push samples off the frame.
    if (best.first != 0 || best.second != 0) {
        const int mm = std::max(std::abs(best.first), std::abs(best.second));
        const double c0 = cached_cost(cache, Rp, Fp, taus, 0, 0, 0, mm);
        const double cbest = cached_cost(cache, Rp, Fp, taus, 0, best.first, best.second, mm);
        if (!(c0 - cbest > 0.02 * c0)) return {0, 0};
    }
    return best;
}
// SAD of the tile [x0, x0+t) x [y0, y0+t) of R against F shifted by (dx, dy); +inf if the shift leaves F.
double tile_sad(const Img& R, const Img& F, int x0, int y0, int t, int dx, int dy) {
    if (x0 + dx < 0 || y0 + dy < 0 || x0 + dx + t > F.w || y0 + dy + t > F.h) return std::numeric_limits<double>::infinity();
    double s = 0;
    for (int y = y0; y < y0 + t; ++y)
        for (int x = x0; x < x0 + t; ++x)
            s += std::fabs(static_cast<double>(F.at(x + dx, y + dy)) - static_cast<double>(R.at(x, y)));
    return s;
}

// tile_sad, but it stops once the running sum reaches `bound` (the result is then >= bound and only that is known).
// The terms are non-negative and summed in the same order, so a sum below the bound equals tile_sad exactly: a search
// that keeps strictly smaller sums picks the same candidate as one without the bound.
double tile_sad_bounded(const Img& R, const Img& F, int x0, int y0, int t, int dx, int dy, double bound) {
    if (x0 + dx < 0 || y0 + dy < 0 || x0 + dx + t > F.w || y0 + dy + t > F.h) return std::numeric_limits<double>::infinity();
    double s = 0;
    for (int y = y0; y < y0 + t; ++y) {
        for (int x = x0; x < x0 + t; ++x)
            s += std::fabs(static_cast<double>(F.at(x + dx, y + dy)) - static_cast<double>(R.at(x, y)));
        if (s >= bound) return s;
    }
    return s;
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

bool merge_raw(const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm_in,
               const MergeParams& p, std::vector<float>& out, std::vector<uint8_t>* clip_mask, MergeStats* st) {
    const int nf = static_cast<int>(frames.size());
    if (nf < 1 || w < 4 || h < 4 || (w & 1) || (h & 1) || p.ref < 0 || p.ref >= nf || p.tile < 2) return false;
    for (const auto& f : frames)
        if (!f.data || f.stride < w) return false;
    NoiseModel nm = nm_in;
    const bool default_noise = !nm.valid();
    if (default_noise) {
        nm.shot_per_iso = 0;
        nm.read_per_iso2 = 0;
        nm.read_floor = 4;
    }
    auto shot = [&](int iso) { return default_noise ? 1.0 : nm.shot(iso); };
    auto read = [&](int iso) { return nm.read(iso); };

    const RawFrame& rf = frames[static_cast<size_t>(p.ref)];
    const double ref_e = rf.exposure_s * rf.iso;
    std::vector<double> gain(static_cast<size_t>(nf), 1.0);
    for (int i = 0; i < nf; ++i) {
        const double e = frames[static_cast<size_t>(i)].exposure_s * frames[static_cast<size_t>(i)].iso;
        if (ref_e > 0 && e > 0) gain[static_cast<size_t>(i)] = e / ref_e;
    }
    const int W0 = w / 2, H0 = h / 2;
    const int clip_at = white - 2;

    // 1. half-resolution grey and clipped flags
    std::vector<Img> G(static_cast<size_t>(nf));
    std::vector<std::vector<uint8_t>> C(static_cast<size_t>(nf));
    for (int i = 0; i < nf; ++i) {
        const RawFrame& f = frames[static_cast<size_t>(i)];
        Img& g = G[static_cast<size_t>(i)];
        g.w = W0;
        g.h = H0;
        g.v.resize(static_cast<size_t>(W0) * H0);
        C[static_cast<size_t>(i)].assign(static_cast<size_t>(W0) * H0, 0);
        const float inv = static_cast<float>(1.0 / gain[static_cast<size_t>(i)]);
        parallel_rows(H0, 16, p.threads, [&](int y0, int y1) {
            for (int y = y0; y < y1; ++y) {
                const uint16_t* r0 = f.data + static_cast<size_t>(2 * y) * f.stride;
                const uint16_t* r1 = r0 + f.stride;
                for (int x = 0; x < W0; ++x) {
                    const uint16_t a = r0[2 * x], b = r0[2 * x + 1], c = r1[2 * x], d = r1[2 * x + 1];
                    const float s = ((a - f.black[0]) + (b - f.black[1])) + ((c - f.black[2]) + (d - f.black[3]));
                    g.v[static_cast<size_t>(y) * W0 + x] = s * 0.25f * inv;
                    C[static_cast<size_t>(i)][static_cast<size_t>(y) * W0 + x] =
                        (a >= clip_at || b >= clip_at || c >= clip_at || d >= clip_at) ? 1 : 0;
                }
            }
        });
    }

    // 2. alignment
    const int tx_n = std::max(1, W0 / p.tile), ty_n = std::max(1, H0 / p.tile);
    std::vector<int> gdx(static_cast<size_t>(nf), 0), gdy(static_cast<size_t>(nf), 0);
    std::vector<int> tdx(static_cast<size_t>(nf) * tx_n * ty_n, 0), tdy(static_cast<size_t>(nf) * tx_n * ty_n, 0);
    if (p.align && nf > 1) {
        std::vector<Img> Rp{G[static_cast<size_t>(p.ref)]};
        for (int l = 0; l < p.coarse_levels && Rp.back().w >= 32 && Rp.back().h >= 32; ++l) Rp.push_back(down2(Rp.back()));
        const auto cand = candidates(p.search);
        const std::vector<uint8_t>& CRa = C[static_cast<size_t>(p.ref)];
        for (int i = 0; i < nf; ++i) {
            if (i == p.ref) continue;
            std::vector<Img> Fp{G[static_cast<size_t>(i)]};
            while (Fp.size() < Rp.size()) Fp.push_back(down2(Fp.back()));
            double Lm = 0;
            for (float v : Rp[0].v) Lm += v;
            Lm = std::max(0.0, Lm / static_cast<double>(Rp[0].v.size()));
            const double g_i = gain[static_cast<size_t>(i)], g_r = gain[static_cast<size_t>(p.ref)];
            const double s0 = std::sqrt((shot(rf.iso) * Lm * g_r + read(rf.iso)) / (4.0 * g_r * g_r) +
                                        (shot(frames[static_cast<size_t>(i)].iso) * Lm * g_i + read(frames[static_cast<size_t>(i)].iso)) / (4.0 * g_i * g_i));
            const auto go = global_offset(Rp, Fp, p.coarse_search, 6.0 * s0);
            gdx[static_cast<size_t>(i)] = go.first;
            gdy[static_cast<size_t>(i)] = go.second;
            const Img& R = Rp[0];
            const Img& F = Fp[0];
            const size_t base = static_cast<size_t>(i) * tx_n * ty_n;
            parallel_tasks(ty_n, p.threads, [&](int ty) {
                for (int tx = 0; tx < tx_n; ++tx) {
                    const int x0 = tx * p.tile, y0 = ty * p.tile;
                    const int t = std::min(p.tile, std::min(W0 - x0, H0 - y0));
                    // A reference clipped in the tile carries no position there: against a frame of another exposure
                    // its flat clipped area matches a wrong shift (a bracket's middle frame in glare picked the short
                    // frame's neighbouring samples). Such a tile keeps the global offset.
                    bool ref_clipped = false;
                    for (int y = y0; y < y0 + t && !ref_clipped; ++y)
                        for (int x = x0; x < x0 + t; ++x)
                            if (CRa[static_cast<size_t>(y) * W0 + x]) {
                                ref_clipped = true;
                                break;
                            }
                    if (ref_clipped) {
                        tdx[base + static_cast<size_t>(ty) * tx_n + tx] = go.first;
                        tdy[base + static_cast<size_t>(ty) * tx_n + tx] = go.second;
                        continue;
                    }
                    const double sg = tile_sad(R, F, x0, y0, t, go.first, go.second);
                    double best = std::numeric_limits<double>::infinity();
                    int bx = go.first, by = go.second;
                    for (const auto& c : cand) {
                        const double s = tile_sad_bounded(R, F, x0, y0, t, go.first + c.first, go.second + c.second, best);
                        if (s < best) {
                            best = s;
                            bx = go.first + c.first;
                            by = go.second + c.second;
                        }
                    }
                    // A tile leaves the global offset only for an improvement noise cannot explain: the SAD of a
                    // t x t tile of differences with per-pixel sigma s has sd sqrt(t^2 (1 - 2/pi)) s; the margin is
                    // 4 sqrt(2) of that (the best of ~80 noisy candidates stays within ~2.5 sd).
                    double L = 0;
                    for (int y = y0; y < y0 + t; ++y)
                        for (int x = x0; x < x0 + t; ++x) L += R.at(x, y);
                    L = std::max(0.0, L / (static_cast<double>(t) * t));
                    const double gi = gain[static_cast<size_t>(i)], gr = gain[static_cast<size_t>(p.ref)];
                    const int iso_i = frames[static_cast<size_t>(i)].iso, iso_r = rf.iso;
                    const double sig = std::sqrt((shot(iso_r) * L * gr + read(iso_r)) / (4.0 * gr * gr) +
                                                 (shot(iso_i) * L * gi + read(iso_i)) / (4.0 * gi * gi));
                    const double margin = 4.0 * std::sqrt(2.0) * std::sqrt(t * t * (1.0 - 2.0 / 3.14159265358979323846)) * sig;
                    // a tile the global offset pushes partly outside the frame keeps it: its inside samples are aligned
                    const bool own = !std::isinf(sg) && best < p.accept * sg && sg - best > margin;
                    tdx[base + static_cast<size_t>(ty) * tx_n + tx] = own ? bx : go.first;
                    tdy[base + static_cast<size_t>(ty) * tx_n + tx] = own ? by : go.second;
                }
            });
        }
    }
    auto offset = [&](int i, int qx, int qy, int& dx, int& dy) {
        const int tx = std::min(qx / p.tile, tx_n - 1), ty = std::min(qy / p.tile, ty_n - 1);
        const size_t k = static_cast<size_t>(i) * tx_n * ty_n + static_cast<size_t>(ty) * tx_n + tx;
        dx = tdx[k];
        dy = tdy[k];
    };

    // 3. robustness weights per frame and quad
    std::vector<std::vector<float>> Wq(static_cast<size_t>(nf));
    std::vector<double> wsum_rows(static_cast<size_t>(H0), 0.0);
    std::vector<int64_t> wn_rows(static_cast<size_t>(H0), 0), wzero_rows(static_cast<size_t>(H0), 0);
    const Img& GR = G[static_cast<size_t>(p.ref)];
    const std::vector<uint8_t>& CR = C[static_cast<size_t>(p.ref)];
    // per quad n of frame i, as the 3x3 sums below use it: its aligned difference, whether its sample exists and
    // whether either side clipped (computed once per quad instead of once per neighbour; the same values)
    std::vector<double> Dq(static_cast<size_t>(W0) * H0);
    std::vector<uint8_t> Vq(static_cast<size_t>(W0) * H0), Kq(static_cast<size_t>(W0) * H0);
    for (int i = 0; i < nf; ++i) {
        std::vector<float>& wq = Wq[static_cast<size_t>(i)];
        wq.assign(static_cast<size_t>(W0) * H0, 1.0f);
        if (i == p.ref) continue;
        const Img& GI = G[static_cast<size_t>(i)];
        const std::vector<uint8_t>& CI = C[static_cast<size_t>(i)];
        const double gi = gain[static_cast<size_t>(i)], gr = gain[static_cast<size_t>(p.ref)];
        const int iso_i = frames[static_cast<size_t>(i)].iso, iso_r = rf.iso;
        parallel_rows(H0, 16, p.threads, [&](int y0, int y1) {
            for (int ny = y0; ny < y1; ++ny) {
                for (int nx = 0; nx < W0; ++nx) {
                    const size_t k = static_cast<size_t>(ny) * W0 + nx;
                    int dx, dy;
                    offset(i, nx, ny, dx, dy);
                    const int sx = nx + dx, sy = ny + dy;
                    Vq[k] = !(sx < 0 || sy < 0 || sx >= W0 || sy >= H0);
                    if (!Vq[k]) continue;
                    Kq[k] = CR[k] || CI[static_cast<size_t>(sy) * W0 + sx];
                    Dq[k] = static_cast<double>(GI.at(sx, sy)) - static_cast<double>(GR.at(nx, ny));
                }
            }
        });
        parallel_rows(H0, 16, p.threads, [&](int y0, int y1) {
            for (int qy = y0; qy < y1; ++qy) {
                for (int qx = 0; qx < W0; ++qx) {
                    double s = 0;
                    int n = 0;
                    bool clipped = false;
                    for (int ny = std::max(0, qy - 1); ny <= std::min(H0 - 1, qy + 1); ++ny) {
                        for (int nx = std::max(0, qx - 1); nx <= std::min(W0 - 1, qx + 1); ++nx) {
                            const size_t k = static_cast<size_t>(ny) * W0 + nx;
                            if (!Vq[k]) continue;
                            if (Kq[k]) clipped = true;
                            s += Dq[k];
                            ++n;
                        }
                    }
                    float wgt = 1.0f;
                    if (n == 0) {
                        wgt = 0.0f;
                    } else if (!clipped) {
                        const double L = std::max(0.0, static_cast<double>(GR.at(qx, qy)));
                        const double vr = (shot(iso_r) * L * gr + read(iso_r)) / (4.0 * gr * gr);
                        const double vi = (shot(iso_i) * L * gi + read(iso_i)) / (4.0 * gi * gi);
                        const double D = s / n;
                        const double z = std::fabs(D) / std::sqrt((vr + vi) / n);
                        wgt = z <= p.z_full ? 1.0f
                              : z >= p.z_zero ? 0.0f
                                              : static_cast<float>((p.z_zero - z) / (p.z_zero - p.z_full));
                    }
                    wq[static_cast<size_t>(qy) * W0 + qx] = wgt;
                    wsum_rows[static_cast<size_t>(qy)] += wgt;
                    wn_rows[static_cast<size_t>(qy)] += 1;
                    if (wgt == 0.0f) wzero_rows[static_cast<size_t>(qy)] += 1;
                }
            }
        });
    }

    // 4. per-sample weighted merge
    out.assign(static_cast<size_t>(w) * h, 0.0f);
    if (clip_mask) clip_mask->assign(static_cast<size_t>(w) * h, 0);
    int shortest = 0;
    for (int i = 1; i < nf; ++i)
        if (gain[static_cast<size_t>(i)] < gain[static_cast<size_t>(shortest)]) shortest = i;
    std::vector<int64_t> clip_rows(static_cast<size_t>(h), 0);
    // per frame: shot and read terms, gain and its square; per quad column: its tile column (the same values the
    // per-sample expressions computed)
    std::vector<double> shot_i(static_cast<size_t>(nf)), read_i(static_cast<size_t>(nf)), g2(static_cast<size_t>(nf));
    for (int i = 0; i < nf; ++i) {
        shot_i[static_cast<size_t>(i)] = shot(frames[static_cast<size_t>(i)].iso);
        read_i[static_cast<size_t>(i)] = read(frames[static_cast<size_t>(i)].iso);
        g2[static_cast<size_t>(i)] = gain[static_cast<size_t>(i)] * gain[static_cast<size_t>(i)];
    }
    std::vector<int> tcol(static_cast<size_t>(W0));
    for (int qx = 0; qx < W0; ++qx) tcol[static_cast<size_t>(qx)] = std::min(qx / p.tile, tx_n - 1);
    const size_t per_frame = static_cast<size_t>(tx_n) * ty_n;
    parallel_rows(h, 16, p.threads, [&](int y0, int y1) {
        std::vector<double> yv(static_cast<size_t>(nf));
        std::vector<char> ok(static_cast<size_t>(nf));
        std::vector<float> wv(static_cast<size_t>(nf));
        for (int y = y0; y < y1; ++y) {
            const int qy = y / 2;
            const size_t trow = static_cast<size_t>(std::min(qy / p.tile, ty_n - 1)) * tx_n;
            for (int x = 0; x < w; ++x) {
                const int qx = x / 2, ph = phase(x, y);
                const size_t tk = trow + static_cast<size_t>(tcol[static_cast<size_t>(qx)]);
                int anchor = -1;
                for (int i = 0; i < nf; ++i) {
                    int dx = 0, dy = 0;
                    if (i != p.ref) {
                        dx = tdx[static_cast<size_t>(i) * per_frame + tk];
                        dy = tdy[static_cast<size_t>(i) * per_frame + tk];
                    }
                    const int sx = x + 2 * dx, sy = y + 2 * dy;
                    ok[static_cast<size_t>(i)] = 0;
                    if (sx < 0 || sy < 0 || sx >= w || sy >= h) continue;
                    const RawFrame& f = frames[static_cast<size_t>(i)];
                    const uint16_t r = f.data[static_cast<size_t>(sy) * f.stride + sx];
                    if (r >= clip_at) continue;
                    wv[static_cast<size_t>(i)] = Wq[static_cast<size_t>(i)][static_cast<size_t>(qy) * W0 + qx];
                    if (wv[static_cast<size_t>(i)] <= 0.0f) continue;
                    yv[static_cast<size_t>(i)] = (r - f.black[ph]) / gain[static_cast<size_t>(i)];
                    ok[static_cast<size_t>(i)] = 1;
                    if (anchor < 0 || gain[static_cast<size_t>(i)] > gain[static_cast<size_t>(anchor)]) anchor = i;
                }
                float& o = out[static_cast<size_t>(y) * w + x];
                if (anchor < 0) {
                    const RawFrame& f = frames[static_cast<size_t>(shortest)];
                    o = static_cast<float>((white - f.black[ph]) / gain[static_cast<size_t>(shortest)]);
                    if (clip_mask) (*clip_mask)[static_cast<size_t>(y) * w + x] = 1;
                    clip_rows[static_cast<size_t>(y)] += 1;
                    continue;
                }
                const double yh = std::max(0.0, yv[static_cast<size_t>(anchor)]);
                double sw = 0, sy = 0;
                for (int i = 0; i < nf; ++i) {
                    if (!ok[static_cast<size_t>(i)]) continue;
                    const double v = (shot_i[static_cast<size_t>(i)] * yh * gain[static_cast<size_t>(i)] +
                                      read_i[static_cast<size_t>(i)]) / g2[static_cast<size_t>(i)];
                    const double wt = wv[static_cast<size_t>(i)] / v;
                    sw += wt;
                    sy += wt * yv[static_cast<size_t>(i)];
                }
                o = static_cast<float>(sy / sw);
            }
        }
    });

    if (st) {
        st->frames = nf;
        st->tiles_x = tx_n;
        st->tiles_y = ty_n;
        st->global_dx = gdx;
        st->global_dy = gdy;
        st->tile_dx = tdx;
        st->tile_dy = tdy;
        double ws = 0;
        int64_t wn = 0, wz = 0, cl = 0;
        for (int y = 0; y < H0; ++y) {
            ws += wsum_rows[static_cast<size_t>(y)];
            wn += wn_rows[static_cast<size_t>(y)];
            wz += wzero_rows[static_cast<size_t>(y)];
        }
        for (int y = 0; y < h; ++y) cl += clip_rows[static_cast<size_t>(y)];
        st->mean_weight = wn ? ws / static_cast<double>(wn) : 1.0;
        st->rejected_fraction = wn ? static_cast<double>(wz) / static_cast<double>(wn) : 0.0;
        st->clipped_out = cl;
        st->default_noise = default_noise;
    }
    return true;
}

}  // namespace holoscope
