// SPDX-License-Identifier: Apache-2.0
#include "holoscope/topo_dff.hpp"

#include <algorithm>
#include <cmath>
#include <limits>

#include "holoscope/focus.hpp"
#include "holoscope/parallel.hpp"

namespace holoscope {

namespace {
constexpr float kNaN = std::numeric_limits<float>::quiet_NaN();
constexpr int kBand = 32;

// Bilinear resampling with 8-bit fractional weights and clamped borders: integer arithmetic after the coordinate, so
// the result does not depend on the thread count. Used for the luma (all-in-focus output) and for the focus measure,
// which is computed on the slice as captured and then resampled: resampling the image first would smooth its noise by
// an amount that depends on the slice's magnification, and bias the focus curve towards the unresampled slice.
template <typename T>
void warp_slice(const T* src, int w, int h, int stride, const DffSliceXform& xf, T* dst, int threads) {
    const bool identity = xf.scale == 1.0 && xf.tx == 0.0 && xf.ty == 0.0;
    const double cx = 0.5 * (w - 1), cy = 0.5 * (h - 1);
    parallel_rows(h, kBand, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            T* out = dst + static_cast<size_t>(y) * w;
            if (identity) {
                std::copy(src + static_cast<size_t>(y) * stride, src + static_cast<size_t>(y) * stride + w, out);
                continue;
            }
            const double ys = cy + xf.scale * (y - cy) + xf.ty;
            const double fy = std::floor(ys);
            int iy = static_cast<int>(fy);
            int ay = static_cast<int>(std::lround((ys - fy) * 256.0));
            if (ay == 256) {
                ++iy;
                ay = 0;
            }
            const int y0c = std::min(h - 1, std::max(0, iy)), y1c = std::min(h - 1, std::max(0, iy + 1));
            const T* r0 = src + static_cast<size_t>(y0c) * stride;
            const T* r1 = src + static_cast<size_t>(y1c) * stride;
            for (int x = 0; x < w; ++x) {
                const double xs = cx + xf.scale * (x - cx) + xf.tx;
                const double fx = std::floor(xs);
                int ix = static_cast<int>(fx);
                int ax = static_cast<int>(std::lround((xs - fx) * 256.0));
                if (ax == 256) {
                    ++ix;
                    ax = 0;
                }
                const int x0c = std::min(w - 1, std::max(0, ix)), x1c = std::min(w - 1, std::max(0, ix + 1));
                const int64_t top = static_cast<int64_t>(r0[x0c]) * (256 - ax) + static_cast<int64_t>(r0[x1c]) * ax;
                const int64_t bot = static_cast<int64_t>(r1[x0c]) * (256 - ax) + static_cast<int64_t>(r1[x1c]) * ax;
                out[x] = static_cast<T>((top * (256 - ay) + bot * ay + 32768) >> 16);
            }
        }
    });
}

// Clamped box sum of row[x0..x1] from its prefix sums P (P[0] = 0, P[k+1] = P[k] + row[k]).
inline int64_t clamped_sum(const int64_t* P, const int32_t* row, int w, int x0, int x1) {
    int64_t s = P[std::min(x1, w - 1) + 1] - P[std::max(x0, 0)];
    if (x0 < 0) s += static_cast<int64_t>(-x0) * row[0];
    if (x1 > w - 1) s += static_cast<int64_t>(x1 - (w - 1)) * row[w - 1];
    return s;
}

// Nearest-neighbour resampling of the luma for the all-in-focus output: pixels keep the values they were captured
// with (bilinear interpolation would smooth them, so a fused image could never be sharper than its sharpest slice).
void warp_nearest(const uint8_t* src, int w, int h, int stride, const DffSliceXform& xf, uint8_t* dst, int threads) {
    const double cx = 0.5 * (w - 1), cy = 0.5 * (h - 1);
    parallel_rows(h, kBand, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            const int iy = static_cast<int>(std::floor(cy + xf.scale * (y - cy) + xf.ty + 0.5));
            const uint8_t* row = src + static_cast<size_t>(std::min(h - 1, std::max(0, iy))) * stride;
            uint8_t* out = dst + static_cast<size_t>(y) * w;
            for (int x = 0; x < w; ++x) {
                const int ix = static_cast<int>(std::floor(cx + xf.scale * (x - cx) + xf.tx + 0.5));
                out[x] = row[std::min(w - 1, std::max(0, ix))];
            }
        }
    });
}
}  // namespace

bool dff_centroid(const double* x, const double* v, const double* s, int n, double thr, double* centre,
                  double* var) {
    double W = 0.0, S = 0.0;
    for (int i = 0; i < n; ++i) {
        const double wt = v[i] > thr ? v[i] - thr : 0.0;
        W += wt;
        S += wt * x[i];
    }
    if (!(W > 0.0)) return false;
    const double c = S / W;
    double var_c = 0.0;
    for (int i = 0; i < n; ++i)
        if (v[i] > thr) {
            const double g = (x[i] - c) / W;  // d centre / d v_i
            var_c += g * g * s[i] * s[i];
        }
    *centre = c;
    *var = var_c;
    return true;
}
DepthFromFocus::DepthFromFocus(int w, int h, const DffParams& p) : w_(w), h_(h), p_(p) {
    p_.stride = std::max(1, p_.stride);
    p_.window_r = std::min(kDffMaxRadius, std::max(0, p_.window_r));
    p_.aif_r = std::min(kDffMaxRadius, std::max(0, p_.aif_r));
    p_.fit_half = std::max(1, std::min(8, p_.fit_half));
    p_.threshold = std::min(0.9, std::max(0.0, p_.threshold));
    gw_ = w_ > 0 ? (w_ + p_.stride - 1) / p_.stride : 0;
    gh_ = h_ > 0 ? (h_ + p_.stride - 1) / p_.stride : 0;
    const size_t cells = static_cast<size_t>(gw_) * gh_, px = static_cast<size_t>(std::max(0, w_)) * std::max(0, h_);
    const int K = 2 * p_.fit_half + 1;
    best_i_.assign(cells, -1);
    win_.assign(cells * K, kNaN);
    ring_.assign(cells * p_.fit_half, kNaN);
    min_v_.assign(cells, std::numeric_limits<float>::infinity());
    aif_best_.assign(px, -1);
    aif_.assign(px, 0);
    aif_idx_.assign(px, 0);
    warped_.resize(px);
    ml_.resize(px);
    hs_.resize(px);
}

bool DepthFromFocus::add_slice(const uint8_t* luma, int stride, double focus_d, const DffSliceXform& xf,
                               int threads, const uint8_t* vu, int vu_stride) {
    if (!luma || w_ <= 0 || h_ <= 0 || stride < w_ || !std::isfinite(focus_d) || !std::isfinite(xf.scale) ||
        xf.scale <= 0.0 || xf.scale > 16.0 || !std::isfinite(xf.tx) || !std::isfinite(xf.ty) ||
        std::fabs(xf.tx) > 1e6 || std::fabs(xf.ty) > 1e6 || focus_d_.size() >= 255)
        return false;
    const int cw = (w_ + 1) / 2, ch = (h_ + 1) / 2;
    if (vu && vu_stride < 2 * cw) return false;
    if (!focus_d_.empty() && (vu != nullptr) != has_vu_) return false;  // chroma on every slice or on none
    if (focus_d_.size() >= 2) {  // monotonic focus order
        const double d0 = focus_d_[focus_d_.size() - 1] - focus_d_[focus_d_.size() - 2];
        const double d1 = focus_d - focus_d_.back();
        if (d0 * d1 <= 0.0) return false;
    } else if (focus_d_.size() == 1 && focus_d == focus_d_.back()) {
        return false;
    }
    const int slice = static_cast<int>(focus_d_.size());
    focus_d_.push_back(focus_d);
    if (slice == 0 && vu) {
        has_vu_ = true;
        aif_vu_.assign(static_cast<size_t>(cw) * ch * 2, 128);
    }

    warp_nearest(luma, w_, h_, stride, xf, warped_.data(), threads);
    modified_laplacian(luma, w_, h_, stride, hs_.data(), threads);  // focus measure of the slice as captured
    warp_slice(hs_.data(), w_, h_, w_, xf, ml_.data(), threads);    // then onto the reference grid

    // All-in-focus: horizontal box sums, then vertical sums per pixel; keep the slice with the strictly highest sum.
    // The vertical sums are 64-bit (CO-4): a (2r+1)^2 box of modified-Laplacian values (up to 1020 each) passes 2^31
    // for r > ~700, so the 32-bit sums used to wrap and pick the wrong slice. (One horizontal row sum is at most
    // (2r+1) * 1020 and still fits 32 bits at the capped radius.)
    const int ra = p_.aif_r;
    parallel_rows(h_, kBand, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            const int32_t* row = ml_.data() + static_cast<size_t>(y) * w_;
            int32_t* out = hs_.data() + static_cast<size_t>(y) * w_;
            for (int x = 0; x < w_; ++x) {
                int32_t s = 0;
                for (int k = -ra; k <= ra; ++k) s += row[std::min(w_ - 1, std::max(0, x + k))];
                out[x] = s;
            }
        }
    });
    parallel_rows(h_, kBand, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y)
            for (int x = 0; x < w_; ++x) {
                int64_t s = 0;
                for (int k = -ra; k <= ra; ++k)
                    s += hs_[static_cast<size_t>(std::min(h_ - 1, std::max(0, y + k))) * w_ + x];
                const size_t i = static_cast<size_t>(y) * w_ + x;
                if (s > aif_best_[i]) {
                    aif_best_[i] = s;
                    aif_[i] = warped_[i];
                    aif_idx_[i] = static_cast<uint8_t>(slice);
                }
            }
    });
    if (vu) {
        // Chroma of the blocks whose top-left pixel took this slice (an index equal to this slice was set just now:
        // indices only grow), from that pixel's nearest-neighbour position, as warp_nearest computes it.
        const double cxc = 0.5 * (w_ - 1), cyc = 0.5 * (h_ - 1);
        parallel_rows(ch, kBand, threads, [&](int y0, int y1) {
            for (int by = y0; by < y1; ++by) {
                const int y = 2 * by;
                const int iy = std::min(h_ - 1, std::max(0, static_cast<int>(std::floor(
                                                              cyc + xf.scale * (y - cyc) + xf.ty + 0.5))));
                const uint8_t* src = vu + static_cast<size_t>(iy / 2) * vu_stride;
                uint8_t* dst = aif_vu_.data() + static_cast<size_t>(by) * cw * 2;
                for (int bx = 0; bx < cw; ++bx) {
                    const int x = 2 * bx;
                    if (aif_idx_[static_cast<size_t>(y) * w_ + x] != slice) continue;
                    const int ix = std::min(w_ - 1, std::max(0, static_cast<int>(std::floor(
                                                                  cxc + xf.scale * (x - cxc) + xf.tx + 0.5))));
                    dst[2 * bx] = src[(ix / 2) * 2];
                    dst[2 * bx + 1] = src[(ix / 2) * 2 + 1];
                }
            }
        });
    }

    // Depth cells: clamped (2R+1)^2 box sums at the cell centres from per-row prefix sums.
    const int R = p_.window_r, H = p_.fit_half, K = 2 * H + 1;
    parallel_rows(gh_, 4, threads, [&](int g0, int g1) {
        std::vector<int64_t> P(static_cast<size_t>(w_) + 1);
        std::vector<int64_t> acc(static_cast<size_t>(gw_));
        for (int gy = g0; gy < g1; ++gy) {
            std::fill(acc.begin(), acc.end(), 0);
            const int cy = cell_centre(gy, p_.stride, h_);
            for (int dy = -R; dy <= R; ++dy) {
                const int yy = std::min(h_ - 1, std::max(0, cy + dy));
                const int32_t* row = ml_.data() + static_cast<size_t>(yy) * w_;
                P[0] = 0;
                for (int x = 0; x < w_; ++x) P[x + 1] = P[x] + row[x];
                for (int gx = 0; gx < gw_; ++gx) {
                    const int cx = cell_centre(gx, p_.stride, w_);
                    acc[gx] += clamped_sum(P.data(), row, w_, cx - R, cx + R);
                }
            }
            for (int gx = 0; gx < gw_; ++gx) {
                const size_t c = static_cast<size_t>(gy) * gw_ + gx;
                const float v = static_cast<float>(acc[gx]);
                float* win = win_.data() + c * K;
                float* ring = ring_.data() + c * H;
                if (best_i_[c] < 0 || v > win[H]) {
                    best_i_[c] = slice;
                    for (int j = 0; j < H; ++j) win[j] = ring[j];
                    win[H] = v;
                    for (int j = H + 1; j < K; ++j) win[j] = kNaN;
                } else if (slice - best_i_[c] <= H) {
                    win[H + slice - best_i_[c]] = v;
                }
                for (int j = 0; j + 1 < H; ++j) ring[j] = ring[j + 1];
                ring[H - 1] = v;
                min_v_[c] = std::min(min_v_[c], v);
            }
        }
    });
    return true;
}

DffResult DepthFromFocus::finish(int threads) {
    DffResult r;
    r.grid_w = gw_;
    r.grid_h = gh_;
    r.stride = p_.stride;
    const size_t cells = static_cast<size_t>(gw_) * gh_;
    r.depth_d.assign(cells, kNaN);
    r.sigma_d.assign(cells, kNaN);
    r.peak.assign(cells, kNaN);
    r.flags.assign(cells, 0);
    r.aif = aif_;
    r.aif_vu = aif_vu_;
    r.index = aif_idx_;
    const int n = static_cast<int>(focus_d_.size());
    if (cells == 0 || n < 3) return r;

    // Noise floor: the 5th percentile of the cells' lowest focus value, over the effective number of independent
    // samples along one side of the window. nth_element on a copy is deterministic.
    std::vector<float> mins(min_v_);
    const size_t k = cells / 20;
    std::nth_element(mins.begin(), mins.begin() + static_cast<std::ptrdiff_t>(k), mins.end());
    r.noise_floor = std::max(1.0, static_cast<double>(mins[k])) / (2.0 * p_.window_r + 1.0);

    const int H = p_.fit_half, K = 2 * H + 1;
    const double rel = p_.rel_noise, floor = r.noise_floor;
    parallel_rows(gh_, 8, threads, [&](int g0, int g1) {
        for (int gy = g0; gy < g1; ++gy)
            for (int gx = 0; gx < gw_; ++gx) {
                const size_t c = static_cast<size_t>(gy) * gw_ + gx;
                const int b = best_i_[c];
                const float* win = win_.data() + c * K;
                r.peak[c] = win[H];
                uint8_t f = 0;
                if (b <= 0 || b >= n - 1) f |= kDffEdgePeak;
                {
                    const double lo = std::max(1.0, static_cast<double>(min_v_[c]));
                    const double hi = std::max(1.0, static_cast<double>(win[H]));
                    const double s_lo = std::sqrt(rel * rel + (floor / lo) * (floor / lo));
                    if (hi < p_.min_ratio * lo || std::log(hi / lo) < p_.min_z * s_lo) f |= kDffLowContrast;
                }
                if (f) {
                    r.flags[c] = f;
                    continue;
                }
                // Window around the best slice, clipped to the stack. The curve must fall below the threshold
                // inside the window on both sides.
                const double lo = std::max(1.0, static_cast<double>(min_v_[c]));
                const double thr = lo + p_.threshold * (std::max(1.0, static_cast<double>(win[H])) - lo);
                double x[17], v[17], s[17];
                int m = 0, first = -1, last = -1;
                for (int j = 0; j < K; ++j) {
                    const int i = b - H + j;
                    if (i < 0 || i >= n || std::isnan(win[j])) continue;
                    if (first < 0) first = i;
                    last = i;
                    x[m] = focus_d_[i] - focus_d_[b];
                    v[m] = static_cast<double>(win[j]);
                    s[m] = std::sqrt(rel * rel * v[m] * v[m] + floor * floor);
                    ++m;
                }
                if (m < 3) {
                    r.flags[c] = kDffBadFit;
                    continue;
                }
                if (v[0] > thr || v[m - 1] > thr) {
                    const bool at_end = (v[0] > thr && first == 0) || (v[m - 1] > thr && last == n - 1);
                    r.flags[c] = at_end ? kDffEdgePeak : kDffBadFit;
                    continue;
                }
                double vx = 0.0, var = 0.0;
                if (!dff_centroid(x, v, s, m, thr, &vx, &var)) {
                    r.flags[c] = kDffBadFit;
                    continue;
                }
                r.flags[c] = kDffValid;
                r.depth_d[c] = static_cast<float>(focus_d_[b] + vx);
                r.sigma_d[c] = static_cast<float>(std::sqrt(var));
            }
    });
    return r;
}

}  // namespace holoscope
