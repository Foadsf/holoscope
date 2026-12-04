// Tests of the capture engine's raw path: DNG layout, photon-transfer fit, burst alignment, denoise and HDR merge,
// thread-count determinism. Negative control (--no-align): a shifted burst merged without alignment must fail.
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

#include "check.hpp"
#include "holoscope/dng.hpp"
#include "holoscope/parallel.hpp"
#include "holoscope/raw_merge.hpp"

using namespace holoscope;

namespace {

const int W = 256, H = 192, WHITE = 1023;
const float BLACK = 64.0f;
// Truth noise model at ISO 100: var = 0.5 * x + 4
const double SHOT100 = 0.5, READ100 = 4.0;

// A textured scene in DN above black at the reference exposure, with a sharp diagonal edge.
double scene(double x, double y) {
    return 120 + 80 * std::sin(x * 0.11) * std::cos(y * 0.07) + (x + 0.4 * y > 150 ? 220 : 0);
}

std::vector<uint16_t> shoot(std::mt19937& rng, double gain, int sx, int sy, bool noise = true) {
    std::vector<uint16_t> px(static_cast<size_t>(W) * H);
    std::normal_distribution<double> n01(0, 1);
    for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) {
            const double m = scene(x + sx, y + sy) * gain;
            const double v = SHOT100 * m + READ100;
            double r = BLACK + m + (noise ? std::sqrt(v) * n01(rng) : 0);
            r = std::floor(r + 0.5);
            px[static_cast<size_t>(y) * W + x] = static_cast<uint16_t>(std::min<double>(WHITE, std::max(0.0, r)));
        }
    return px;
}

RawFrame view(const std::vector<uint16_t>& px, double exposure_s) {
    RawFrame f;
    f.data = px.data();
    f.stride = W;
    for (float& b : f.black) b = BLACK;
    f.exposure_s = exposure_s;
    f.iso = 100;
    return f;
}

NoiseModel truth_model() {
    NoiseModel m;
    m.shot_per_iso = SHOT100 / 100;
    m.read_per_iso2 = READ100 / 1e4;
    m.read_floor = 0;
    return m;
}

double rms_err(const std::vector<float>& v, int border) {
    double s = 0;
    int n = 0;
    for (int y = border; y < H - border; ++y)
        for (int x = border; x < W - border; ++x) {
            const double e = v[static_cast<size_t>(y) * W + x] - scene(x, y);
            s += e * e;
            ++n;
        }
    return std::sqrt(s / n);
}

void test_dng() {
    std::vector<uint16_t> px(16 * 8);
    for (size_t i = 0; i < px.size(); ++i) px[i] = static_cast<uint16_t>(i * 7);
    DngMeta m;
    m.width = 16;
    m.height = 8;
    m.cfa = 1;  // GRBG
    m.black[0] = 64;
    m.black[1] = 64.5;
    m.black[2] = 63;
    m.black[3] = 64;
    m.white = 1023;
    m.make = "test";
    m.model = "unit";
    m.exposure_s = 0.01;
    m.iso = 100;
    std::vector<uint8_t> b;
    CHECK(dng_encode(px.data(), 16, m, b));
    CHECK(b.size() > 16 * 8 * 2);
    CHECK(b[0] == 'I' && b[1] == 'I' && b[2] == 42);
    auto u16 = [&](size_t o) { return static_cast<unsigned>(b[o] | (b[o + 1] << 8)); };
    auto u32 = [&](size_t o) { return static_cast<unsigned>(b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)); };
    const unsigned n = u16(8);
    unsigned prev = 0, strip = 0, cfa_pat = 0, white = 0;
    bool sorted = true;
    for (unsigned i = 0; i < n; ++i) {
        const size_t e = 10 + 12 * i;
        const unsigned tag = u16(e);
        if (tag <= prev) sorted = false;
        prev = tag;
        if (tag == 273) strip = u32(e + 8);
        if (tag == 33422) cfa_pat = u32(e + 8);
        if (tag == 50717) white = u32(e + 8);
    }
    CHECK(sorted);
    CHECK(cfa_pat == (1u | (0u << 8) | (2u << 16) | (1u << 24)));
    CHECK(white == 1023);
    CHECK(strip + 16 * 8 * 2 == b.size());
    CHECK(u16(strip + 2 * 5) == 35);
    CHECK(cfa_color(0, 0, 0) == 0 && cfa_color(3, 0, 0) == 2 && cfa_color(1, 0, 1) == 0 && cfa_color(2, 1, 0) == 0);
}

void test_ptc() {
    std::mt19937 rng(7);
    std::vector<double> iso, slope, icpt;
    for (double g : {0.5, 1.0, 2.0}) {  // three gains model ISO 50, 100, 200 at the sensor
        // at ISO s: shot = SHOT100 * s/100, read = READ100 * (s/100)^2
        const double s = 100 * g;
        std::vector<uint16_t> a(static_cast<size_t>(W) * H), b(static_cast<size_t>(W) * H);
        std::normal_distribution<double> n01(0, 1);
        for (int y = 0; y < H; ++y)
            for (int x = 0; x < W; ++x) {
                const double m = 600.0 * x / W + 0.1 * scene(x, y);  // dark to bright: the intercept is measured
                const double v = SHOT100 * g * m + READ100 * g * g;
                for (auto* p : {&a, &b}) {
                    const double r = std::floor(BLACK + m + std::sqrt(v) * n01(rng) + 0.5);
                    (*p)[static_cast<size_t>(y) * W + x] = static_cast<uint16_t>(std::min<double>(WHITE, std::max(0.0, r)));
                }
            }
        std::vector<double> mean, var;
        const int nb = ptc_pair(view(a, 0.01), view(b, 0.01), W, H, WHITE, 8, mean, var);
        CHECK(nb > 300);
        const LineFit f = fit_ptc(mean, var, 24);
        std::printf("  ptc g=%.1f: slope %.4f (truth %.4f) intercept %.3f (truth %.3f)\n", g, f.slope, SHOT100 * g,
                    f.intercept, READ100 * g * g + 1.0 / 12);
        CHECK(std::fabs(f.slope / (SHOT100 * g) - 1) < 0.05);
        CHECK(std::fabs(f.intercept - (READ100 * g * g + 1.0 / 12)) < 0.15 * (READ100 * g * g) + 0.3);
        iso.push_back(s);
        slope.push_back(f.slope);
        icpt.push_back(f.intercept);
    }
    const NoiseModel m = fit_noise_model(iso, slope, icpt);
    CHECK(std::fabs(m.shot(100) / SHOT100 - 1) < 0.05);
    CHECK(std::fabs(m.read(100) - READ100) < 1.0);
}

void test_merge(bool align) {
    std::mt19937 rng(11);
    const int N = 8;
    std::vector<std::vector<uint16_t>> px;
    for (int i = 0; i < N; ++i) {
        // frames 3 and 5 are shifted by whole quads (raw 6,-4 and -4,2); frame 6 has a moving blob (ghost)
        const int sx = i == 3 ? 6 : i == 5 ? -4 : 0, sy = i == 3 ? -4 : i == 5 ? 2 : 0;
        px.push_back(shoot(rng, 1.0, sx, sy));
    }
    for (int y = 60; y < 90; ++y)
        for (int x = 100; x < 140; ++x) px[6][static_cast<size_t>(y) * W + x] = 900;
    std::vector<RawFrame> fr;
    for (auto& p : px) fr.push_back(view(p, 0.01));
    MergeParams p;
    p.align = align;
    std::vector<float> out;
    MergeStats st;
    CHECK(merge_raw(fr, W, H, WHITE, truth_model(), p, out, nullptr, &st));
    std::vector<float> single(out.size());
    for (size_t k = 0; k < single.size(); ++k) single[k] = static_cast<float>(px[0][k] - BLACK);
    const double e1 = rms_err(single, 16), en = rms_err(out, 16);
    std::printf("  merge align=%d: single %.3f DN, merged %.3f DN, gain %.3f (sqrt(N) %.3f), rejected %.4f, "
                "frame3 (%d,%d) frame5 (%d,%d)\n",
                align, e1, en, e1 / en, std::sqrt(N), st.rejected_fraction, 2 * st.global_dx[3], 2 * st.global_dy[3],
                2 * st.global_dx[5], 2 * st.global_dy[5]);
    CHECK(e1 / en >= 0.9 * std::sqrt(static_cast<double>(N)));
    // frame(x) = scene(x + s), so frame(x - s) matches the reference at x: the offset is -s
    CHECK(2 * st.global_dx[3] == -6 && 2 * st.global_dy[3] == 4);
    CHECK(2 * st.global_dx[5] == 4 && 2 * st.global_dy[5] == -2);
    // the ghost is rejected: the blob region keeps the scene
    double blob = 0;
    for (int y = 64; y < 86; ++y)
        for (int x = 104; x < 136; ++x) blob += out[static_cast<size_t>(y) * W + x] - scene(x, y);
    blob /= 22.0 * 32.0;
    std::printf("  ghost region mean error %.3f DN\n", blob);
    CHECK(std::fabs(blob) < 2.0);  // an unrejected 900 DN ghost would bias it by about 80 DN
    int own = 0;
    for (size_t k = 0; k < st.tile_dx.size(); ++k) {
        const int f = static_cast<int>(k / static_cast<size_t>(st.tiles_x * st.tiles_y));
        if (f == 6) continue;  // the ghost frame's tiles may move
        if (st.tile_dx[k] != st.global_dx[static_cast<size_t>(f)] || st.tile_dy[k] != st.global_dy[static_cast<size_t>(f)])
            ++own;
    }
    std::printf("  tiles off their frame's global offset: %d of %zu\n", own, st.tile_dx.size());
    CHECK(own == 0);  // a rigid scene: no tile may wander on noise (frame 6's ghost tiles may)

    // two unshifted frames of pure noise difference: almost nothing may be rejected (z > 5 sigma is ~1e-6)
    {
        std::vector<RawFrame> two{fr[0], fr[1]};
        std::vector<float> o2;
        MergeStats s2;
        merge_raw(two, W, H, WHITE, truth_model(), p, o2, nullptr, &s2);
        std::printf("  two clean frames: rejected %.5f, mean weight %.5f\n", s2.rejected_fraction, s2.mean_weight);
        CHECK(s2.rejected_fraction < 1e-3);
        CHECK(s2.mean_weight > 0.99);
    }
    // determinism over thread counts
    p.threads = 1;
    std::vector<float> o1;
    merge_raw(fr, W, H, WHITE, truth_model(), p, o1, nullptr, nullptr);
    p.threads = 4;
    std::vector<float> o4;
    merge_raw(fr, W, H, WHITE, truth_model(), p, o4, nullptr, nullptr);
    CHECK(o1.size() == o4.size() && std::memcmp(o1.data(), o4.data(), o1.size() * sizeof(float)) == 0);
}

void test_hdr() {
    std::mt19937 rng(5);
    // middle exposure: scene x 2.5 (bright parts clip), short = /4, long = x4
    const double base = 2.5;
    std::vector<std::vector<uint16_t>> px{shoot(rng, base / 4, 0, 0), shoot(rng, base, 0, 0), shoot(rng, base * 4, 0, 0)};
    std::vector<RawFrame> fr{view(px[0], 0.0025), view(px[1], 0.01), view(px[2], 0.04)};
    MergeParams p;
    p.ref = 1;
    std::vector<float> out;
    std::vector<uint8_t> clip;
    MergeStats st;
    CHECK(merge_raw(fr, W, H, WHITE, truth_model(), p, out, &clip, &st));
    int64_t bad = 0, mid_clipped = 0;
    double err = 0;
    int n = 0;
    for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) {
            const size_t k = static_cast<size_t>(y) * W + x;
            const bool any_unclipped = px[0][k] < WHITE - 2 || px[1][k] < WHITE - 2 || px[2][k] < WHITE - 2;
            if (clip[k] && any_unclipped) ++bad;
            if (px[1][k] >= WHITE - 2) ++mid_clipped;
            if (!clip[k]) {
                err += (out[k] - base * scene(x, y)) / (base * scene(x, y));
                ++n;
            }
        }
    std::printf("  hdr: middle frame clipped %lld samples, merged clipped %lld, bad %lld, mean rel error %.4f\n",
                static_cast<long long>(mid_clipped), static_cast<long long>(st.clipped_out), static_cast<long long>(bad),
                err / n);
    CHECK(mid_clipped > 1000);
    CHECK(bad == 0);
    CHECK(std::fabs(err / n) < 0.003);  // unbiased (the noise itself averages out)
}

}  // namespace

int main(int argc, char** argv) {
    const bool no_align = check::has_flag(argc, argv, "--no-align");
    if (no_align) {
        test_merge(false);
        return check::finish("test_raw --no-align");
    }
    test_dng();
    test_ptc();
    test_merge(true);
    test_hdr();
    return check::finish("test_raw");
}
