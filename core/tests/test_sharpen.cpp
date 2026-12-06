// holoscope: Photo's sharpening (sharpen.hpp) against the Python reference and on synthetic edges.
// --no-sharpen: the edge test skips the sharpening, so its "sharper" check must fail (a negative control).
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <thread>
#include <vector>

#include "holoscope/sharpen.hpp"

using namespace holoscope;

static int fails = 0;
#define CHECK(c, ...)                                     \
    do {                                                  \
        if (!(c)) {                                       \
            std::printf("FAIL %s:%d: ", __FILE__, __LINE__); \
            std::printf(__VA_ARGS__);                     \
            std::printf("\n");                            \
            ++fails;                                      \
        }                                                 \
    } while (0)

static bool near(double a, double b, double tol) { return std::fabs(a - b) <= tol; }

// numbers from python/holoscope/sharpen.py: design_kernel(2.72, 0.2), separable_terms
static void test_matches_python() {
    std::vector<double> k(kSharpenKsize * kSharpenKsize);
    CHECK(design_kernel(2.72, 0.2, k.data()), "design");
    CHECK(near(k[12 * 25 + 12], 0.11365656461982603, 1e-9), "k centre %.12f", k[12 * 25 + 12]);
    CHECK(near(k[12 * 25 + 13], 0.09985028367747187, 1e-9), "k[12,13] %.12f", k[12 * 25 + 13]);
    CHECK(near(k[0], 0.0008779938159546013, 1e-9), "k[0,0] %.12f", k[0]);
    CHECK(near(k[5 * 25 + 9], 0.0013630740367921088, 1e-9), "k[5,9] %.12f", k[5 * 25 + 9]);
    double lam[kSharpenRank], vec[kSharpenRank * kSharpenKsize];
    CHECK(separable_terms(k.data(), lam, vec), "terms");
    const double want[4] = {0.38697874267062765, -0.10972041593559366, 0.034347199423826184, -0.008673269653995496};
    for (int t = 0; t < 4; ++t) CHECK(near(lam[t], want[t], 1e-7), "lambda %d %.12f", t, lam[t]);
    CHECK(near(std::fabs(vec[12]), 0.5450417737445404, 1e-7), "v0 centre %.12f", vec[12]);
    CHECK(near(std::fabs(vec[25 + 12]), 0.08761961459405687, 1e-6), "v1 centre %.12f", vec[25 + 12]);
    double kr = 0, sum = 0;
    for (int t = 0; t < 4; ++t) {
        kr += lam[t] * vec[t * 25 + 12] * vec[t * 25 + 12];
        double s = 0;
        for (int i = 0; i < 25; ++i) s += vec[t * 25 + i];
        sum += lam[t] * s * s;
    }
    CHECK(near(kr, 0.11452332957226041, 1e-7), "rank-4 centre %.12f", kr);
    CHECK(near(sum, 1.0, 1e-12), "rank-4 sum %.15f", sum);
}

static uint32_t lcg(uint32_t& s) { return s = s * 1664525u + 1013904223u; }
static double gauss(uint32_t& s) {  // Box-Muller
    const double u = (lcg(s) + 1.0) / 4294967297.0, v = (lcg(s) + 1.0) / 4294967297.0;
    return std::sqrt(-2 * std::log(u)) * std::cos(6.283185307179586 * v);
}

static void test_spectrum_of_white_noise() {
    const int n = 1024;
    std::vector<float> y(static_cast<size_t>(n) * n);
    uint32_t s = 7;
    for (auto& v : y) v = static_cast<float>(0.01 * gauss(s));
    double p[kSharpenBins];
    CHECK(radial_power(y.data(), n, n, kSharpenCrop, kSharpenBins, p), "radial_power");
    for (int b = 4; b < kSharpenBins; b += 12) CHECK(near(p[b], 1e-4, 0.25e-4), "white noise bin %d %.3e", b, p[b]);
    CHECK(near(noise_from_spectrum(p, kSharpenBins), 1e-4, 0.1e-4), "noise floor %.3e",
          noise_from_spectrum(p, kSharpenBins));
}

// a slanted step blurred by a Gaussian of sigma 2.5 px, plus noise; the sharpened image's 10-90 % rise must shrink
// by a quarter, brightness and the flat areas' noise stay in bounds
static void test_edge(bool sharpen) {
    const int w = 512, h = 512;
    const double sigma = 2.5;
    std::vector<float> rgb(static_cast<size_t>(w) * h * 3);
    uint32_t s = 11;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            const double d = (x - w / 2) * std::cos(0.07) - (y - h / 2) * std::sin(0.07);
            const double v = 0.05 + 0.15 * 0.5 * (1 + std::erf(d / (std::sqrt(2.0) * sigma))) + 0.0015 * gauss(s);
            for (int c = 0; c < 3; ++c) rgb[(static_cast<size_t>(y) * w + x) * 3 + c] = static_cast<float>(v);
        }
    auto rise = [&](const std::vector<float>& im) {  // mean 10-90 % rise along x over the middle rows
        double tot = 0;
        int n = 0;
        for (int y = h / 2 - 64; y < h / 2 + 64; ++y) {
            const float* r = im.data() + static_cast<size_t>(y) * w * 3;
            int x10 = -1, x90 = -1;
            for (int x = 1; x < w; ++x) {
                const double v = r[3 * x + 1];
                if (x10 < 0 && v > 0.05 + 0.1 * 0.15) x10 = x;
                if (x90 < 0 && v > 0.05 + 0.9 * 0.15) x90 = x;
            }
            if (x10 > 0 && x90 > 0) tot += x90 - x10, ++n;
        }
        return n ? tot / n : 1e9;
    };
    auto flat_sd = [&](const std::vector<float>& im) {
        double a = 0, b = 0;
        int n = 0;
        for (int y = 32; y < 160; ++y)
            for (int x = 32; x < 160; ++x) {
                const double v = im[(static_cast<size_t>(y) * w + x) * 3 + 1];
                a += v, b += v * v, ++n;
            }
        return std::sqrt(b / n - (a / n) * (a / n));
    };
    double mean0 = 0;
    for (float v : rgb) mean0 += v;
    const double r0 = rise(rgb), n0 = flat_sd(rgb);
    std::vector<float> y(static_cast<size_t>(w) * h);
    rgb_luma(rgb.data(), w, h, y.data());
    double p[kSharpenBins];
    CHECK(radial_power(y.data(), w, h, 256, kSharpenBins, p), "spectrum");
    const double pn = noise_from_spectrum(p, kSharpenBins);
    const double a = prior_amplitude(p, kSharpenBins, pn, sigma);
    std::vector<double> k(kSharpenKsize * kSharpenKsize);
    double lam[kSharpenRank], vec[kSharpenRank * kSharpenKsize];
    CHECK(a > 0 && design_kernel(sigma, pn / a, k.data()) && separable_terms(k.data(), lam, vec), "filter");
    if (sharpen) CHECK(sharpen_rgb(rgb.data(), w, h, lam, vec, 3), "sharpen");
    double mean1 = 0;
    for (float v : rgb) mean1 += v;
    const double r1 = rise(rgb), n1 = flat_sd(rgb);
    std::printf("edge: rise %.2f -> %.2f px, flat sd %.5f -> %.5f, mean ratio %.6f\n", r0, r1, n0, n1, mean1 / mean0);
    CHECK(r1 < 0.75 * r0, "rise %.2f -> %.2f: not sharper", r0, r1);
    CHECK(near(mean1 / mean0, 1, 1e-3), "brightness changed %.6f", mean1 / mean0);
    CHECK(n1 < 2.0 * n0, "flat noise %.5f -> %.5f", n0, n1);
    // the same result for any thread count
    if (sharpen) {
        std::vector<float> a1(rgb), a2(rgb);
        sharpen_rgb(a1.data(), w, h, lam, vec, 1);
        sharpen_rgb(a2.data(), w, h, lam, vec, 5);
        CHECK(std::memcmp(a1.data(), a2.data(), a1.size() * sizeof(float)) == 0, "thread count changes the result");
    }
}

static void test_demosaic_flat() {
    const int w = 16, h = 12;
    for (int cfa = 0; cfa < 4; ++cfa) {
        std::vector<float> in(w * h);
        static const int kPos[4][4] = {{0, 1, 2, 3}, {1, 0, 3, 2}, {2, 0, 3, 1}, {3, 1, 2, 0}};
        const double gains[4] = {2.0, 1.0, 1.0, 1.6};
        const double lvl[4] = {0.1, 0.2, 0.2, 0.125};  // raw R, G, G, B of a grey that the gains make 0.2
        for (int y = 0; y < h; ++y)
            for (int x = 0; x < w; ++x) {
                const int q = (y & 1) * 2 + (x & 1);
                int c = 0;
                for (int i = 0; i < 4; ++i)
                    if (kPos[cfa][i] == q) c = i;
                in[y * w + x] = static_cast<float>(lvl[c] * 1000);
            }
        std::vector<float> rgb(w * h * 3);
        CHECK(demosaic_mhc(in.data(), w, h, cfa, gains, 1000, rgb.data()), "demosaic");
        for (size_t i = 0; i < rgb.size(); ++i) CHECK(near(rgb[i], 0.2, 1e-6), "cfa %d value %zu = %f", cfa, i, rgb[i]);
    }
}

// rgb_to_srgb8: non-finite values encode to the ends instead of indexing outside the table (issue #78), and the
// table's first build is safe from several threads at once. Runs first, so these really are the first calls.
static void test_srgb8_edges() {
    const float nan = std::numeric_limits<float>::quiet_NaN(), inf = std::numeric_limits<float>::infinity();
    const double id[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    std::vector<std::thread> ts;
    std::vector<uint8_t> outs(8 * 3);
    for (int t = 0; t < 8; ++t)
        ts.emplace_back([&, t] {
            const float px[3] = {0.5f, 0.5f, 0.5f};
            rgb_to_srgb8(px, 1, 1, id, &outs[3 * t], 1);
        });
    for (auto& t : ts) t.join();
    for (int t = 0; t < 8; ++t) CHECK(outs[3 * t] == outs[0] && outs[0] > 100 && outs[0] < 255, "thread %d", t);
    // through the matrix 0 * inf is NaN, so an infinite pixel may come out black; it must come out defined
    const float px[12] = {nan, nan, nan, inf, inf, inf, -inf, -inf, -inf, 0.0f, 1.0f, 2.0f};
    uint8_t out[12] = {7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7};
    CHECK(rgb_to_srgb8(px, 4, 1, id, out, 1), "non-finite");
    CHECK(out[0] == 0 && out[1] == 0 && out[2] == 0, "NaN -> %d %d %d", out[0], out[1], out[2]);
    for (int i = 3; i < 9; ++i) CHECK(out[i] == 0 || out[i] == 255, "inf channel %d -> %d", i, out[i]);
    CHECK(out[9] == 0 && out[10] == 255 && out[11] == 255, "0, 1, 2 -> %d %d %d", out[9], out[10], out[11]);
    const double nan_ccm[9] = {std::nan(""), 0, 0, 0, 1, 0, 0, 0, 1};
    const float grey[3] = {0.5f, 0.5f, 0.5f};
    CHECK(rgb_to_srgb8(grey, 1, 1, nan_ccm, out, 1) && out[0] == 0 && out[1] == outs[1], "NaN in the matrix");
}

// design_kernel without regularisation (c = 0, a noise-free spectrum) and a wide PSF, where H^2 underflows to 0 at
// the grid's corners: a finite kernel, not NaN (issue #78). The Python reference gives the same.
static void test_kernel_underflow() {
    std::vector<double> k(kSharpenKsize * kSharpenKsize);
    CHECK(design_kernel(6.5, 0.0, k.data()), "design(6.5, 0)");
    bool finite = true;
    double s = 0;
    for (double v : k) finite = finite && std::isfinite(v), s += v;
    CHECK(finite && near(s, 1.0, 1e-9), "kernel finite %d, sum %g", finite, s);
    std::vector<double> pobs(kSharpenBins, 1.0);
    CHECK(std::isfinite(prior_amplitude(pobs.data(), kSharpenBins, 0.5, 120.0)), "prior_amplitude(sigma 120) finite");
}

static void test_demosaic_null_gains() {
    std::vector<float> in(16, 1.0f), rgb(48);
    CHECK(!demosaic_mhc(in.data(), 4, 4, 0, nullptr, 1000, rgb.data()), "null gains rejected");
}

int main(int argc, char** argv) {
    const bool no_sharpen = argc > 1 && std::strcmp(argv[1], "--no-sharpen") == 0;
    if (no_sharpen) {
        test_edge(false);
    } else {
        test_srgb8_edges();
        test_kernel_underflow();
        test_demosaic_null_gains();
        test_matches_python();
        test_spectrum_of_white_noise();
        test_demosaic_flat();
        test_edge(true);
    }
    if (fails) {
        std::printf("%d failures\n", fails);
        return 1;
    }
    std::printf("ok\n");
    return 0;
}
