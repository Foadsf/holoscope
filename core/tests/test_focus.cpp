// Focus measures: hand-computed values, sharp beats blurred, and bit-identical results for 1, 2, 3, 4 and 8 threads
// (G-DET-1). --swap feeds the blurred image as the sharp one: the ordering check must then fail.
// SPDX-License-Identifier: Apache-2.0
#include <cstdint>
#include <vector>

#include "check.hpp"
#include "holoscope/focus.hpp"

using namespace holoscope;

static std::vector<uint8_t> texture(int w, int h, unsigned seed) {
    std::vector<uint8_t> v(static_cast<size_t>(w) * h);
    unsigned s = seed;
    for (auto& p : v) {
        s = s * 1664525u + 1013904223u;
        p = static_cast<uint8_t>(s >> 24);
    }
    return v;
}

static std::vector<uint8_t> box_blur(const std::vector<uint8_t>& in, int w, int h) {
    std::vector<uint8_t> out(in.size());
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            int s = 0, n = 0;
            for (int dy = -2; dy <= 2; ++dy)
                for (int dx = -2; dx <= 2; ++dx) {
                    const int xx = x + dx, yy = y + dy;
                    if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
                    s += in[static_cast<size_t>(yy) * w + xx];
                    ++n;
                }
            out[static_cast<size_t>(y) * w + x] = static_cast<uint8_t>(s / n);
        }
    return out;
}

int main(int argc, char** argv) {
    const bool swap = check::has_flag(argc, argv, "--swap");

    // 3x3 with a bright centre: ML(centre) = |2*90-10-10| + |2*90-10-10| = 320; corner (0,0): replicated edges.
    const uint8_t tiny[9] = {10, 10, 10, 10, 90, 10, 10, 10, 10};
    int32_t ml[9];
    modified_laplacian(tiny, 3, 3, 3, ml, 1);
    CHECK(ml[4] == 320);
    CHECK(ml[0] == 0);   // |20-10-10| + |20-10-10|
    CHECK(ml[1] == 80);  // row: |20-10-10| = 0; column: |2*10 - 10 - 90| = 80

    const int w = 157, h = 93;  // odd sizes exercise partial bands
    auto sharp = texture(w, h, 7);
    auto blur = box_blur(sharp, w, h);
    if (swap) std::swap(sharp, blur);
    const double fs = focus_score(sharp.data(), w, h, w, 0, 0, w, h);
    const double fb = focus_score(blur.data(), w, h, w, 0, 0, w, h);
    CHECK(fs > 3.0 * fb);

    std::vector<int32_t> ref(static_cast<size_t>(w) * h), got(ref.size());
    std::vector<int64_t> sref(ref.size()), sgot(ref.size());
    modified_laplacian(sharp.data(), w, h, w, ref.data(), 1);
    sum_modified_laplacian(ref.data(), w, h, 3, sref.data(), 1);
    for (int t : {2, 3, 4, 8}) {
        modified_laplacian(sharp.data(), w, h, w, got.data(), t);
        sum_modified_laplacian(got.data(), w, h, 3, sgot.data(), t);
        CHECK(got == ref);
        CHECK(sgot == sref);
    }
    // Box sum against a direct sum at one interior and one corner pixel.
    auto direct = [&](int x, int y) {
        int64_t s = 0;
        for (int dy = -3; dy <= 3; ++dy)
            for (int dx = -3; dx <= 3; ++dx) {
                int xx = x + dx < 0 ? 0 : (x + dx >= w ? w - 1 : x + dx);
                int yy = y + dy < 0 ? 0 : (y + dy >= h ? h - 1 : y + dy);
                s += ref[static_cast<size_t>(yy) * w + xx];
            }
        return s;
    };
    CHECK(sref[static_cast<size_t>(40) * w + 50] == direct(50, 40));
    CHECK(sref[0] == direct(0, 0));
    return check::finish("test_focus");
}
