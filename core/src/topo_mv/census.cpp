// SPDX-License-Identifier: Apache-2.0
// Ported from holoscan-core (https://github.com/Foadsf/holoscan-core) core/src/census.cpp at 0dda201, Apache-2.0: namespace and include paths changed, code unchanged.
#include <cstring>

#include "holoscope/topo_mv/dense.hpp"
#include "topo_mv/parallel.hpp"

namespace holoscope_mv {

void census5x5(const uint8_t* img, int w, int h, int stride, uint32_t* out) {
    std::memset(out, 0, sizeof(uint32_t) * static_cast<size_t>(w) * static_cast<size_t>(h));
    parallel_for(h - 4, [&](int yi) {  // rows are independent: the codes do not depend on the thread count
        const int y = yi + 2;
        for (int x = 2; x < w - 2; ++x) {
            const uint8_t c = img[y * stride + x];
            uint32_t bits = 0;
            int k = 0;
            for (int dy = -2; dy <= 2; ++dy) {
                const uint8_t* row = img + (y + dy) * stride + x;
                for (int dx = -2; dx <= 2; ++dx) {
                    if (dx == 0 && dy == 0) continue;
                    if (row[dx] < c) bits |= (1u << k);
                    ++k;
                }
            }
            out[y * w + x] = bits;
        }
    }, 8);
}

}  // namespace holoscope_mv
