// holoscope: GPU versions of core kernels, each with a CPU twin in the core and a parity test.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <string>

#include "vk_compute.hpp"

namespace holoscope {

// GPU modified Laplacian; bit-exact with holoscope::modified_laplacian. inject_error perturbs one pixel (negative
// control of the parity test).
bool vk_modified_laplacian(VkCompute& vk, const uint8_t* img, int w, int h, int stride, int32_t* out,
                           std::string* err, bool inject_error = false);

}  // namespace holoscope
