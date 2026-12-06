// G-TIME-4 parity (docs/gates/CAPTURE.md): the Vulkan burst merge (merge_vk.hpp) must give the same bits as merge_raw
// on the CPU: every output sample, the clip mask, every tile offset, the global offsets and the weight statistics.
// Seeded synthetic bursts: uniform and bracketed, aligned and not, the default noise model, an odd geometry with
// per-phase black levels, the raw frames split over several buffers (as on the phone), 16 frames, and a burst
// outside the GPU's envelope (must report Unsupported and fall back to the CPU). Exits 77 (skip) when no Vulkan
// device exists; CI treats a skip as a failure. --inject-error must fail. --selftest prints one JSON line.
// Usage: test_vk_merge [--inject-error] [--selftest] [--size WxH (adds a phone-size uniform burst)]
// SPDX-License-Identifier: Apache-2.0
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "../tests/raw_test_bursts.hpp"
#include "merge_vk.hpp"

using namespace holoscope;

namespace {

struct Case {
    std::string name;
    int w, h, n;
    uint64_t seed;
    int iso = 100;
    std::vector<double> ev;
    MergeParams p;
    bool default_noise = false;
    float black[4] = {0, 0, 0, 0};  // all 0: the burst's own black
    int cap_frames = 0;             // > 0: at most this many raw frames per GPU buffer
    bool supported = true;
    // > 0: a hand-made burst at the envelope's edge (crafted_burst) whose 64-bit products pass 2^64 (issue #80),
    // with its own noise model and an expectation the CPU result must meet besides the GPU matching it
    int crafted = 0;
    NoiseModel nm;
    double weight_lo = -1, weight_hi = 2;  // the mean weight must lie in [lo, hi]
    long long moved_max = -1;              // >= 0: at most this many tiles leave the global offset
};

// 1: white 2047, a uniform reference at 1000 DN and a -3 EV frame at 2044 DN under a large shot noise: inner quads
// fall in the graded weight range with 2^18 S^2 ~ 2^64.2 (weight 55 of 256). 2: period-4 quad stripes, the frame's
// left half shifted one quad right and its right half one left, under a shot noise so large that Cb Lsum just
// passes 2^64: no tile improvement beats the noise, so no tile may move.
rawtest::Burst crafted_burst(int kind) {
    rawtest::Burst b;
    b.white = 2047;
    b.black = 0;
    b.iso = {100, 100};
    if (kind == 1) {
        b.w = b.h = 128;
        b.data = {std::vector<uint16_t>(128 * 128, 1000), std::vector<uint16_t>(128 * 128, 2044)};
        b.exposure_s = {0.008, 0.001};
        return b;
    }
    b.w = b.h = 256;
    b.exposure_s = {0.01, 0.01};
    auto stripe = [](int q) { return static_cast<uint16_t>(((q & 3) >> 1) ? 2040 : 0); };
    b.data.assign(2, std::vector<uint16_t>(256 * 256));
    for (int y = 0; y < 256; ++y)
        for (int x = 0; x < 256; ++x) {
            const int q = x / 2;
            b.data[0][static_cast<size_t>(y) * 256 + x] = stripe(q + 4);
            b.data[1][static_cast<size_t>(y) * 256 + x] = stripe(q < 64 ? q + 3 : q + 5);
        }
    return b;
}

}  // namespace

int main(int argc, char** argv) {
    bool inject = false, selftest = false;
    int bw = 0, bh = 0;
    for (int i = 1; i < argc; ++i) {
        inject |= std::strcmp(argv[i], "--inject-error") == 0;
        selftest |= std::strcmp(argv[i], "--selftest") == 0;
        if (std::strcmp(argv[i], "--size") == 0 && i + 1 < argc && std::sscanf(argv[++i], "%dx%d", &bw, &bh) != 2)
            return 2;
    }
    std::string err;
    auto vk = VkCompute::create(&err);
    if (!vk) {
        std::printf(selftest ? "{\"merge_parity\":\"skip\",\"error\":\"%s\"}\n" : "SKIP: %s\n", err.c_str());
        return 77;
    }
    std::printf("device: %s (%s, Vulkan %s), max buffer %llu bytes\n", vk->device_name().c_str(),
                vk->device_type().c_str(), vk->api_version().c_str(),
                static_cast<unsigned long long>(vk->max_buffer_bytes()));

    std::vector<Case> cases;
    {
        Case c{"uniform-8", 512, 384, 8, 11};
        cases.push_back(c);
    }
    {
        Case c{"uniform-no-align", 512, 384, 4, 12};
        c.p.align = false;
        cases.push_back(c);
    }
    {
        Case c{"uniform-iso800-ref2", 640, 480, 6, 13};
        c.iso = 800;
        c.p.ref = 2;
        cases.push_back(c);
    }
    {
        Case c{"bracket-3", 512, 384, 3, 14};
        c.ev = {0, -1, 1};
        cases.push_back(c);
    }
    {
        Case c{"bracket-wide-5", 512, 384, 5, 15};
        c.ev = {0, -3, 2, -2, 1};
        cases.push_back(c);
    }
    {
        Case c{"bracket-default-noise", 384, 256, 3, 16};
        c.ev = {0, 1, -1};
        c.default_noise = true;
        cases.push_back(c);
    }
    {
        Case c{"odd-geometry-black", 334, 250, 4, 17};
        c.p.tile = 8;
        c.p.search = 5;
        c.p.ref = 1;
        c.black[0] = 64;
        c.black[1] = 63.5f;
        c.black[2] = 64.25f;
        c.black[3] = 65;
        cases.push_back(c);
    }
    {
        Case c{"split-raw-3", 512, 384, 8, 18};
        c.cap_frames = 3;
        cases.push_back(c);
    }
    {
        Case c{"frames-16-split-4", 256, 192, 16, 19};
        c.cap_frames = 4;
        cases.push_back(c);
    }
    {
        Case c{"outside-envelope", 256, 192, 2, 20};
        c.ev = {0, -4};  // gain 1/16: CPU only
        c.supported = false;
        cases.push_back(c);
    }
    {
        Case c{"envelope-weights", 128, 128, 2, 0};
        c.crafted = 1;
        c.nm.shot_per_iso = 450, c.nm.read_floor = 1;  // inner weight 55 (the 64-bit search wrapped to 256)
        c.weight_lo = 0.15, c.weight_hi = 0.35;
        cases.push_back(c);
    }
    {
        Case c{"envelope-tile-noise", 256, 256, 2, 0};
        c.crafted = 2;
        c.p.tile = 32;
        c.nm.shot_per_iso = 464500, c.nm.read_floor = 1;  // Cb Lsum = 2^64 + ~4e16: wrapped below 16 d^2
        c.moved_max = 0;
        cases.push_back(c);
    }
    if (bw > 0 && bh > 0) {
        Case c{"phone-size", bw, bh, 8, 21};
        cases.push_back(c);
    }

    long long mismatches = 0, values = 0;
    int failures = 0;
    for (const Case& c : cases) {
        const NoiseModel gen = rawtest::phone_noise();
        const rawtest::Burst b =
            c.crafted ? crafted_burst(c.crafted) : rawtest::make_burst(c.w, c.h, c.n, c.seed, gen, c.iso, c.ev);
        auto frames = b.frames();
        if (c.black[0] > 0)
            for (auto& f : frames)
                for (int k = 0; k < 4; ++k) f.black[k] = c.black[k];
        const NoiseModel nm = c.crafted ? c.nm : c.default_noise ? NoiseModel() : gen;
        std::vector<float> co, go;
        std::vector<uint8_t> cc, gc;
        MergeStats cs, gs;
        if (!merge_raw(frames, c.w, c.h, b.white, nm, c.p, co, &cc, &cs)) {
            std::printf("FAIL: %s: merge_raw refused the burst\n", c.name.c_str());
            ++failures;
            continue;
        }
        VkMergeOptions opt;
        opt.inject = inject;
        opt.frames_per_buffer = c.cap_frames;
        const VkMergeResult r = vk_merge_raw(*vk, frames, c.w, c.h, b.white, nm, c.p, go, &gc, &gs, &err, opt);
        if (!c.supported) {
            // must stay on the CPU, and merge_raw_best must fall back to it
            std::string why;
            const bool ok = merge_raw_best(vk.get(), frames, c.w, c.h, b.white, nm, c.p, go, &gc, &gs, &why);
            const bool good = r == VkMergeResult::Unsupported && ok && gs.backend == "cpu" && go == co && gc == cc;
            std::printf("  %s: %s (%s)\n", c.name.c_str(), good ? "unsupported, CPU fallback" : "WRONG", why.c_str());
            if (!good) ++failures;
            continue;
        }
        if (r != VkMergeResult::Done) {
            std::printf("FAIL: %s: %s: %s\n", c.name.c_str(), r == VkMergeResult::Failed ? "failed" : "unsupported",
                        err.c_str());
            ++failures;
            continue;
        }
        long long mm = 0;
        for (size_t k = 0; k < co.size(); ++k) mm += co[k] != go[k] || cc[k] != gc[k];
        long long tm = 0;
        for (size_t k = 0; k < cs.tile_dx.size(); ++k)
            tm += cs.tile_dx[k] != gs.tile_dx[k] || cs.tile_dy[k] != gs.tile_dy[k];
        const bool glob = cs.global_dx == gs.global_dx && cs.global_dy == gs.global_dy;
        const bool stats = cs.mean_weight == gs.mean_weight && cs.rejected_fraction == gs.rejected_fraction &&
                           cs.clipped_out == gs.clipped_out && cs.tile_dx.size() == gs.tile_dx.size();
        long long moved = 0;
        for (size_t k = 0; k < cs.tile_dx.size(); ++k)
            moved += cs.tile_dx[k] != cs.global_dx[k / (cs.tile_dx.size() / c.n)] ||
                     cs.tile_dy[k] != cs.global_dy[k / (cs.tile_dx.size() / c.n)];
        std::printf("  %s %dx%d x%d: %lld mismatching samples of %zu, %lld tile offsets differ, global %s, stats %s "
                    "(mean weight %.4f, rejected %.4f, clipped %lld, tiles off the global offset %lld; gpu %.0f ms)\n",
                    c.name.c_str(), c.w, c.h, c.n, mm, co.size(), tm, glob ? "same" : "DIFFER",
                    stats ? "same" : "DIFFER", cs.mean_weight, cs.rejected_fraction,
                    static_cast<long long>(cs.clipped_out), moved, gs.ms_gpu);
        mismatches += mm + tm + (glob ? 0 : 1) + (stats ? 0 : 1);
        if (cs.mean_weight < c.weight_lo || cs.mean_weight > c.weight_hi || (c.moved_max >= 0 && moved > c.moved_max)) {
            std::printf("FAIL: %s: the CPU result misses its expectation\n", c.name.c_str());
            ++failures;
        }
        values += static_cast<long long>(co.size() + cs.tile_dx.size()) + 2;
    }
    const bool pass = mismatches == 0 && failures == 0;
    if (selftest)
        std::printf("{\"merge_parity\":\"%s\",\"mismatches\":%lld,\"values\":%lld,\"failures\":%d,\"cases\":%zu,"
                    "\"device\":\"%s\",\"inject\":%s}\n",
                    pass ? "pass" : "fail", mismatches, values, failures, cases.size(), vk->device_name().c_str(),
                    inject ? "true" : "false");
    std::printf("MERGE-PARITY %s: %lld mismatching values of %lld, %d failed cases\n", pass ? "PASS" : "FAIL",
                mismatches, values, failures);
    return pass ? 0 : 1;
}
