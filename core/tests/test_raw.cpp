// Tests of the capture engine's raw path: DNG layout, photon-transfer fit, burst alignment, denoise and HDR merge,
// thread-count determinism. Negative control (--no-align): a shifted burst merged without alignment must fail.
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <limits>
#include <random>
#include <vector>

#include "check.hpp"
#include "holoscope/dng.hpp"
#include "holoscope/parallel.hpp"
#include "holoscope/raw_merge.hpp"
#include "holoscope/raw_merge_plan.hpp"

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
    // Black/white levels must be finite 16-bit levels, and the strip must fit its 32-bit tag (CO-7).
    {
        const double nan = std::numeric_limits<double>::quiet_NaN();
        std::vector<uint8_t> out;
        DngMeta bad = m;
        bad.black[0] = nan;
        CHECK(!dng_encode(px.data(), 16, bad, out));
        bad = m;
        bad.white = nan;
        CHECK(!dng_encode(px.data(), 16, bad, out));
        bad = m;
        bad.white = 1e9;
        CHECK(!dng_encode(px.data(), 16, bad, out));
        // Oversized dimensions: the strip (50000 x 50000 x 2 = 5e9 bytes) wraps a uint32_t, so the encode is
        // refused before any pixel is read (a 4-sample buffer suffices to prove it).
        bad = m;
        bad.width = 50000;
        bad.height = 50000;
        std::vector<uint16_t> tiny(4, 100);
        CHECK(!dng_encode(tiny.data(), 50000, bad, out));
    }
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

// Issue #80: the merge's integer arithmetic past 2^64. Each case wrapped on the old code; the expected values are
// worked out independently (the true weight from doubles, the true sample from the inputs).
void test_overflow() {
    // (1) The issue's bracket: a black reference and a -6 EV frame of 29127 DN (29128 on one quad), white 65535. The
    // frame is an outlier everywhere: weight 0, output the reference's 0. 16 S^2 wrapped to 0 and gave weight 1.
    {
        const int w = 32, h = 32;
        std::vector<uint16_t> f0(w * h, 0), f1(w * h, 29127);
        for (int y = 16; y < 18; ++y)
            for (int x = 16; x < 18; ++x) f1[y * w + x] = 29128;
        std::vector<RawFrame> fr(2);
        fr[0].data = f0.data(), fr[0].stride = w, fr[0].exposure_s = 0.064, fr[0].iso = 100;
        fr[1].data = f1.data(), fr[1].stride = w, fr[1].exposure_s = 0.001, fr[1].iso = 100;
        NoiseModel nm;
        nm.shot_per_iso = 0.01, nm.read_per_iso2 = 0, nm.read_floor = 1.0;
        MergeParams p;
        p.align = false;
        std::vector<float> out;
        MergeStats st;
        CHECK(merge_raw(fr, w, h, 65535, nm, p, out, nullptr, &st));
        std::printf("  overflow (1): mean weight %.6f, out(16,16) %.2f\n", st.mean_weight, out[16 * w + 16]);
        CHECK(st.mean_weight == 0.0);
        CHECK(out[16 * w + 16] == 0.0f);
    }
    // (2) The issue's sample wrap: black 1025, a reference clipped at (16, 16) and a -6 EV frame of 0 DN there. The
    // only usable sample is 1025 DN below black at gain 1/64: -65600 DN. A fixed bias of 2^20 wrapped.
    {
        const int w = 32, h = 32;
        std::vector<uint16_t> f0(w * h, 1025), f1(w * h, 0);
        f0[16 * w + 16] = 16383;
        std::vector<RawFrame> fr(2);
        fr[0].data = f0.data(), fr[0].stride = w, fr[0].exposure_s = 0.064, fr[0].iso = 100;
        fr[1].data = f1.data(), fr[1].stride = w, fr[1].exposure_s = 0.001, fr[1].iso = 100;
        for (auto& f : fr)
            for (float& b : f.black) b = 1025;
        NoiseModel nm;
        nm.shot_per_iso = 1e4, nm.read_per_iso2 = 1e6, nm.read_floor = 1e10;
        MergeParams p;
        p.align = false;
        std::vector<float> out;
        CHECK(merge_raw(fr, w, h, 16383, nm, p, out, nullptr, nullptr));
        std::printf("  overflow (2): out(16,16) %.2f\n", out[16 * w + 16]);
        CHECK(out[16 * w + 16] == -65600.0f);
    }
    // A plan to call the stages on hand-made grey planes: 48 x 48 quads, 3 x 3 tiles of 16.
    const int w = 96, h = 96;
    std::vector<uint16_t> zero(w * h, 0);
    std::vector<RawFrame> fr(2);
    for (auto& f : fr) f.data = zero.data(), f.stride = w, f.exposure_s = 0.01, f.iso = 100;
    MergeParams p;
    mq::Plan pl;
    CHECK(mq::make_plan(fr, w, h, 65535, truth_model(), p, &pl));
    const size_t nq = static_cast<size_t>(pl.W0) * pl.H0, ntile = static_cast<size_t>(pl.tx_n) * pl.ty_n;
    const std::vector<uint8_t> C(nq, 0);
    std::vector<int32_t> tdx(ntile, 0), tdy(ntile, 0), Wt;
    // (3) A corner quad (4 neighbours) with S = 2^30 against a small V16: weight 0. 16 S^2 = 2^64 wrapped to 0.
    {
        const std::vector<int32_t> Gr(nq, 0), Gi(nq, 1 << 28);
        mq::weights(pl, Gr, C, Gi, C, 1, tdx.data(), tdy.data(), Wt, 1);
        int64_t nonzero = 0;
        for (int32_t v : Wt) nonzero += v != 0;
        std::printf("  overflow (3): corner weight %d, nonzero weights %lld\n", Wt[0], static_cast<long long>(nonzero));
        CHECK(nonzero == 0);
    }
    // (4) An inner quad in the graded range with 2^18 S^2 past 2^64 (S = 9 x 982528, the GPU envelope's scale): the
    // weight 640 - floor(512 |S| / sqrt(n V16)), within 1 of the value from doubles.
    {
        const std::vector<int32_t> Gr(nq, 64000), Gi(nq, 1046528);
        mq::Plan q = pl;
        const double S = 9.0 * (1046528 - 64000);
        q.A16[1] = 0;
        q.B16[1] = std::llround(S * S / 9.0 / 64000.0);  // n V16 = S^2: z = 4, weight 128
        mq::weights(q, Gr, C, Gi, C, 1, tdx.data(), tdy.data(), Wt, 1);
        const double v16 = static_cast<double>(q.B16[1]) * 64000.0;
        const double want = 640 - std::floor(512.0 * S / std::sqrt(9.0 * v16));
        const int32_t got = Wt[static_cast<size_t>(24) * pl.W0 + 24];
        std::printf("  overflow (4): inner weight %d, from doubles %.0f\n", got, want);
        CHECK(std::fabs(got - want) <= 1.0);
    }
    // (5) Tile alignment with sg - best = 2^30 (stripes one quad wide, the frame shifted by one quad): the tile must
    // move. 16 (sg - best)^2 = 2^64 wrapped to 0 and kept the wrong offset.
    {
        std::vector<int32_t> Gr(nq), Gi(nq);
        for (int y = 0; y < pl.H0; ++y)
            for (int x = 0; x < pl.W0; ++x) {
                Gr[static_cast<size_t>(y) * pl.W0 + x] = (x & 1) ? (1 << 22) : 0;
                Gi[static_cast<size_t>(y) * pl.W0 + x] = (x & 1) ? 0 : (1 << 22);
            }
        mq::Plan q = pl;
        q.Ca[1] = 1, q.Cb[1] = 1;
        mq::tile_offsets(q, Gr, C, Gi, 1, {0, 0}, tdx.data(), tdy.data(), 1);
        std::printf("  overflow (5): middle tile offset (%d, %d)\n", tdx[4], tdy[4]);
        CHECK(std::abs(tdx[4]) == 1 && tdy[4] == 0);
    }
    // (6) The same stripes at 2^21 (16 d^2 = 2^62) against Cb Lsum = 2^36 x 2^28 = 2^64: the noise explains the
    // improvement, so the tile must stay. The 64-bit right side wrapped to 0 and moved it.
    {
        std::vector<int32_t> Gr(nq), Gi(nq);
        for (int y = 0; y < pl.H0; ++y)
            for (int x = 0; x < pl.W0; ++x) {
                Gr[static_cast<size_t>(y) * pl.W0 + x] = (x & 1) ? (1 << 21) : 0;
                Gi[static_cast<size_t>(y) * pl.W0 + x] = (x & 1) ? 0 : (1 << 21);
            }
        mq::Plan q = pl;
        q.Ca[1] = 0, q.Cb[1] = int64_t(1) << 36;
        std::fill(tdx.begin(), tdx.end(), 0);
        std::fill(tdy.begin(), tdy.end(), 0);
        mq::tile_offsets(q, Gr, C, Gi, 1, {0, 0}, tdx.data(), tdy.data(), 1);
        std::printf("  overflow (6): middle tile offset (%d, %d)\n", tdx[4], tdy[4]);
        CHECK(tdx[4] == 0 && tdy[4] == 0);
    }
    // Non-finite exposure/black levels are refused by the plan (CO-8): they reach std::llround, which is UB.
    {
        const double nan = std::numeric_limits<double>::quiet_NaN();
        const double inf = std::numeric_limits<double>::infinity();
        mq::Plan q;
        std::vector<RawFrame> bad = fr;
        bad[1].exposure_s = nan;
        CHECK(!mq::make_plan(bad, w, h, 65535, truth_model(), p, &q));
        bad = fr;
        bad[1].exposure_s = inf;
        CHECK(!mq::make_plan(bad, w, h, 65535, truth_model(), p, &q));
        bad = fr;
        bad[1].black[0] = static_cast<float>(nan);
        CHECK(!mq::make_plan(bad, w, h, 65535, truth_model(), p, &q));
        CHECK(mq::make_plan(fr, w, h, 65535, truth_model(), p, &q));  // a valid plan is still accepted
    }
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
    test_overflow();
    return check::finish("test_raw");
}
