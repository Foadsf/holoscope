// holoscope: the image operations the ported dense stage needs (texture mask, noise, undistortion). In holoscan-core
// they are declared in recon.hpp with the whole reconstruction driver; only these declarations are taken.
// SPDX-License-Identifier: Apache-2.0
// Ported from holoscan-core (https://github.com/Foadsf/holoscan-core) core/include/holoscan_core/recon.hpp at 0dda201,
// Apache-2.0: the image-op declarations only, unchanged.
#pragma once

#include <cstdint>
#include <vector>

#include "holoscope/topo_mv/pose.hpp"

namespace holoscope_mv {

// Image ops (OpenCV-compatible borders: box filters reflect-101, dilation ignores outside pixels).
void box_blur(const float* in, int w, int h, int k, float* out);
double image_noise(const uint8_t* img, int w, int h, int stride);
std::vector<uint8_t> texture_mask(const uint8_t* img, int w, int h, int stride, int k = 5, double n_sigma = 3.0,
                                  int grow = 4);
// Ideal pinhole image with the same K (bilinear, outside = 0); copies when there is no distortion.
std::vector<uint8_t> undistort_image(const Intrinsics& K, const uint8_t* img, int w, int h, int stride);

}  // namespace holoscope_mv
