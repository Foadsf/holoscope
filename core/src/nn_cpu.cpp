// holoscope: CPU backend of the deterministic NN engine. Fixed tiles (make_tiles) in parallel; each tile computes
// every layer on its halo-extended region in zero-bordered int16 planes and writes only its own output pixels.
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <atomic>
#include <cstring>
#include <new>
#include <string>
#include <vector>

#include "holoscope/nn.hpp"
#include "holoscope/parallel.hpp"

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

void conv_tile(const Layer& l, const Plane& src, Plane& dst, int we, int he, std::vector<int32_t>& acc) {
    const int r = (l.k - 1) / 2;
    const int taps = l.cin * l.k * l.k;
    acc.resize(static_cast<size_t>(we));
    for (int co = 0; co < l.cout; ++co) {
        const int8_t* wc = l.w.data() + static_cast<size_t>(co) * taps;
        const int32_t b = l.bias[static_cast<size_t>(co)], mu = l.mult[static_cast<size_t>(co)];
        const int sh = l.shift[static_cast<size_t>(co)];
        int16_t* out = dst.ch(co);
        for (int y = 0; y < he; ++y) {
            int32_t* a = acc.data();
            for (int x = 0; x < we; ++x) a[x] = b;
            for (int ci = 0; ci < l.cin; ++ci) {
                const int16_t* plane = src.ch(ci);
                for (int ky = 0; ky < l.k; ++ky) {
                    const int16_t* row = plane + static_cast<size_t>(y + 1 + ky - r) * src.pw + (1 - r);
                    for (int kx = 0; kx < l.k; ++kx) {
                        const int32_t wv = wc[(ci * l.k + ky) * l.k + kx];
                        if (wv == 0) continue;
                        const int16_t* p = row + kx;
                        for (int x = 0; x < we; ++x) a[x] += wv * p[x];
                    }
                }
            }
            int16_t* o = out + static_cast<size_t>(y + 1) * dst.pw + 1;
            for (int x = 0; x < we; ++x) o[x] = requantize(a[x], mu, sh, l.relu);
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
                std::vector<int32_t> acc;
                for (const Layer& l : m.layers) {
                    Plane& d = slots[static_cast<size_t>(l.dst)];
                    if (d.c != l.cout || d.pw != we + 2 || d.ph != he + 2) d.init(l.cout, we, he);
                    if (l.type == LayerType::Conv) {
                        conv_tile(l, slots[static_cast<size_t>(l.src0)], d, we, he, acc);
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
