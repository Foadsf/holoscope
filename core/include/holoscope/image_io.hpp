// holoscope: colour conversion and lossless image files (PNG now; TIFF with the export work).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace holoscope {

// NV21 (Y plane, then interleaved V,U at ceil(w/2) x ceil(h/2)) to 8-bit RGB with the JFIF (BT.601 full-range)
// matrix, integer arithmetic. rgb has 3*w*h bytes. Deterministic for any thread count.
void nv21_to_rgb(const uint8_t* y, int y_stride, const uint8_t* vu, int vu_stride, int w, int h, uint8_t* rgb,
                 int threads = 0);

struct PngOptions {
    int level = 1;                 // zlib level when built with zlib (0 = stored); ignored without zlib
    double pixels_per_metre = 0;   // pHYs chunk when > 0 (the image's scale)
    std::vector<std::pair<std::string, std::string>> text;  // iTXt chunks (UTF-8), in order
    int threads = 0;
};

// 8-bit (channels 1 or 3) or 16-bit big-endian per PNG (pass host-order uint16 samples; channels 1 or 3).
// Compressed in fixed 256-row bands so the bytes do not depend on the thread count. Returns false on I/O error.
bool write_png(const std::string& path, const void* pixels, int w, int h, int channels, int bit_depth,
               const PngOptions& opt);

// True when this build compresses PNG with zlib (else it writes stored deflate blocks, still a valid PNG).
bool png_compressed();

uint32_t adler32_update(uint32_t adler, const uint8_t* p, size_t n);

}  // namespace holoscope
