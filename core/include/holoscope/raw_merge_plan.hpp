// holoscope: the integer arithmetic of the burst merge (raw_merge.hpp), shared by the CPU path (raw_merge.cpp) and the
// Vulkan path (core/vulkan/merge_vk.cpp). Every stage works on integers in fixed units, so the two paths give the same
// bits (G-TIME-4, docs/gates/CAPTURE.md); python/holoscope/rawmerge.py follows the same definitions.
//
// Units and fixed-point constants (all computed once on the host by make_plan, identically for both paths):
//  - black levels bq: 1/16 DN (rounded); gains gq: Q16 (the reference is exactly 65536), allowed 1/64 .. 32.
//  - grey G (half resolution): the sum over the 2x2 quad of (16 r - bq), times 65536 / gq, rounded half away from
//    zero: 1/64 DN of the quad mean, in the reference exposure. Pyramid levels: (a + b + c + d + 2) >> 2.
//  - global search: cost = sum of min(|F - R|, tau) over the region, divided by its sample count; costs are compared
//    as exact fractions. tau per level from the noise model and the level's 1-99 % range (integers).
//  - tile margin: a tile leaves the global offset if 20 best < 19 sg and 16 (sg - best)^2 > Ca t^2 + Cb max(0, Lsum).
//  - robustness weight per quad, Q8 (256 = 1): 256 for z <= 3, 0 for z >= 5, else 640 - floor(128 z), with
//    z^2 = 16 S^2 / (n V16) and V16 = A16 + B16 max(0, G_ref): S the 3x3 sum of aligned differences, n its count.
//  - samples Y: (16 r - bq) 65536 / gq rounded: 1/16 DN in the reference exposure. Uniform burst (one gain and ISO):
//    the Q8-weighted mean, rounded. Otherwise inverse variances: V = Sh yh + Rd at the anchor's level yh (the
//    longest unclipped exposure), shifted together below 2^16, inv = 2^27 / V, weight w * inv, mean rounded
//    (64-bit sums for up to 16 frames).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <array>
#include <cstdint>
#include <utility>
#include <vector>

#include "holoscope/raw_merge.hpp"

namespace holoscope {
namespace mq {

constexpr int32_t kWeightOne = 256;
// keeps Y + bias >= 0 in the GPU general sample merge (merge_samples.comp), whose envelope bounds -Y below 2^20; the
// CPU sums above each pixel's smallest sample instead, which holds for every black level and gain
constexpr int64_t kSampleBias = int64_t(1) << 20;

struct Plan {
    int nf = 0, w = 0, h = 0, W0 = 0, H0 = 0, white = 0, clip_at = 0, ref = 0;
    int tile = 16, tx_n = 1, ty_n = 1, search = 4, coarse_levels = 3, coarse_search = 8;
    bool align = true, uniform = true, default_noise = false;
    std::vector<int64_t> gq;                      // Q16 gain per frame
    std::vector<std::array<int32_t, 4>> bq;       // black per phase, 1/16 DN
    std::vector<int64_t> A16, B16;                // weight noise per frame (vs the reference); unused for the reference
    std::vector<int64_t> Ca, Cb;                  // tile margin per frame
    std::vector<int64_t> Sh, Rd;                  // sample variance per frame (general path)
    std::vector<double> shot, read, gain;         // the model's terms per frame, gain = gq / 65536
    int shortest = 0;                             // frame of least gain (first of equals)
    std::array<int32_t, 4> clip_out{};            // output where every input is clipped, 1/16 DN, per phase
};

// false if the arguments are unusable (sizes, reference, gains outside 1/64 .. 32, frames without data).
bool make_plan(const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm,
               const MergeParams& p, Plan* plan);

// The per-tile search's candidate offsets in [-r, r]^2, in the order a tie goes to the first: (|dx| + |dy|, dy, dx).
std::vector<std::pair<int, int>> search_order(int r);

// Rounds a / d (d > 0) half away from zero.
inline int64_t rdiv(int64_t a, int64_t d) { return a >= 0 ? (a + d / 2) / d : -((-a + d / 2) / d); }

// Stage 1 for frame i: G (W0 x H0) and its clipped flags.
void grey(const Plan& pl, const RawFrame& f, int i, std::vector<int32_t>& G, std::vector<uint8_t>& C, int threads);

// Stage 2a: global offset of frame i (half-resolution pixels) against the reference, from their grey images.
// threads 1: on the calling thread only (for one search per frame in parallel); otherwise every core on the large
// levels. The result does not depend on it (integer sums).
std::pair<int, int> global_offset(const Plan& pl, const std::vector<int32_t>& Gr, const std::vector<int32_t>& Gi, int i,
                                  int threads = 0);

// Stage 2b: per-tile offsets of frame i (tdx, tdy: ty_n x tx_n) around the global offset.
void tile_offsets(const Plan& pl, const std::vector<int32_t>& Gr, const std::vector<uint8_t>& Cr,
                  const std::vector<int32_t>& Gi, int i, std::pair<int, int> go, int32_t* tdx, int32_t* tdy,
                  int threads);

// Stage 3: robustness weights of frame i (W0 x H0, Q8) from the aligned grey images.
void weights(const Plan& pl, const std::vector<int32_t>& Gr, const std::vector<uint8_t>& Cr,
             const std::vector<int32_t>& Gi, const std::vector<uint8_t>& Ci, int i, const int32_t* tdx,
             const int32_t* tdy, std::vector<int32_t>& W, int threads);

// Stage 4: the merged samples (w x h, 1/16 DN) and the clip mask. tdx/tdy: frame-major, ty_n * tx_n per frame (the
// reference's zero); W: per frame (the reference's all kWeightOne).
void sample_merge(const Plan& pl, const std::vector<RawFrame>& frames, const std::vector<int32_t>& tdx,
                  const std::vector<int32_t>& tdy, const std::vector<std::vector<int32_t>>& W,
                  std::vector<int32_t>& out, std::vector<uint8_t>& clip, int threads);

// MergeStats from the stages' results (offsets, weights, clip mask); timings are left to the caller.
void merge_stats(const Plan& pl, const std::vector<int>& gdx, const std::vector<int>& gdy,
                 const std::vector<int32_t>& tdx, const std::vector<int32_t>& tdy,
                 const std::vector<std::vector<int32_t>>& W, const std::vector<uint8_t>& clip, MergeStats* st);

}  // namespace mq
}  // namespace holoscope
