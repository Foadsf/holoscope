// holoscope: the burst merge (raw_merge.hpp) on Vulkan, bit-identical to merge_raw: the same integer definition
// (raw_merge_plan.hpp) with the grey images and the global search on the CPU and the tile search, robustness weights
// and sample merge in three kernels (merge_tiles.comp, merge_weights.comp, merge_samples.comp). G-TIME-4,
// docs/gates/CAPTURE.md; parity: test_vk_merge.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <string>
#include <vector>

#include "holoscope/raw_merge.hpp"
#include "vk_compute.hpp"

namespace holoscope {

enum class VkMergeResult {
    Done,         // merged on the GPU
    Unsupported,  // outside the kernels' envelope (gains 1/8 .. 8, white <= 2047, <= 16 frames, search <= 5, tile
                  // <= 32, buffer sizes): merge_raw gives the same bits on the CPU
    Failed,       // a Vulkan error (*err); merge_raw gives the same bits on the CPU
};

struct VkMergeOptions {
    bool inject = false;      // adds 1/16 DN to the first output sample: the parity test's negative control
    int frames_per_buffer = 0;  // > 0: at most this many raw frames per buffer (tests their split over buffers)
    bool keep_buffers = true;   // keep the large device buffers for the next merge (VkCompute::release_slots frees)
};

// The arguments and results of merge_raw. *err is set when the result is not Done.
VkMergeResult vk_merge_raw(VkCompute& vk, const std::vector<RawFrame>& frames, int w, int h, int white,
                           const NoiseModel& nm, const MergeParams& p, std::vector<float>& out,
                           std::vector<uint8_t>* clip_mask, MergeStats* st, std::string* err,
                           const VkMergeOptions& opt = VkMergeOptions());

// Readies the Vulkan path for bursts of n frames of w x h: reserves (and touches) the large buffers and compiles the
// kernels with a small merge, so neither happens inside a timed merge. False with *err on failure.
bool vk_merge_prepare(VkCompute& vk, int w, int h, int n, std::string* err);

// The Vulkan path when vk is given and the burst is inside its envelope, else merge_raw; st->backend says which ran,
// *why (optional) why not Vulkan.
bool merge_raw_best(VkCompute* vk, const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm,
                    const MergeParams& p, std::vector<float>& out, std::vector<uint8_t>* clip_mask, MergeStats* st,
                    std::string* why = nullptr, const VkMergeOptions& opt = VkMergeOptions());

}  // namespace holoscope
