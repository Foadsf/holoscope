// Tests of the RAW preview rendering (raw_render.hpp): CFA layouts, white balance, colour matrix, tone curve, sRGB
// encoding, argument checks and thread-count determinism. --wrong-cfa renders every layout as RGGB and must fail.
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <random>
#include <vector>

#include "check.hpp"
#include "holoscope/raw_render.hpp"

using namespace holoscope;

namespace {

// A w x h CFA image whose every quad holds camera R, G even row, G odd row, B in the places of layout cfa.
std::vector<float> quads(int w, int h, int cfa, double r, double ge, double go, double b) {
    static const int kPos[4][4] = {{0, 1, 2, 3}, {1, 0, 3, 2}, {2, 0, 3, 1}, {3, 1, 2, 0}};
    std::vector<float> v(static_cast<size_t>(w) * h);
    double q[4];
    q[kPos[cfa][0]] = r;
    q[kPos[cfa][1]] = ge;
    q[kPos[cfa][2]] = go;
    q[kPos[cfa][3]] = b;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) v[static_cast<size_t>(y) * w + x] = static_cast<float>(q[(y & 1) * 2 + (x & 1)]);
    return v;
}

double unsrgb(uint8_t c) {
    const double e = c / 255.0;
    return e <= 0.04045 ? e / 12.92 : std::pow((e + 0.055) / 1.055, 2.4);
}

}  // namespace

int main(int argc, char** argv) {
    const bool wrong_cfa = check::has_flag(argc, argv, "--wrong-cfa");

    // sRGB encoding at known points
    CHECK(srgb8(0) == 0);
    CHECK(srgb8(-1) == 0);
    CHECK(srgb8(1) == 255);
    CHECK(srgb8(2) == 255);
    CHECK(srgb8(0.5) == 188);
    CHECK(srgb8(0.0031308) == 10);

    // White balance: camera (R, G, B) = (0.25, 0.5, 1/3) x white with gains (2, 1, 1, 1.5) is grey 0.5 in every
    // layout; the G average takes both greens.
    const int w = 8, h = 6;
    const double white = 1000;
    for (int cfa = 0; cfa < 4; ++cfa) {
        RawRender p;
        p.cfa = wrong_cfa ? 0 : cfa;
        p.gains[0] = 2;
        p.gains[1] = 1;
        p.gains[2] = 1;
        p.gains[3] = 1.5;
        p.white = white;
        std::vector<float> in = quads(w, h, cfa, 250, 400, 600, 1000.0 / 3);
        std::vector<uint8_t> out(static_cast<size_t>(w / 2) * (h / 2) * 3);
        CHECK(render_cfa_rgb8(in.data(), w, h, p, out.data()));
        int bad = 0;
        for (uint8_t c : out) bad += c != 188;
        if (bad) std::printf("  cfa %d: %d samples not grey 188 (first %d %d %d)\n", cfa, bad, out[0], out[1], out[2]);
        CHECK(bad == 0);
    }

    // The colour matrix: a red-blue swap
    {
        RawRender p;
        p.white = 1;
        const double sw[9] = {0, 0, 1, 0, 1, 0, 1, 0, 0};
        for (int k = 0; k < 9; ++k) p.ccm[k] = sw[k];
        std::vector<float> in = quads(2, 2, 0, 0.2, 0.5, 0.5, 0.8);
        uint8_t o[3];
        CHECK(render_cfa_rgb8(in.data(), 2, 2, p, o));
        CHECK(o[0] == srgb8(0.8) && o[1] == srgb8(0.5) && o[2] == srgb8(0.2));
    }

    // Tone: without compression values above white clip; with compression L, L x white is white, white itself is
    // (1 + 1/L^2)/2, mid grey moves by less than 15 %, the curve rises, and hue holds below clipping.
    CHECK(raw_tone(2, 0) == 2);
    CHECK(std::fabs(raw_tone(4, 4) - 1) < 1e-12);
    CHECK(std::fabs(raw_tone(1, 4) - 0.53125) < 1e-12);
    CHECK(std::fabs(raw_tone(0.18, 4) / 0.18 - 1) < 0.15);
    {
        double prev = 0;
        bool rising = true;
        for (int i = 1; i <= 400; ++i) {
            const double t = raw_tone(i / 100.0, 4);
            rising = rising && t > prev;
            prev = t;
        }
        CHECK(rising);
        RawRender p;
        p.white = 1;
        std::vector<float> in = quads(2, 2, 0, 2, 2, 2, 2);
        uint8_t o[3];
        CHECK(render_cfa_rgb8(in.data(), 2, 2, p, o));
        CHECK(o[0] == 255 && o[1] == 255 && o[2] == 255);
        p.compress = 4;
        in = quads(2, 2, 0, 4, 4, 4, 4);
        CHECK(render_cfa_rgb8(in.data(), 2, 2, p, o));
        CHECK(o[0] == 255 && o[1] == 255 && o[2] == 255);
        in = quads(2, 2, 0, 1, 1, 1, 1);
        CHECK(render_cfa_rgb8(in.data(), 2, 2, p, o));
        CHECK(o[0] == srgb8(0.53125) && o[1] == o[0] && o[2] == o[0]);
        // R:G:B = 2:1:0.5 with luminance 1: compressed but not clipped, ratios kept to the 8-bit step
        const double s = 1 / (0.2126 * 2 + 0.7152 + 0.0722 * 0.5);
        in = quads(2, 2, 0, 2 * s, s, s, 0.5 * s);
        CHECK(render_cfa_rgb8(in.data(), 2, 2, p, o));
        CHECK(o[0] < 255);
        const double rg = unsrgb(o[0]) / unsrgb(o[1]), bg = unsrgb(o[2]) / unsrgb(o[1]);
        CHECK(std::fabs(rg / 2 - 1) < 0.02 && std::fabs(bg / 0.5 - 1) < 0.03);
    }

    // Arguments
    {
        RawRender p;
        std::vector<float> in(16, 0.5f);
        uint8_t o[64];
        CHECK(!render_cfa_rgb8(in.data(), 3, 4, p, o));
        CHECK(!render_cfa_rgb8(in.data(), 4, 3, p, o));
        CHECK(!render_cfa_rgb8(nullptr, 4, 4, p, o));
        p.cfa = 4;
        CHECK(!render_cfa_rgb8(in.data(), 4, 4, p, o));
        p.cfa = 0;
        p.white = 0;
        CHECK(!render_cfa_rgb8(in.data(), 4, 4, p, o));
    }

    // Any thread count gives the same bytes
    {
        const int W = 640, H = 482;
        std::mt19937 rng(7);
        std::uniform_real_distribution<float> u(0, 3000);
        std::vector<float> in(static_cast<size_t>(W) * H);
        for (float& v : in) v = u(rng);
        RawRender p;
        p.cfa = 1;
        p.gains[0] = 1.9;
        p.gains[3] = 1.6;
        const double m[9] = {1.6, -0.4, -0.2, -0.3, 1.5, -0.2, 0.0, -0.6, 1.6};
        for (int k = 0; k < 9; ++k) p.ccm[k] = m[k];
        p.white = 1000;
        p.compress = 3;
        std::vector<uint8_t> a(static_cast<size_t>(W / 2) * (H / 2) * 3), b(a.size());
        CHECK(render_cfa_rgb8(in.data(), W, H, p, a.data(), 1));
        CHECK(render_cfa_rgb8(in.data(), W, H, p, b.data(), 4));
        CHECK(a == b);
    }
    return check::finish("test_raw_render");
}
