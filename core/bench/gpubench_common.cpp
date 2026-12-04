// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <cmath>
#include <cstdio>

#include "gpubench.hpp"
#include "gpubench_ahb.hpp"
#include "holoscope/focus.hpp"

namespace gpubench {

namespace {
struct Rng {
    uint64_t s;
    explicit Rng(uint64_t seed) : s(seed * 0x9E3779B97F4A7C15ull + 7) {}
    uint32_t next() {
        s ^= s << 13;
        s ^= s >> 7;
        s ^= s << 17;
        return static_cast<uint32_t>(s >> 16);
    }
    int range(int lo, int hi) { return lo + static_cast<int>(next() % static_cast<uint32_t>(hi - lo + 1)); }
};
}  // namespace

ConvProblem make_conv(int w, int h, int layers) {
    ConvProblem p;
    p.w = w;
    p.h = h;
    p.layers = layers;
    Rng r(1);
    holoscope::nn::Model& m = p.model;
    m.in_channels = m.out_channels = p.c;
    m.num_slots = 3;
    int src = 0;
    for (int l = 0; l < layers; ++l) {
        holoscope::nn::Layer ly;
        ly.type = holoscope::nn::LayerType::Conv;
        ly.src0 = src;
        ly.dst = src == 1 ? 2 : 1;
        ly.cin = ly.cout = p.c;
        ly.k = 3;
        ly.relu = true;
        ly.w.resize(static_cast<size_t>(p.c) * p.c * 9);
        for (auto& v : ly.w) v = static_cast<int8_t>(r.range(-40, 40));
        for (int co = 0; co < p.c; ++co) {
            ly.bias.push_back(r.range(-200000, 200000));
            ly.mult.push_back(static_cast<int32_t>(0x40000000u + (r.next() & 0x3FFFFFFFu)));
            ly.shift.push_back(static_cast<uint8_t>(r.range(38, 39)));
        }
        m.layers.push_back(ly);
        src = ly.dst;
    }
    m.out_slot = src;
    p.in.resize(static_cast<size_t>(p.c) * w * h);
    for (size_t i = 0; i < p.in.size(); ++i) {
        const int x = static_cast<int>(i % static_cast<size_t>(w)), y = static_cast<int>((i / w) % h);
        p.in[i] = (x * 37 + y * 23) % 4000 - 2000 + r.range(-300, 300);
    }
    return p;
}

MergeProblem make_merge(int w, int h, int n) {
    MergeProblem p;
    p.w = w & ~1;
    p.h = h;
    p.n = n;
    Rng r(2);
    p.frames.resize(static_cast<size_t>(n) * p.w * h);
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < p.w; ++x) {
            const int base = 200 + (x * 3 + y * 5) % 600;
            for (int f = 0; f < n; ++f) {
                int v = base + r.range(-25, 25);
                if ((x + y + f) % 7 == 0) v += (x & 1) ? 60 : -60;  // into the 3..5 sigma ramp of the weight
                if (f == 3 && x > p.w / 2 && y < h / 4) v += 300;  // a moving object in one frame
                p.frames[(static_cast<size_t>(f) * h + y) * p.w + x] = static_cast<uint16_t>(std::clamp(v, 0, 1023));
            }
        }
    return p;
}

SgmProblem make_sgm(int w, int h) {
    SgmProblem p;
    p.w = w;
    p.h = h;
    Rng r(3);
    p.cost.resize(static_cast<size_t>(w) * h * p.d);
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            const int best = (x / 7 + y / 11) % p.d;
            for (int d = 0; d < p.d; ++d)
                p.cost[(static_cast<size_t>(y) * w + x) * p.d + d] =
                    static_cast<uint8_t>(std::min(255, std::abs(d - best) * 6 + r.range(0, 40)));
        }
    return p;
}

FocusProblem make_focus(int w, int h) {
    FocusProblem p;
    p.w = w;
    p.h = h;
    Rng r(4);
    p.rgba.resize(static_cast<size_t>(w) * h * 4);
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            uint8_t* q = &p.rgba[(static_cast<size_t>(y) * w + x) * 4];
            q[0] = static_cast<uint8_t>(((x / 9 + y / 13) & 1) * 140 + 40 + r.range(0, 30));
            q[1] = q[2] = 128;
            q[3] = 255;
        }
    return p;
}

std::vector<int16_t> ref_conv(const ConvProblem& p) {
    std::vector<int16_t> in(p.in.size()), out(p.in.size());
    for (size_t i = 0; i < in.size(); ++i) in[i] = static_cast<int16_t>(p.in[i]);
    std::string err;
    holoscope::nn::run_cpu(p.model, in.data(), p.w, p.h, out.data(), 0, 0, &err);
    return out;
}

std::vector<float> ref_conv_float(const ConvProblem& p) {
    // The same network in float: real = int * 1, weights as integers, requantisation as a float scale.
    const size_t plane = static_cast<size_t>(p.w) * p.h;
    std::vector<float> a(p.in.begin(), p.in.end()), b(a.size());
    for (const auto& l : p.model.layers) {
        for (int co = 0; co < l.cout; ++co) {
            const double scale = l.mult[static_cast<size_t>(co)] / std::ldexp(1.0, l.shift[static_cast<size_t>(co)]);
            for (int y = 0; y < p.h; ++y)
                for (int x = 0; x < p.w; ++x) {
                    double acc = l.bias[static_cast<size_t>(co)];
                    for (int ci = 0; ci < l.cin; ++ci)
                        for (int ky = 0; ky < 3; ++ky)
                            for (int kx = 0; kx < 3; ++kx) {
                                const int yy = y + ky - 1, xx = x + kx - 1;
                                if (yy < 0 || yy >= p.h || xx < 0 || xx >= p.w) continue;
                                acc += l.w[((static_cast<size_t>(co) * l.cin + ci) * 3 + ky) * 3 + kx] *
                                       a[ci * plane + static_cast<size_t>(yy) * p.w + xx];
                            }
                    b[co * plane + static_cast<size_t>(y) * p.w + x] =
                        static_cast<float>(std::min(32767.0, std::max(0.0, acc * scale)));
                }
        }
        std::swap(a, b);
    }
    return a;
}

uint32_t isqrt(uint32_t v) {  // exact floor(sqrt(v)), digit by digit (the GPU kernels use the same loop)
    uint32_t r = 0, bit = 1u << 30;
    while (bit > v) bit >>= 2;
    while (bit) {
        if (v >= r + bit) {
            v -= r + bit;
            r = (r >> 1) + bit;
        } else {
            r >>= 1;
        }
        bit >>= 2;
    }
    return r;
}

int32_t merge_weight(int32_t d, int32_t s16) {  // 1 (256) up to z = 3, linear to 0 at z = 5; sigma in 1/16 DN
    const int32_t a = std::abs(d) * 16;
    if (a <= 3 * s16) return 256;
    if (a >= 5 * s16) return 0;
    return (256 * (5 * s16 - a)) / (2 * s16);
}

std::vector<uint16_t> ref_merge(const MergeProblem& p) {
    const size_t plane = static_cast<size_t>(p.w) * p.h;
    std::vector<uint16_t> out(plane);
    for (size_t i = 0; i < plane; ++i) {
        const int32_t f0 = p.frames[i];
        const int32_t s16 =
            std::max<int32_t>(1, static_cast<int32_t>(isqrt(static_cast<uint32_t>(((p.a_q8 * f0) >> 8) + p.b) * 256u)));
        int32_t num = f0 * 256, den = 256;
        for (int f = 1; f < p.n; ++f) {
            const int32_t v = p.frames[static_cast<size_t>(f) * plane + i];
            const int32_t wgt = merge_weight(v - f0, s16);
            num += wgt * v;
            den += wgt;
        }
        out[i] = static_cast<uint16_t>((num + den / 2) / den);
    }
    return out;
}

std::vector<uint16_t> ref_sgm(const SgmProblem& p) {
    std::vector<uint16_t> out(p.cost.size());
    std::vector<int32_t> prev(static_cast<size_t>(p.d)), cur(static_cast<size_t>(p.d));
    for (int y = 0; y < p.h; ++y) {
        for (int x = 0; x < p.w; ++x) {
            const uint8_t* c = &p.cost[(static_cast<size_t>(y) * p.w + x) * p.d];
            if (x == 0) {
                for (int d = 0; d < p.d; ++d) cur[static_cast<size_t>(d)] = c[d];
            } else {
                const int32_t mp = *std::min_element(prev.begin(), prev.end());
                for (int d = 0; d < p.d; ++d) {
                    int32_t best = prev[static_cast<size_t>(d)];
                    if (d > 0) best = std::min(best, prev[static_cast<size_t>(d - 1)] + p.p1);
                    if (d + 1 < p.d) best = std::min(best, prev[static_cast<size_t>(d + 1)] + p.p1);
                    best = std::min(best, mp + p.p2);
                    cur[static_cast<size_t>(d)] = c[d] + best - mp;
                }
            }
            for (int d = 0; d < p.d; ++d)
                out[(static_cast<size_t>(y) * p.w + x) * p.d + d] = static_cast<uint16_t>(cur[static_cast<size_t>(d)]);
            std::swap(prev, cur);
        }
    }
    return out;
}

std::vector<int32_t> ref_focus(const FocusProblem& p) {
    std::vector<uint8_t> luma(static_cast<size_t>(p.w) * p.h);
    for (size_t i = 0; i < luma.size(); ++i) luma[i] = p.rgba[i * 4];
    std::vector<int32_t> ml(luma.size());
    holoscope::modified_laplacian(luma.data(), p.w, p.h, p.w, ml.data(), 1);
    const int tx = p.w / p.tile, ty = p.h / p.tile;
    std::vector<int32_t> out(static_cast<size_t>(tx) * ty, 0);
    for (int y = 0; y < ty * p.tile; ++y)
        for (int x = 0; x < tx * p.tile; ++x)
            out[static_cast<size_t>(y / p.tile) * tx + x / p.tile] += ml[static_cast<size_t>(y) * p.w + x];
    return out;
}

void pack_conv(const holoscope::nn::Layer& l, std::vector<int32_t>& wt, std::vector<int32_t>& prm, int& g4) {
    g4 = (l.cout + 3) / 4;
    const int taps = l.cin * 9;
    wt.assign(static_cast<size_t>(taps) * g4 * 4, 0);
    for (int co = 0; co < l.cout; ++co)
        for (int t = 0; t < taps; ++t)
            wt[(static_cast<size_t>(t) * g4 + co / 4) * 4 + co % 4] = l.w[static_cast<size_t>(co) * taps + t];
    prm.assign(static_cast<size_t>(3) * g4 * 4, 32);
    for (int co = 0; co < l.cout; ++co) {
        prm[static_cast<size_t>(co)] = l.bias[static_cast<size_t>(co)];
        prm[static_cast<size_t>(g4 * 4 + co)] = l.mult[static_cast<size_t>(co)];
        prm[static_cast<size_t>(2 * g4 * 4 + co)] = l.shift[static_cast<size_t>(co)];
    }
}

const uint8_t* camera_frame(const FocusProblem& p, std::vector<uint8_t>& scratch) {
#if GPUBENCH_HAVE_AHB
    if (p.cam) {
        const uint8_t* src = p.cam->lock_read();
        if (src) {
            scratch.resize(p.rgba.size());
            for (int y = 0; y < p.h; ++y)
                std::memcpy(scratch.data() + static_cast<size_t>(y) * p.w * 4,
                            src + static_cast<size_t>(y) * p.cam->stride_px * 4, static_cast<size_t>(p.w) * 4);
            p.cam->unlock();
            return scratch.data();
        }
    }
#endif
    (void)scratch;
    return p.rgba.data();
}

double median(std::vector<double> v) {
    if (v.empty()) return -1;
    std::sort(v.begin(), v.end());
    return v[v.size() / 2];
}

std::string json_escape(const std::string& s) {
    std::string o;
    for (char c : s) {
        if (c == '"' || c == '\\') o += '\\';
        if (static_cast<unsigned char>(c) < 0x20) continue;
        o += c;
    }
    return o;
}

std::string to_json(const Timing& t) {
    char b[256];
    std::string s = "{\"backend\":\"" + json_escape(t.backend) + "\",\"kernel\":\"" + json_escape(t.kernel) +
                    "\",\"variant\":\"" + json_escape(t.variant) + "\",\"available\":" + (t.available ? "true" : "false");
    std::snprintf(b, sizeof b, ",\"exact\":%s,\"mismatches\":%lld,\"e2e_ms\":%.2f,\"kernel_ms\":%.2f,\"max_abs_err\":%.3f",
                  t.exact ? "true" : "false", t.mismatches, t.e2e_ms, t.kernel_ms, t.max_abs_err);
    s += b;
    if (!t.note.empty()) s += ",\"note\":\"" + json_escape(t.note) + "\"";
    for (const auto& kv : t.detail) s += ",\"" + json_escape(kv.first) + "\":\"" + json_escape(kv.second) + "\"";
    return s + "}";
}

void bench_cpu(const Options& o, const ConvProblem& cp, const MergeProblem& mp, const SgmProblem& sp,
               const FocusProblem& fp, std::vector<Timing>& out) {
    auto time = [&](const char* kernel, auto&& fn) {
        Timing t;
        t.backend = "cpu";
        t.kernel = kernel;
        t.variant = "int";
        t.available = t.exact = true;
        t.mismatches = 0;
        std::vector<double> v;
        for (int i = 0; i <= o.repeat; ++i) {
            const auto t0 = Clock::now();
            fn();
            if (i) v.push_back(ms_since(t0));
        }
        t.e2e_ms = t.kernel_ms = median(v);
        t.note = kernel == std::string("conv") ? "4 big-core threads, NEON" : "single thread reference";
        out.push_back(t);
    };
    time("conv", [&] { ref_conv(cp); });
    time("merge", [&] { ref_merge(mp); });
    time("sgm", [&] { ref_sgm(sp); });
    time("focus", [&] { ref_focus(fp); });
}

}  // namespace gpubench
