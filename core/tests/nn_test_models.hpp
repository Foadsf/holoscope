// Seeded test models for the NN engine and an independent reference implementation (full image, no tiles, 64-bit
// accumulation, its own floor division). Shared by test_nn (CPU) and test_vk_nn (Vulkan parity).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <cstdlib>
#include <string>
#include <vector>

#include "holoscope/nn.hpp"

namespace nntest {

using holoscope::nn::Layer;
using holoscope::nn::LayerType;
using holoscope::nn::Model;

struct Rng {
    uint64_t s;
    explicit Rng(uint64_t seed) : s(seed * 0x9E3779B97F4A7C15ull + 1) {}
    uint32_t next() {
        s ^= s << 13;
        s ^= s >> 7;
        s ^= s << 17;
        return static_cast<uint32_t>(s >> 16);
    }
    int range(int lo, int hi) { return lo + static_cast<int>(next() % static_cast<uint32_t>(hi - lo + 1)); }
};

inline Layer conv(Rng& r, int src, int dst, int cin, int cout, int k, bool relu, int wmax, int shift_lo, int shift_hi) {
    Layer l;
    l.type = LayerType::Conv;
    l.src0 = src;
    l.dst = dst;
    l.cin = cin;
    l.cout = cout;
    l.k = k;
    l.relu = relu;
    const int taps = cin * k * k;
    l.w.resize(static_cast<size_t>(cout) * taps);
    for (auto& v : l.w) v = static_cast<int8_t>(r.range(-wmax, wmax));
    for (int co = 0; co < cout; ++co) {
        long long l1 = 0;
        for (int t = 0; t < taps; ++t) l1 += std::abs(static_cast<int>(l.w[static_cast<size_t>(co) * taps + t]));
        const long long room = 2147483647LL - l1 * 32768LL;  // keep the overflow proof satisfied
        const long long bmax = room < 1000000 ? room : 1000000;
        l.bias.push_back(static_cast<int32_t>(bmax > 0 ? r.range(-static_cast<int>(bmax), static_cast<int>(bmax)) : 0));
        l.mult.push_back(static_cast<int32_t>(0x40000000u + (r.next() & 0x3FFFFFFFu)));
        l.shift.push_back(static_cast<uint8_t>(r.range(shift_lo, shift_hi)));
    }
    return l;
}

inline Layer add(int a, int b, int dst, int c, int m0, int m1, int shift) {
    Layer l;
    l.type = LayerType::Add;
    l.src0 = a;
    l.src1 = b;
    l.dst = dst;
    l.cin = l.cout = c;
    l.k = 1;
    l.m0 = m0;
    l.m1 = m1;
    l.add_shift = shift;
    return l;
}

// Model 0: residual denoiser shape. 1: mixed kernel sizes. 2: saturating scales (clamps and ReLU everywhere).
// 3: accumulators near the int32 bound (64 input channels, large weights) and extreme shifts.
inline std::vector<Model> make_test_models(uint64_t seed) {
    std::vector<Model> ms;
    Rng r(seed);
    {
        Model m;
        m.in_channels = 4;
        m.out_channels = 4;
        m.num_slots = 4;
        m.out_slot = 3;
        m.layers.push_back(conv(r, 0, 1, 4, 16, 3, true, 40, 36, 39));
        m.layers.push_back(conv(r, 1, 2, 16, 16, 3, true, 30, 36, 39));
        m.layers.push_back(conv(r, 2, 1, 16, 4, 3, false, 30, 37, 40));
        m.layers.push_back(add(0, 1, 3, 4, 1, 1, 0));
        ms.push_back(m);
    }
    {
        Model m;
        m.in_channels = 3;
        m.out_channels = 3;
        m.num_slots = 3;
        m.out_slot = 2;
        m.layers.push_back(conv(r, 0, 1, 3, 8, 1, false, 127, 33, 36));
        m.layers.push_back(conv(r, 1, 2, 8, 8, 3, true, 60, 36, 38));
        m.layers.push_back(conv(r, 2, 1, 8, 3, 3, false, 60, 36, 38));
        m.layers.push_back(add(1, 0, 2, 3, 3, -5, 2));
        ms.push_back(m);
    }
    {
        Model m;
        m.in_channels = 1;
        m.out_channels = 1;
        m.num_slots = 3;
        m.out_slot = 2;
        m.layers.push_back(conv(r, 0, 1, 1, 5, 3, true, 127, 32, 33));
        m.layers.push_back(conv(r, 1, 2, 5, 1, 3, true, 127, 32, 34));
        ms.push_back(m);
    }
    {
        Model m;
        m.in_channels = 2;
        m.out_channels = 1;
        m.num_slots = 3;
        m.out_slot = 2;
        m.layers.push_back(conv(r, 0, 1, 2, 64, 1, false, 127, 32, 34));
        Layer big = conv(r, 1, 2, 64, 2, 3, false, 127, 32, 62);
        // Push the accumulator bound to just under 2^31: |w| = 113 on all 576 taps (L1 = 65088), bias set to the rest.
        // Channel 0 uses the largest shift (62), channel 1 an unsaturated one.
        for (auto& v : big.w) v = static_cast<int8_t>(v >= 0 ? 113 : -113);
        for (int c = 0; c < 2; ++c) {
            big.bias[static_cast<size_t>(c)] = static_cast<int32_t>(2147483647LL - 65088LL * 32768LL);
            big.mult[static_cast<size_t>(c)] = 0x7FFFFFFF;
        }
        big.shift[0] = 62;
        big.shift[1] = 46;
        m.layers.push_back(big);
        Layer last = conv(r, 2, 1, 2, 1, 3, false, 127, 40, 40);
        m.layers.push_back(last);
        m.out_slot = 1;
        ms.push_back(m);
    }
    return ms;
}

inline std::vector<int16_t> random_input(int c, int w, int h, uint64_t seed) {
    Rng r(seed);
    std::vector<int16_t> v(static_cast<size_t>(c) * w * h);
    // Half full-range noise (worst case for the accumulators), half smooth ramps with noise.
    for (size_t i = 0; i < v.size(); ++i) {
        if (seed & 1) {
            v[i] = static_cast<int16_t>(static_cast<int32_t>(r.next() & 0xFFFF) - 32768);
        } else {
            const int x = static_cast<int>(i % static_cast<size_t>(w)), y = static_cast<int>((i / w) % h);
            v[i] = static_cast<int16_t>((x * 37 + y * 23) % 4000 - 2000 + r.range(-300, 300));
        }
    }
    return v;
}

inline int64_t floor_div_pow2(int64_t q, int s) {
    if (q >= 0) return q >> s;
    return -((-q + (static_cast<int64_t>(1) << s) - 1) >> s);
}

inline int16_t sat16(int64_t v) { return static_cast<int16_t>(v > 32767 ? 32767 : (v < -32768 ? -32768 : v)); }

// Reference: straightforward loops over the whole image with explicit bounds tests. Sets *overflow if any
// accumulator leaves int32 (it must never, by the loader's proof).
inline std::vector<int16_t> reference_run(const Model& m, const std::vector<int16_t>& in, int w, int h,
                                          bool* overflow) {
    const size_t plane = static_cast<size_t>(w) * h;
    std::vector<std::vector<int16_t>> slot(static_cast<size_t>(m.num_slots));
    slot[0] = in;
    for (const Layer& l : m.layers) {
        std::vector<int16_t> out(static_cast<size_t>(l.cout) * plane);
        const std::vector<int16_t>& a = slot[static_cast<size_t>(l.src0)];
        if (l.type == LayerType::Conv) {
            const int r = (l.k - 1) / 2;
            for (int co = 0; co < l.cout; ++co)
                for (int y = 0; y < h; ++y)
                    for (int x = 0; x < w; ++x) {
                        int64_t acc = l.bias[static_cast<size_t>(co)];
                        for (int ci = 0; ci < l.cin; ++ci)
                            for (int ky = 0; ky < l.k; ++ky)
                                for (int kx = 0; kx < l.k; ++kx) {
                                    const int yy = y + ky - r, xx = x + kx - r;
                                    if (yy < 0 || yy >= h || xx < 0 || xx >= w) continue;
                                    acc += static_cast<int64_t>(
                                               l.w[((static_cast<size_t>(co) * l.cin + ci) * l.k + ky) * l.k + kx]) *
                                           a[ci * plane + static_cast<size_t>(yy) * w + xx];
                                }
                        if (acc > 2147483647LL || acc < -2147483648LL) *overflow = true;
                        const int s = l.shift[static_cast<size_t>(co)];
                        int64_t v = floor_div_pow2(acc * l.mult[static_cast<size_t>(co)] + (static_cast<int64_t>(1) << (s - 1)), s);
                        if (l.relu && v < 0) v = 0;
                        out[co * plane + static_cast<size_t>(y) * w + x] = sat16(v);
                    }
        } else {
            const std::vector<int16_t>& b = slot[static_cast<size_t>(l.src1)];
            for (size_t i = 0; i < out.size(); ++i) {
                int64_t s = static_cast<int64_t>(a[i]) * l.m0 + static_cast<int64_t>(b[i]) * l.m1;
                if (l.add_shift > 0) s += static_cast<int64_t>(1) << (l.add_shift - 1);
                out[i] = sat16(floor_div_pow2(s, l.add_shift));
            }
        }
        slot[static_cast<size_t>(l.dst)] = std::move(out);
    }
    return slot[static_cast<size_t>(m.out_slot)];
}

}  // namespace nntest
