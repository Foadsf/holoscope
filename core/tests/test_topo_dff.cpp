// Depth from focus on a synthetic stack: a textured tilted plane with a raised block and a blank patch, defocused by a
// Gaussian whose width grows linearly with |D_true - D_focus| (diopters), slices slightly magnified (focus breathing).
// Checks: the thresholded centroid and its variance on hand values; depth within tolerance where the texture is; the blank
// patch flagged low-contrast; the all-in-focus image sharper than every slice; bit-identical results for 1, 2, 3, 4
// and 8 threads (G-DET-1). --swap reverses the focus distances given to the estimator: the depth check must then fail.
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <vector>

#include "check.hpp"
#include "holoscope/focus.hpp"
#include "holoscope/topo_dff.hpp"

using namespace holoscope;

namespace {
constexpr int W = 192, H = 144;

std::vector<float> texture(unsigned seed) {
    std::vector<float> v(static_cast<size_t>(W) * H);
    unsigned s = seed;
    for (auto& p : v) {
        s = s * 1664525u + 1013904223u;
        p = static_cast<float>(s >> 24);
    }
    return v;
}

std::vector<float> gauss(const std::vector<float>& in, double sigma) {
    if (sigma < 0.05) return in;
    const int r = static_cast<int>(std::ceil(3 * sigma));
    std::vector<double> k(2 * r + 1);
    double sum = 0;
    for (int i = -r; i <= r; ++i) sum += (k[i + r] = std::exp(-0.5 * i * i / (sigma * sigma)));
    for (auto& v : k) v /= sum;
    std::vector<float> t(in.size()), out(in.size());
    for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) {
            double s = 0;
            for (int i = -r; i <= r; ++i) s += k[i + r] * in[y * W + std::min(W - 1, std::max(0, x + i))];
            t[y * W + x] = static_cast<float>(s);
        }
    for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) {
            double s = 0;
            for (int i = -r; i <= r; ++i) s += k[i + r] * t[std::min(H - 1, std::max(0, y + i)) * W + x];
            out[y * W + x] = static_cast<float>(s);
        }
    return out;
}

double true_d(int x, int y) {
    double d = 9.40 + 0.0030 * x;                          // tilted plane, 9.40 .. 9.97 D
    if (x >= 110 && x < 170 && y >= 30 && y < 100) d += 0.25;  // raised block
    return d;
}
bool blank(int x, int y) { return x >= 20 && x < 70 && y >= 90 && y < 135; }

struct Stack {
    std::vector<std::vector<uint8_t>> slices;
    std::vector<double> focus;
    std::vector<double> scale;
};

Stack make_stack() {
    Stack st;
    const auto tex = texture(11);
    std::vector<float> base(tex.size());
    for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) base[y * W + x] = blank(x, y) ? 128.0f : 40.0f + 0.7f * tex[y * W + x];
    const double k = 5.0;  // blur sigma in px per diopter of defocus
    std::vector<std::vector<float>> levels;
    for (int i = 0; i <= 40; ++i) levels.push_back(gauss(base, 0.6 + 0.1 * i));
    for (int s = 0; s < 20; ++s) {
        const double fd = 9.20 + 0.06 * s;
        const double mag = 1.0 + 0.004 * (s - 10);  // breathing: the slice image is magnified by mag
        std::vector<uint8_t> img(static_cast<size_t>(W) * H);
        unsigned seed = 1234u + s;
        for (int y = 0; y < H; ++y)
            for (int x = 0; x < W; ++x) {
                // Slice pixel (x, y) sees reference point ((x - cx) / mag + cx, ...).
                const double rx = (x - 0.5 * (W - 1)) / mag + 0.5 * (W - 1);
                const double ry = (y - 0.5 * (H - 1)) / mag + 0.5 * (H - 1);
                const int ix = std::min(W - 1, std::max(0, static_cast<int>(std::lround(rx))));
                const int iy = std::min(H - 1, std::max(0, static_cast<int>(std::lround(ry))));
                const double sig = k * std::fabs(true_d(ix, iy) - fd);
                const int li = std::min(40, static_cast<int>(std::lround(sig / 0.1)));
                seed = seed * 1664525u + 1013904223u;
                const double noise = ((seed >> 8) & 0xFFFF) / 65536.0 - 0.5;  // +-0.5 DN
                img[y * W + x] = static_cast<uint8_t>(
                    std::min(255.0, std::max(0.0, std::lround(levels[li][iy * W + ix] + 2.0 * noise) * 1.0)));
            }
        st.slices.push_back(img);
        st.focus.push_back(fd);
        st.scale.push_back(mag);
    }
    return st;
}

// Chroma of slice s (NV21 VU, ceil(W/2) x ceil(H/2)): V codes the slice, U the chroma column, so the fused chroma
// shows both which slice a block came from and where in it.
std::vector<uint8_t> slice_vu(int s) {
    const int cw = (W + 1) / 2, ch = (H + 1) / 2;
    std::vector<uint8_t> vu(static_cast<size_t>(cw) * ch * 2);
    for (int by = 0; by < ch; ++by)
        for (int bx = 0; bx < cw; ++bx) {
            vu[(static_cast<size_t>(by) * cw + bx) * 2] = static_cast<uint8_t>(10 * s + 3);
            vu[(static_cast<size_t>(by) * cw + bx) * 2 + 1] = static_cast<uint8_t>(bx);
        }
    return vu;
}

DffResult run(const Stack& st, int threads, bool swap, bool chroma = false) {
    DffParams p;
    p.stride = 4;
    p.window_r = 5;
    DepthFromFocus dff(W, H, p);
    const int n = static_cast<int>(st.slices.size());
    for (int i = 0; i < n; ++i) {
        DffSliceXform xf;
        xf.scale = st.scale[i];  // reference -> slice coordinates
        const double fd = swap ? st.focus[n - 1 - i] : st.focus[i];
        const std::vector<uint8_t> vu = chroma ? slice_vu(i) : std::vector<uint8_t>();
        CHECK(dff.add_slice(st.slices[i].data(), W, fd, xf, threads, chroma ? vu.data() : nullptr,
                            chroma ? 2 * ((W + 1) / 2) : 0));
    }
    return dff.finish(threads);
}
}  // namespace

int main(int argc, char** argv) {
    const bool swap = check::has_flag(argc, argv, "--swap");

    // Thresholded centroid: a symmetric curve sampled symmetrically about 0.3 has its centre at 0.3; samples at or
    // below the threshold get no weight; halving the noise halves the standard deviation.
    {
        const double xs[7] = {0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6};
        const double vs[7] = {10, 12, 30, 50, 30, 12, 10};
        double ss[7], ss2[7];
        for (int i = 0; i < 7; ++i) {
            ss[i] = 1.0;
            ss2[i] = 0.5;
        }
        double c, var, c2, var2;
        CHECK(dff_centroid(xs, vs, ss, 7, 12.0, &c, &var));
        CHECK(std::fabs(c - 0.3) < 1e-12);
        // Hand value: weights 18, 38, 18 at 0.2, 0.3, 0.4; var = (0.1/74)^2 * 2 (unit noise on the outer two).
        CHECK(std::fabs(var - 2.0 * (0.1 / 74.0) * (0.1 / 74.0)) < 1e-15);
        CHECK(dff_centroid(xs, vs, ss2, 7, 12.0, &c2, &var2));
        CHECK(std::fabs(std::sqrt(var2) / std::sqrt(var) - 0.5) < 1e-9);
        // Asymmetric weights pull the centre toward the heavier side.
        const double va[7] = {10, 12, 40, 50, 30, 12, 10};
        CHECK(dff_centroid(xs, va, ss, 7, 12.0, &c, &var));
        CHECK(c < 0.3);
        // Nothing above the threshold.
        CHECK(!dff_centroid(xs, vs, ss, 7, 60.0, &c, &var));
    }
    // Argument checks: non-monotonic focus order is refused.
    {
        DepthFromFocus d(8, 8);
        std::vector<uint8_t> img(64, 100);
        DffSliceXform xf;
        CHECK(d.add_slice(img.data(), 8, 9.0, xf));
        CHECK(d.add_slice(img.data(), 8, 9.1, xf));
        CHECK(!d.add_slice(img.data(), 8, 9.05, xf));
        CHECK(!d.add_slice(nullptr, 8, 9.2, xf));
        CHECK(!d.add_slice(img.data(), 4, 9.2, xf));
    }
    // Warp parameters are validated (CO-1): non-finite or unbounded tx/ty/scale are refused — the warp's
    // float-to-int casts are UB for them, and a NaN tx used to be silently accepted. Each attempt uses a fresh
    // focus distance so a refused slice does not disturb the next attempt's monotonic-order check.
    {
        DepthFromFocus d(8, 8);
        std::vector<uint8_t> img(64, 100);
        DffSliceXform xf;
        const double nan = std::numeric_limits<double>::quiet_NaN();
        const double inf = std::numeric_limits<double>::infinity();
        double fd = 9.0;
        xf.tx = nan;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.tx = 0.0;
        xf.ty = inf;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.ty = 0.0;
        xf.scale = nan;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.scale = inf;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.scale = 1e308;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.scale = -1.0;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.scale = 0.0;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.scale = 1.0;
        xf.tx = 2e6;
        CHECK(!d.add_slice(img.data(), 8, fd += 0.1, xf));
        xf.tx = 0.0;
        CHECK(d.add_slice(img.data(), 8, fd += 0.1, xf));  // valid parameters are still accepted
        CHECK(d.slices() == 1);                            // every bad slice was refused
    }
    // Large radii do not overflow the all-in-focus sums (CO-4): radius 2000 on textured 16x16 slices, checked
    // against the same box sums computed in 64 bits (row prefix sums, clamped edges). The 32-bit sums used to
    // wrap and pick the wrong slice. An absurd radius is clamped to kDffMaxRadius and still finishes.
    {
        const int w = 16, h = 16, R = 2000;
        std::vector<uint8_t> s0(static_cast<size_t>(w) * h), s1(static_cast<size_t>(w) * h);
        unsigned seed = 42;
        for (auto& v : s0) {
            seed = seed * 1664525u + 1013904223u;
            v = static_cast<uint8_t>(seed >> 24);
        }
        seed = 99;
        for (auto& v : s1) {
            seed = seed * 1664525u + 1013904223u;
            v = static_cast<uint8_t>(seed >> 24);
        }
        DffParams p;
        p.window_r = R;
        p.aif_r = R;
        DepthFromFocus d(w, h, p);
        DffSliceXform xf;
        CHECK(d.add_slice(s0.data(), w, 9.0, xf));
        CHECK(d.add_slice(s1.data(), w, 9.1, xf));
        CHECK(d.add_slice(s0.data(), w, 9.2, xf));
        const DffResult r = d.finish();
        auto box64 = [&](const std::vector<uint8_t>& im) {
            std::vector<int32_t> ml(static_cast<size_t>(w) * h);
            modified_laplacian(im.data(), w, h, w, ml.data(), 1);
            std::vector<int64_t> P(static_cast<size_t>(h) * (w + 1), 0);
            for (int y = 0; y < h; ++y)
                for (int x = 0; x < w; ++x)
                    P[static_cast<size_t>(y) * (w + 1) + x + 1] =
                        P[static_cast<size_t>(y) * (w + 1) + x] + ml[static_cast<size_t>(y) * w + x];
            std::vector<int64_t> rowsum(static_cast<size_t>(w) * h, 0);
            for (int y = 0; y < h; ++y)
                for (int x = 0; x < w; ++x) {
                    const int x0 = std::max(0, x - R), x1 = std::min(w - 1, x + R);
                    int64_t s = P[static_cast<size_t>(y) * (w + 1) + x1 + 1] - P[static_cast<size_t>(y) * (w + 1) + x0];
                    if (x - R < 0) s += static_cast<int64_t>(-(x - R)) * ml[static_cast<size_t>(y) * w + 0];
                    if (x + R > w - 1)
                        s += static_cast<int64_t>(x + R - (w - 1)) * ml[static_cast<size_t>(y) * w + w - 1];
                    rowsum[static_cast<size_t>(y) * w + x] = s;
                }
            std::vector<int64_t> out(static_cast<size_t>(w) * h, 0);
            for (int y = 0; y < h; ++y)
                for (int x = 0; x < w; ++x) {
                    int64_t s = 0;
                    for (int dy = -R; dy <= R; ++dy) s += rowsum[static_cast<size_t>(std::min(h - 1, std::max(0, y + dy))) * w + x];
                    out[static_cast<size_t>(y) * w + x] = s;
                }
            return out;
        };
        const std::vector<int64_t> b0 = box64(s0), b1 = box64(s1);
        int wrong = 0;
        for (int i = 0; i < w * h; ++i)
            if (r.index[i] != (b1[i] > b0[i] ? 1 : 0)) ++wrong;
        std::printf("  large radius: %d of %d AIF indices disagree with the 64-bit reference\n", wrong, w * h);
        CHECK(wrong == 0);
        DffParams huge;
        huge.window_r = 100000;
        huge.aif_r = 100000;
        DepthFromFocus dh(w, h, huge);
        CHECK(dh.add_slice(s0.data(), w, 9.0, xf));
        CHECK(dh.add_slice(s1.data(), w, 9.1, xf));
        CHECK(dh.add_slice(s0.data(), w, 9.2, xf));
        const DffResult rh = dh.finish();
        CHECK(rh.aif.size() == static_cast<size_t>(w) * h);
    }

    const Stack st = make_stack();
    const DffResult r1 = run(st, 1, swap);

    // Depth accuracy on textured cells away from the block's edges and the image border.
    int textured = 0, reported = 0, good = 0, blank_cells = 0, blank_flagged = 0;
    std::vector<double> err;
    for (int gy = 0; gy < r1.grid_h; ++gy)
        for (int gx = 0; gx < r1.grid_w; ++gx) {
            const int x = DepthFromFocus::cell_centre(gx, 4, W), y = DepthFromFocus::cell_centre(gy, 4, H);
            const size_t c = static_cast<size_t>(gy) * r1.grid_w + gx;
            if (blank(x, y) && x > 26 && x < 64 && y > 96 && y < 129) {
                ++blank_cells;
                if (!(r1.flags[c] & kDffValid)) ++blank_flagged;
                continue;
            }
            if (x < 12 || y < 12 || x >= W - 12 || y >= H - 12 || blank(x, y)) continue;
            if (std::abs(x - 110) < 9 || std::abs(x - 170) < 9 || std::abs(y - 30) < 9 || std::abs(y - 100) < 9)
                continue;
            ++textured;
            if (!(r1.flags[c] & kDffValid)) continue;
            ++reported;
            const double e = r1.depth_d[c] - true_d(x, y);
            err.push_back(std::fabs(e));
            if (std::fabs(e) < 0.05) ++good;  // 0.05 D: under a sixth of the 0.3 D depth of field of this blur
        }
    std::sort(err.begin(), err.end());
    const double med = err.empty() ? 1e9 : err[err.size() / 2];
    std::printf("  textured %d reported %d within 0.05 D %d median |err| %.4f D; blank %d flagged %d\n", textured,
                reported, good, med, blank_cells, blank_flagged);
    CHECK(reported >= 0.9 * textured);
    CHECK(good >= 0.9 * reported);
    CHECK(med < 0.02);
    CHECK(blank_cells > 0 && blank_flagged == blank_cells);

    // The raised block is 0.25 D above the plane at the same x.
    {
        std::vector<double> diff;
        for (int gy = 0; gy < r1.grid_h; ++gy)
            for (int gx = 0; gx < r1.grid_w; ++gx) {
                const int x = DepthFromFocus::cell_centre(gx, 4, W), y = DepthFromFocus::cell_centre(gy, 4, H);
                if (x < 120 || x >= 160 || y < 40 || y >= 90) continue;
                const size_t c = static_cast<size_t>(gy) * r1.grid_w + gx;
                if (r1.flags[c] & kDffValid) diff.push_back(r1.depth_d[c] - (9.40 + 0.0030 * x));
            }
        std::sort(diff.begin(), diff.end());
        CHECK(!diff.empty() && std::fabs(diff[diff.size() / 2] - 0.25) < 0.03);
    }

    // All-in-focus: mean modified Laplacian over the textured area beats every slice (after the same resampling).
    {
        auto mean_ml = [](const uint8_t* img) {
            std::vector<int32_t> ml(static_cast<size_t>(W) * H);
            modified_laplacian(img, W, H, W, ml.data(), 1);
            double s = 0;
            int n = 0;
            for (int y = 12; y < H - 12; ++y)
                for (int x = 12; x < W - 12; ++x)
                    if (!blank(x, y)) {
                        s += ml[y * W + x];
                        ++n;
                    }
            return s / n;
        };
        const double fused = mean_ml(r1.aif.data());
        double best = 0;
        for (const auto& sl : st.slices) best = std::max(best, mean_ml(sl.data()));
        std::printf("  all-in-focus mean ML %.1f, best slice %.1f\n", fused, best);
        CHECK(fused > best);
    }

    // G-DET-1: bit-identical for every thread count.
    for (int t : {2, 3, 4, 8}) {
        const DffResult rt = run(st, t, swap);
        CHECK(std::memcmp(rt.depth_d.data(), r1.depth_d.data(), r1.depth_d.size() * sizeof(float)) == 0);
        CHECK(std::memcmp(rt.sigma_d.data(), r1.sigma_d.data(), r1.sigma_d.size() * sizeof(float)) == 0);
        CHECK(rt.flags == r1.flags);
        CHECK(rt.aif == r1.aif);
        CHECK(rt.index == r1.index);
    }

    // Colour: chroma changes no other output, and each 2x2 block carries the chroma of the slice chosen for its
    // top-left pixel at that pixel's nearest-neighbour position; bit-identical for any thread count.
    {
        CHECK(r1.aif_vu.empty());
        const DffResult rc = run(st, 1, swap, true);
        CHECK(std::memcmp(rc.depth_d.data(), r1.depth_d.data(), r1.depth_d.size() * sizeof(float)) == 0);
        CHECK(std::memcmp(rc.sigma_d.data(), r1.sigma_d.data(), r1.sigma_d.size() * sizeof(float)) == 0);
        CHECK(rc.flags == r1.flags);
        CHECK(rc.aif == r1.aif);
        CHECK(rc.index == r1.index);
        const int cw = (W + 1) / 2, ch = (H + 1) / 2;
        CHECK(rc.aif_vu.size() == static_cast<size_t>(cw) * ch * 2);
        int wrong = 0, slices_seen = 0;
        std::vector<int> seen(st.slices.size(), 0);
        const double cx = 0.5 * (W - 1);
        for (int by = 0; by < ch; ++by)
            for (int bx = 0; bx < cw; ++bx) {
                const int s = r1.index[static_cast<size_t>(2 * by) * W + 2 * bx];
                const int ix = std::min(W - 1, std::max(0, static_cast<int>(std::floor(
                                                             cx + st.scale[s] * (2 * bx - cx) + 0.5))));
                const uint8_t* got = &rc.aif_vu[(static_cast<size_t>(by) * cw + bx) * 2];
                if (got[0] != 10 * s + 3 || got[1] != ix / 2) ++wrong;
                seen[s] = 1;
            }
        for (int v : seen) slices_seen += v;
        std::printf("  colour: %d of %d blocks wrong, %d slices contribute\n", wrong, cw * ch, slices_seen);
        CHECK(wrong == 0);
        CHECK(slices_seen >= 3);  // the selection really varies, or the check above proves little
        const DffResult rc4 = run(st, 4, swap, true);
        CHECK(rc4.aif_vu == rc.aif_vu);
        // Chroma on every slice or on none.
        DepthFromFocus d(8, 8);
        std::vector<uint8_t> img(64, 100), vu(32, 128);
        DffSliceXform xf;
        CHECK(d.add_slice(img.data(), 8, 9.0, xf, 1, vu.data(), 8));
        CHECK(!d.add_slice(img.data(), 8, 9.1, xf, 1));
        CHECK(!d.add_slice(img.data(), 8, 9.1, xf, 1, vu.data(), 6));  // stride below 2*ceil(w/2)
        CHECK(d.add_slice(img.data(), 8, 9.1, xf, 1, vu.data(), 8));
    }
    return check::finish("test_topo_dff");
}
