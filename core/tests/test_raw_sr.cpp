// Tests of the classical multi-frame super-resolution (raw_sr.hpp) on synthetic Bayer bursts with known motion.
// --still feeds a burst without motion to the checks that expect resolution gain: it must fail (negative control).
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#include "check.hpp"
#include "holoscope/raw_sr.hpp"

using namespace holoscope;

namespace {

constexpr int W = 384, H = 288, WHITE = 1023;
constexpr double BLACK = 64, FULL = 700, PSF = 0.35;
constexpr double kPi = 3.14159265358979323846;

struct Rng {
    uint64_t s;
    double uniform() {
        s = s * 6364136223846793005ULL + 1442695040888963407ULL;
        return ((s >> 11) + 0.5) / 9007199254740992.0;
    }
    double normal() { return std::sqrt(-2 * std::log(uniform())) * std::cos(2 * kPi * uniform()); }
};

struct Wave {
    double fx, fy, ph, a;
};

std::vector<Wave> waves() {
    Rng r{12345};
    std::vector<Wave> w;
    for (int k = 0; k < 48; ++k) {
        const double f = std::exp(std::log(0.02) + (std::log(0.9) - std::log(0.02)) * r.uniform());
        const double t = 2 * kPi * r.uniform();
        w.push_back({f * std::cos(t), f * std::sin(t), 2 * kPi * r.uniform(), 0.1 * (0.3 + 0.7 * r.uniform())});
    }
    return w;
}

inline double sinc(double x) { return std::fabs(x) < 1e-12 ? 1.0 : std::sin(kPi * x) / (kPi * x); }

// Reflectance seen by a pixel centred at (x, y) of a sensor translated by (tx, ty): optics PSF and pixel area applied
// analytically per sinusoid; `area` 1 for a sensor pixel, 0 for a point sample (the truth).
double scene(const std::vector<Wave>& ws, double x, double y, double tx, double ty, double area) {
    double v = 0.5;
    for (const Wave& w : ws) {
        const double g = w.a * std::exp(-2 * kPi * kPi * PSF * PSF * (w.fx * w.fx + w.fy * w.fy)) *
                         (area > 0 ? sinc(w.fx * area) * sinc(w.fy * area) : 1.0);
        v += g * std::cos(2 * kPi * (w.fx * (x + tx) + w.fy * (y + ty)) + w.ph);
    }
    return v;
}

// One RGGB frame (grey scene, so every colour sees the same reflectance).
std::vector<uint16_t> frame(const std::vector<Wave>& ws, double tx, double ty, Rng& rng) {
    std::vector<uint16_t> px(static_cast<size_t>(W) * H);
    for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) {
            const double s = FULL * scene(ws, x, y, tx, ty, 1.0);
            const double var = 0.5 * s + 2.0;
            const double v = std::round(s + std::sqrt(var) * rng.normal() + BLACK);
            px[static_cast<size_t>(y) * W + x] = static_cast<uint16_t>(std::fmin(WHITE, std::fmax(0, v)));
        }
    return px;
}

struct Burst {
    std::vector<std::vector<uint16_t>> px;
    std::vector<double> tx, ty;
    std::vector<RawFrame> frames() const {
        std::vector<RawFrame> f(px.size());
        for (size_t i = 0; i < px.size(); ++i) {
            f[i].data = px[i].data();
            f[i].stride = W;
            for (float& b : f[i].black) b = static_cast<float>(BLACK);
            f[i].exposure_s = 0.01;
            f[i].iso = 100;
        }
        return f;
    }
};

Burst make(bool still, uint64_t seed) {
    const std::vector<Wave> ws = waves();
    const double sx[8] = {0, 1.31, -0.62, 2.27, -1.83, 0.48, -2.71, 1.05};
    const double sy[8] = {0, -0.74, 1.49, 0.28, -2.36, 2.09, -0.43, -1.62};
    Rng rng{seed};
    Burst b;
    for (int i = 0; i < 8; ++i) {
        b.tx.push_back(still ? 0 : sx[i]);
        b.ty.push_back(still ? 0 : sy[i]);
        b.px.push_back(frame(ws, b.tx.back(), b.ty.back(), rng));
    }
    return b;
}

NoiseModel model() {
    NoiseModel m;  // var = 0.5 x + 2 at ISO 100
    m.shot_per_iso = 0.005;
    m.read_per_iso2 = 0;
    m.read_floor = 2;
    return m;
}

// Green channel RMS error against the point-sampled truth over the interior of the 2x grid.
double green_rmse(const std::vector<float>& rgb) {
    const std::vector<Wave> ws = waves();
    double s = 0;
    int n = 0;
    for (int Y = 64; Y < 2 * H - 64; Y += 3)
        for (int X = 64; X < 2 * W - 64; X += 3) {
            const double xr = (X + 0.5) / 2 - 0.5, yr = (Y + 0.5) / 2 - 0.5;
            const double t = FULL * scene(ws, xr, yr, 0, 0, 0);
            const double e = rgb[(static_cast<size_t>(Y) * 2 * W + X) * 3 + 1] - t;
            s += e * e;
            ++n;
        }
    return std::sqrt(s / n);
}

}  // namespace

int main(int argc, char** argv) {
    const bool negative = check::has_flag(argc, argv, "--still");
    const NoiseModel nm = model();

    // 1. a burst with sub-pixel motion: measured maps, "gain", closer to the truth than one frame
    {
        const Burst b = make(negative, 7);
        SrParams p;
        std::vector<float> sr, base;
        SrStats st;
        CHECK(super_res(b.frames(), W, H, WHITE, 0, nm, p, sr, &base, &st));
        CHECK(st.out_w == 2 * W && st.out_h == 2 * H);
        CHECK(st.verdict == "gain");
        for (size_t i = 1; i < st.frames.size(); ++i) {
            // frame raw position of the reference's centre: the sensor moved by +t, so the scene moved by -t
            const double cx = W / 2.0, cy = H / 2.0;
            const double* A = st.frames[i].A;
            const double ex = A[0] * cx + A[1] * cy + A[2] - (cx - b.tx[i]);
            const double ey = A[3] * cx + A[4] * cy + A[5] - (cy - b.ty[i]);
            if (!(std::sqrt(ex * ex + ey * ey) < 0.1))
                std::printf("  frame %zu: map error %.3f %.3f (%s, %d tiles)\n", i, ex, ey,
                            st.frames[i].model.c_str(), st.frames[i].tiles_used);
            CHECK(std::sqrt(ex * ex + ey * ey) < 0.1);
            CHECK(st.frames[i].mean_weight > 0.8);
        }
        const double e_sr = green_rmse(sr), e_base = green_rmse(base);
        std::printf("  moving burst: verdict %s, gain fraction %.2f, green RMSE %.2f DN (one frame %.2f)\n",
                    st.verdict.c_str(), st.gain_fraction, e_sr, e_base);
        CHECK(e_sr < 0.8 * e_base);

        // determinism: one thread and four give the same bits
        SrParams p1 = p, p4 = p;
        p1.threads = 1;
        p4.threads = 4;
        std::vector<float> a, c;
        CHECK(super_res(b.frames(), W, H, WHITE, 0, nm, p1, a, nullptr, nullptr));
        CHECK(super_res(b.frames(), W, H, WHITE, 0, nm, p4, c, nullptr, nullptr));
        CHECK(a.size() == c.size() && std::memcmp(a.data(), c.data(), a.size() * sizeof(float)) == 0);
    }
    if (negative) return check::finish("test_raw_sr --still");

    // 2. the same scene without motion: honest "no_gain"
    {
        const Burst b = make(true, 11);
        std::vector<float> sr;
        SrStats st;
        CHECK(super_res(b.frames(), W, H, WHITE, 0, nm, SrParams(), sr, nullptr, &st));
        std::printf("  still burst: verdict %s, gain fraction %.2f\n", st.verdict.c_str(), st.gain_fraction);
        CHECK(st.verdict == "no_gain");
        for (size_t i = 1; i < st.frames.size(); ++i) CHECK(std::fabs(st.frames[i].A[2]) < 0.05);
    }

    // 3. arguments
    {
        const Burst b = make(true, 3);
        std::vector<float> sr;
        CHECK(!super_res(b.frames(), W - 1, H, WHITE, 0, nm, SrParams(), sr, nullptr, nullptr));
        CHECK(!super_res(b.frames(), W, H, WHITE, 7, nm, SrParams(), sr, nullptr, nullptr));
        SrParams bad;
        bad.ref = 8;
        CHECK(!super_res(b.frames(), W, H, WHITE, 0, nm, bad, sr, nullptr, nullptr));
        CHECK(cfa_colour(0, 0) == 0 && cfa_colour(0, 3) == 2 && cfa_colour(3, 0) == 2 && cfa_colour(1, 1) == 0);
    }
    return check::finish("test_raw_sr");
}
