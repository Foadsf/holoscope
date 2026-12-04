// holoscope: Vulkan backend of the deterministic NN engine (core/include/holoscope/nn.hpp). Same tiles and integer
// arithmetic as nn::run_cpu, so the output is bit-identical (test_vk_nn: lavapipe in CI, the phone's GPU on device).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <string>

#include "holoscope/nn.hpp"
#include "vk_compute.hpp"

namespace holoscope {
namespace nn {

// tile: side of the output tiles (0 = 512). inject_error adds 1 to one output value of the last layer of the first
// tile (negative control of the parity test). Returns false with *err on failure. Never throws.
bool run_vk(VkCompute& vk, const Model& m, const int16_t* in, int w, int h, int16_t* out, int tile, std::string* err,
            bool inject_error = false);

}  // namespace nn
}  // namespace holoscope
