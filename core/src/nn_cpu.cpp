// holoscope: CPU backend of the deterministic NN engine. Fixed tiles (make_tiles) in parallel; each tile computes
// every layer on its halo-extended region in zero-bordered int16 planes and writes only its own output pixels.
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstring>
#include <new>
#include <string>
#include <vector>

#include "holoscope/nn.hpp"
#include "holoscope/parallel.hpp"

#if defined(__ARM_NEON) && defined(__aarch64__)
#include <arm_neon.h>
#endif

namespace holoscope {
namespace nn {

namespace {

// One tensor of a tile: c planes of (he + 2) x (we + 2) int16 with a one-pixel zero border.
struct Plane {
    int c = 0, pw = 0, ph = 0;
    std::vector<int16_t> v;
    void init(int channels, int we, int he) {
        c = channels;
        pw = we + 2;
        ph = he + 2;
        v.assign(static_cast<size_t>(c) * pw * ph, 0);
    }
    int16_t* ch(int i) { return v.data() + static_cast<size_t>(i) * pw * ph; }
    const int16_t* ch(int i) const { return v.data() + static_cast<size_t>(i) * pw * ph; }
};

// Output channels are computed in blocks of kOB, pixels in runs of kPX, with the kOB x kPX accumulators in
// registers across all taps. Weights are repacked per layer as int16 [block][tap][kOB] (zero for missing channels).
constexpr int kOB = 8, kPX = 8;

struct PackedConv {
    int blocks = 0, taps = 0;
    std::vector<int16_t> w;
};

PackedConv pack_conv(const Layer& l) {
    PackedConv p;
    p.taps = l.cin * l.k * l.k;
    p.blocks = (l.cout + kOB - 1) / kOB;
    p.w.assign(static_cast<size_t>(p.blocks) * p.taps * kOB, 0);
    for (int co = 0; co < l.cout; ++co)
        for (int t = 0; t < p.taps; ++t)
            p.w[(static_cast<size_t>(co / kOB) * p.taps + t) * kOB + co % kOB] = l.w[static_cast<size_t>(co) * p.taps + t];
    return p;
}

void conv_tile(const Layer& l, const PackedConv& pk, const Plane& src, Plane& dst, int we, int he,
               std::vector<ptrdiff_t>& off) {
    const int r = (l.k - 1) / 2;
    // Offset of every tap relative to the centre pixel in the zero-bordered source.
    off.clear();
    const ptrdiff_t cplane = static_cast<ptrdiff_t>(src.pw) * src.ph;
    for (int ci = 0; ci < l.cin; ++ci)
        for (int ky = 0; ky < l.k; ++ky)
            for (int kx = 0; kx < l.k; ++kx) off.push_back(ci * cplane + (ky - r) * src.pw + (kx - r));
    const int taps = pk.taps;
    for (int b = 0; b < pk.blocks; ++b) {
        const int16_t* wb = pk.w.data() + static_cast<size_t>(b) * taps * kOB;
        const int nco = std::min(kOB, l.cout - b * kOB);
        int32_t bias[kOB] = {0}, mu[kOB] = {0};
        int sh[kOB] = {0};
        for (int j = 0; j < nco; ++j) {
            const size_t co = static_cast<size_t>(b * kOB + j);
            bias[j] = l.bias[co];
            mu[j] = l.mult[co];
            sh[j] = l.shift[co];
        }
        for (int y = 0; y < he; ++y) {
            const int16_t* centre = src.v.data() + static_cast<size_t>(y + 1) * src.pw + 1;
            int x = 0;
#if defined(__ARM_NEON) && defined(__aarch64__)
            for (; x + kPX <= we; x += kPX) {
                int32x4_t lo[kOB], hi[kOB];
                for (int j = 0; j < kOB; ++j) lo[j] = hi[j] = vdupq_n_s32(bias[j]);
                const int16_t* c = centre + x;
                for (int t = 0; t < taps; ++t) {
                    const int16x8_t v = vld1q_s16(c + off[static_cast<size_t>(t)]);
                    const int16x8_t wv = vld1q_s16(wb + static_cast<size_t>(t) * kOB);
                    const int16x4_t vl = vget_low_s16(v);
                    lo[0] = vmlal_laneq_s16(lo[0], vl, wv, 0);
                    hi[0] = vmlal_high_laneq_s16(hi[0], v, wv, 0);
                    lo[1] = vmlal_laneq_s16(lo[1], vl, wv, 1);
                    hi[1] = vmlal_high_laneq_s16(hi[1], v, wv, 1);
                    lo[2] = vmlal_laneq_s16(lo[2], vl, wv, 2);
                    hi[2] = vmlal_high_laneq_s16(hi[2], v, wv, 2);
                    lo[3] = vmlal_laneq_s16(lo[3], vl, wv, 3);
                    hi[3] = vmlal_high_laneq_s16(hi[3], v, wv, 3);
                    lo[4] = vmlal_laneq_s16(lo[4], vl, wv, 4);
                    hi[4] = vmlal_high_laneq_s16(hi[4], v, wv, 4);
                    lo[5] = vmlal_laneq_s16(lo[5], vl, wv, 5);
                    hi[5] = vmlal_high_laneq_s16(hi[5], v, wv, 5);
                    lo[6] = vmlal_laneq_s16(lo[6], vl, wv, 6);
                    hi[6] = vmlal_high_laneq_s16(hi[6], v, wv, 6);
                    lo[7] = vmlal_laneq_s16(lo[7], vl, wv, 7);
                    hi[7] = vmlal_high_laneq_s16(hi[7], v, wv, 7);
                }
                for (int j = 0; j < nco; ++j) {
                    int32_t a[kPX];
                    vst1q_s32(a, lo[j]);
                    vst1q_s32(a + 4, hi[j]);
                    int16_t* o = dst.ch(b * kOB + j) + static_cast<size_t>(y + 1) * dst.pw + 1 + x;
                    for (int p = 0; p < kPX; ++p) o[p] = requantize(a[p], mu[j], sh[j], l.relu);
                }
            }
#else
            for (; x + kPX <= we; x += kPX) {
                int32_t a[kOB][kPX];
                for (int j = 0; j < kOB; ++j)
                    for (int p = 0; p < kPX; ++p) a[j][p] = bias[j];
                const int16_t* c = centre + x;
                for (int t = 0; t < taps; ++t) {
                    const int16_t* v = c + off[static_cast<size_t>(t)];
                    const int16_t* wt = wb + static_cast<size_t>(t) * kOB;
                    for (int j = 0; j < kOB; ++j)
                        for (int p = 0; p < kPX; ++p) a[j][p] += static_cast<int32_t>(wt[j]) * v[p];
                }
                for (int j = 0; j < nco; ++j) {
                    int16_t* o = dst.ch(b * kOB + j) + static_cast<size_t>(y + 1) * dst.pw + 1 + x;
                    for (int p = 0; p < kPX; ++p) o[p] = requantize(a[j][p], mu[j], sh[j], l.relu);
                }
            }
#endif
            for (; x < we; ++x) {  // tail pixels
                int32_t a[kOB];
                for (int j = 0; j < kOB; ++j) a[j] = bias[j];
                const int16_t* c = centre + x;
                for (int t = 0; t < taps; ++t) {
                    const int32_t v = c[off[static_cast<size_t>(t)]];
                    const int16_t* wt = wb + static_cast<size_t>(t) * kOB;
                    for (int j = 0; j < kOB; ++j) a[j] += wt[j] * v;
                }
                for (int j = 0; j < nco; ++j)
                    dst.ch(b * kOB + j)[static_cast<size_t>(y + 1) * dst.pw + 1 + x] = requantize(a[j], mu[j], sh[j], l.relu);
            }
        }
    }
}
void add_tile(const Layer& l, const Plane& a, const Plane& b, Plane& dst, int we, int he) {
    for (int c = 0; c < l.cout; ++c)
        for (int y = 0; y < he; ++y) {
            const size_t off = static_cast<size_t>(y + 1) * a.pw + 1;
            const int16_t* pa = a.ch(c) + off;
            const int16_t* pb = b.ch(c) + off;
            int16_t* o = dst.ch(c) + off;
            for (int x = 0; x < we; ++x) o[x] = add_requantize(pa[x], pb[x], l.m0, l.m1, l.add_shift);
        }
}

}  // namespace

bool run_cpu(const Model& m, const int16_t* in, int w, int h, int16_t* out, int threads, int tile, std::string* err) {
    try {
        if (!in || !out || w <= 0 || h <= 0) {
            if (err) *err = "invalid arguments";
            return false;
        }
        if (!validate_model(m, err)) return false;
        const std::vector<Tile> tiles = make_tiles(w, h, tile, m.radius());
        std::vector<PackedConv> packed(m.layers.size());
        for (size_t i = 0; i < m.layers.size(); ++i)
            if (m.layers[i].type == LayerType::Conv) packed[i] = pack_conv(m.layers[i]);
        const size_t plane = static_cast<size_t>(w) * h;
        std::atomic<bool> alloc_failed{false};
        parallel_tasks(static_cast<int>(tiles.size()), threads, [&](int ti) {
            try {
                const Tile& t = tiles[static_cast<size_t>(ti)];
                const int we = t.ex1 - t.ex0, he = t.ey1 - t.ey0;
                std::vector<Plane> slots(static_cast<size_t>(m.num_slots));
                slots[0].init(m.in_channels, we, he);
                for (int c = 0; c < m.in_channels; ++c)
                    for (int y = 0; y < he; ++y)
                        std::memcpy(slots[0].ch(c) + static_cast<size_t>(y + 1) * slots[0].pw + 1,
                                    in + c * plane + static_cast<size_t>(t.ey0 + y) * w + t.ex0,
                                    static_cast<size_t>(we) * sizeof(int16_t));
                std::vector<ptrdiff_t> off;
                for (size_t li = 0; li < m.layers.size(); ++li) {
                    const Layer& l = m.layers[li];
                    Plane& d = slots[static_cast<size_t>(l.dst)];
                    if (d.c != l.cout || d.pw != we + 2 || d.ph != he + 2) d.init(l.cout, we, he);
                    if (l.type == LayerType::Conv) {
                        conv_tile(l, packed[li], slots[static_cast<size_t>(l.src0)], d, we, he, off);
                    } else {
                        add_tile(l, slots[static_cast<size_t>(l.src0)], slots[static_cast<size_t>(l.src1)], d, we, he);
                    }
                }
                const Plane& o = slots[static_cast<size_t>(m.out_slot)];
                for (int c = 0; c < m.out_channels; ++c)
                    for (int y = t.y0; y < t.y1; ++y)
                        std::memcpy(out + c * plane + static_cast<size_t>(y) * w + t.x0,
                                    o.ch(c) + static_cast<size_t>(y - t.ey0 + 1) * o.pw + (t.x0 - t.ex0 + 1),
                                    static_cast<size_t>(t.x1 - t.x0) * sizeof(int16_t));
            } catch (const std::bad_alloc&) {
                alloc_failed = true;
            }
        });
        if (alloc_failed) {
            if (err) *err = "out of memory";
            return false;
        }
        return true;
    } catch (...) {
        if (err) *err = "exception during inference";
        return false;
    }
}

}  // namespace nn
}  // namespace holoscope
