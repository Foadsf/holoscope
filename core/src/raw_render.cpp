// holoscope: half-resolution sRGB rendering of a linear CFA image (raw_render.hpp).
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/raw_render.hpp"

#include <algorithm>
#include <cmath>

#include "holoscope/parallel.hpp"

namespace holoscope {

double raw_tone(double x, double compress) {
    if (!(x > 0)) return 0;
    if (!(compress > 1)) return x;
    const double l2 = compress * compress;
    return x * (1 + x / l2) / (1 + x);
}

uint8_t srgb8(double v) {
    if (!(v > 0)) return 0;
    if (v >= 1) return 255;
    const double e = v <= 0.0031308 ? 12.92 * v : 1.055 * std::pow(v, 1 / 2.4) - 0.055;
    return static_cast<uint8_t>(std::floor(e * 255 + 0.5));
}

bool render_cfa_rgb8(const float* in, int w, int h, const RawRender& p, uint8_t* out, int threads) {
    if (!in || !out || w < 2 || h < 2 || (w & 1) || (h & 1) || p.cfa < 0 || p.cfa > 3 || !(p.white > 0)) return false;
    // quad positions (row-major 0..3) of R, G even row, G odd row, B for each layout
    static const int kPos[4][4] = {
        {0, 1, 2, 3},  // RGGB: R(0,0) G(0,1) G(1,0) B(1,1)
        {1, 0, 3, 2},  // GRBG: G(0,0) R(0,1) B(1,0) G(1,1)
        {2, 0, 3, 1},  // GBRG: G(0,0) B(0,1) R(1,0) G(1,1)
        {3, 1, 2, 0},  // BGGR: B(0,0) G(0,1) G(1,0) R(1,1)
    };
    const int* pos = kPos[p.cfa];
    const int ow = w / 2, oh = h / 2;
    const double inv = 1.0 / p.white;
    const double g0 = p.gains[0] * inv, g1 = p.gains[1] * inv, g2 = p.gains[2] * inv, g3 = p.gains[3] * inv;
    const double* m = p.ccm;
    const double compress = p.compress;
    parallel_rows(oh, 64, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            const float* r0 = in + static_cast<size_t>(2 * y) * w;
            const float* r1 = r0 + w;
            uint8_t* o = out + static_cast<size_t>(y) * ow * 3;
            for (int x = 0; x < ow; ++x) {
                const double q[4] = {r0[2 * x], r0[2 * x + 1], r1[2 * x], r1[2 * x + 1]};
                const double cr = q[pos[0]] * g0, cg = 0.5 * (q[pos[1]] * g1 + q[pos[2]] * g2), cb = q[pos[3]] * g3;
                double sr = m[0] * cr + m[1] * cg + m[2] * cb;
                double sg = m[3] * cr + m[4] * cg + m[5] * cb;
                double sb = m[6] * cr + m[7] * cg + m[8] * cb;
                if (compress > 1) {
                    const double yl = 0.2126 * sr + 0.7152 * sg + 0.0722 * sb;
                    const double k = yl > 0 ? raw_tone(yl, compress) / yl : 0;
                    sr *= k;
                    sg *= k;
                    sb *= k;
                }
                o[3 * x] = srgb8(sr);
                o[3 * x + 1] = srgb8(sg);
                o[3 * x + 2] = srgb8(sb);
            }
        }
    });
    return true;
}

}  // namespace holoscope
