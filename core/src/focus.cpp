// SPDX-License-Identifier: Apache-2.0
#include "holoscope/focus.hpp"

#include <algorithm>
#include <cstdlib>
#include <vector>

#include "holoscope/parallel.hpp"

namespace holoscope {

namespace {
inline int32_t ml_at(const uint8_t* img, int w, int h, int stride, int x, int y) {
    const int xl = x > 0 ? x - 1 : 0, xr = x < w - 1 ? x + 1 : w - 1;
    const int yu = y > 0 ? y - 1 : 0, yd = y < h - 1 ? y + 1 : h - 1;
    const uint8_t* r = img + static_cast<size_t>(y) * stride;
    const int c2 = 2 * r[x];
    return std::abs(c2 - r[xl] - r[xr]) +
           std::abs(c2 - img[static_cast<size_t>(yu) * stride + x] - img[static_cast<size_t>(yd) * stride + x]);
}
}  // namespace

void modified_laplacian(const uint8_t* img, int w, int h, int stride, int32_t* out, int threads) {
    if (!img || !out || w <= 0 || h <= 0) return;
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y)
            for (int x = 0; x < w; ++x) out[static_cast<size_t>(y) * w + x] = ml_at(img, w, h, stride, x, y);
    });
}

void sum_modified_laplacian(const int32_t* ml, int w, int h, int r, int64_t* out, int threads) {
    if (!ml || !out || w <= 0 || h <= 0) return;
    r = std::max(0, r);
    // Separable box sum: rows into a temporary, then columns. Both passes are exact integer sums.
    std::vector<int64_t> tmp(static_cast<size_t>(w) * h);
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y) {
            const int32_t* row = ml + static_cast<size_t>(y) * w;
            int64_t* t = tmp.data() + static_cast<size_t>(y) * w;
            for (int x = 0; x < w; ++x) {
                int64_t s = 0;
                for (int k = -r; k <= r; ++k) s += row[std::min(w - 1, std::max(0, x + k))];
                t[x] = s;
            }
        }
    });
    parallel_rows(h, 64, threads, [&](int y0, int y1) {
        for (int y = y0; y < y1; ++y)
            for (int x = 0; x < w; ++x) {
                int64_t s = 0;
                for (int k = -r; k <= r; ++k) s += tmp[static_cast<size_t>(std::min(h - 1, std::max(0, y + k))) * w + x];
                out[static_cast<size_t>(y) * w + x] = s;
            }
    });
}

double focus_score(const uint8_t* img, int w, int h, int stride, int x0, int y0, int x1, int y1) {
    x0 = std::max(0, x0);
    y0 = std::max(0, y0);
    x1 = std::min(w, x1);
    y1 = std::min(h, y1);
    if (!img || x1 <= x0 || y1 <= y0) return 0.0;
    int64_t s = 0;
    for (int y = y0; y < y1; ++y)
        for (int x = x0; x < x1; ++x) s += ml_at(img, w, h, stride, x, y);
    return static_cast<double>(s) / (static_cast<double>(x1 - x0) * (y1 - y0));
}

}  // namespace holoscope
