// holoscope: focus measures on 8-bit luma.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>

namespace holoscope {

// Per-pixel modified Laplacian (Nayar): |2I - I(x-1) - I(x+1)| + |2I - I(y-1) - I(y+1)|, integer, edge pixels
// replicated. out has w*h entries. Bit-exact on the CPU and the Vulkan kernel (focus_ml.comp).
void modified_laplacian(const uint8_t* img, int w, int h, int stride, int32_t* out, int threads = 0);

// Sum of the modified Laplacian over a box of radius r (window 2r+1), clamped at the borders: the "sum-modified-
// Laplacian" focus measure used by focus stacking. Integer, deterministic for any thread count.
void sum_modified_laplacian(const int32_t* ml, int w, int h, int r, int64_t* out, int threads = 0);

// Mean modified Laplacian over a rectangle (focus score of a region; used for the focus-peak search).
double focus_score(const uint8_t* img, int w, int h, int stride, int x0, int y0, int x1, int y1);

}  // namespace holoscope
