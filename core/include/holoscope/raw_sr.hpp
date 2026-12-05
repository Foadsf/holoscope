// holoscope: classical multi-frame super-resolution of a Bayer burst onto a 2x grid (shift-and-add with a robust
// kernel). No learned component: every output sample is a weighted mean of measured raw samples.
//
// 1. Registration, per frame against the reference, on half-resolution grey images (2x2 quad means): an integer
//    global offset from a coarse-to-fine SAD search, then a sub-pixel translation per tile (inverse-compositional
//    Lucas-Kanade on slightly smoothed images, bicubic warp), then one affine map per frame fitted to the tile
//    translations by weighted least squares with outlier rejection (translation only below 6 usable tiles).
// 2. Robustness, per frame and reference quad: the 3x3 mean difference between the aligned frame and the reference,
//    against the noise model plus an allowance for aliasing (a fraction of the reference's local spread); weight 1 up
//    to 3 sigma, falling linearly to 0 at 5 sigma.
// 3. Gather, per output pixel and colour: every raw sample of every frame within 2 raw pixels of the output
//    pixel's position in that frame adds value x Gaussian(distance) x robustness weight. Holes are filled by the
//    reference frame's own 2x upscale with a small fixed weight, so a pixel no frame reached is the plain upscale.
// 4. Honesty: the shifts are evaluated on a grid of points; at each, the frames' sub-pixel phases (shift modulo one
//    raw pixel, per axis "near integer" or "near half") are counted. Resolution is added only where at least 3 of
//    the 4 phase classes are present; the burst is reported as "gain" only if that holds over at least half the
//    points. Otherwise the result is labelled "no_gain" (too little shift) and the caller must not present it as
//    super-resolution.
//
// Deterministic for any thread count: per-pixel outputs, fixed tiles, reductions in a fixed order.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <atomic>
#include <cstdint>
#include <string>
#include <vector>

#include "holoscope/raw_merge.hpp"

namespace holoscope {

struct SrParams {
    int ref = 0;               // reference frame index: the output's geometry and exposure
    int tile = 32;             // registration tile, half-resolution pixels
    // global search: one level below half resolution (4 raw px per pixel), radius 12 there (+-48 raw px). Deeper
    // levels average fine texture away and leave a straight edge alone, whose shift along itself is unknown.
    int coarse_levels = 1;
    int coarse_search = 12;
    // gather kernel std (raw pixels) for green and for red/blue samples with 2 usable frames, scaled by
    // sqrt(2 / usable frames) (denser samples allow a narrower kernel) and kept at or above the minimum
    double sigma_g = 0.55, sigma_g_min = 0.30;
    double sigma_rb = 0.75, sigma_rb_min = 0.42;
    double base_weight = 0.05; // weight of the reference's own upscale (fills holes)
    double alias_tol = 0.5;    // robustness allowance, in units of the reference's local 3x3 standard deviation
    double min_gain_fraction = 0.5;  // fraction of the evaluation points that need >= 3 phase classes
    int threads = 0;
    std::atomic<int>* progress = nullptr;  // 0 .. 100 while it runs
};

struct SrFrame {
    // reference raw coordinates -> this frame's raw coordinates: x' = A[0] x + A[1] y + A[2], y' = A[3] x + A[4] y + A[5]
    double A[6] = {1, 0, 0, 0, 1, 0};
    int global_dx = 0, global_dy = 0;  // integer offset of the global search, half-resolution pixels
    int tiles = 0, tiles_used = 0;     // tiles fitted, tiles kept by the affine fit
    double resid_rms = 0;              // RMS of the kept tiles' residuals to the affine map, raw pixels
    double mean_weight = 0;            // mean robustness weight over the frame
    std::string model = "identity";    // "identity" (reference), "affine", "translation", "global"
};

struct SrStats {
    std::vector<SrFrame> frames;
    int out_w = 0, out_h = 0;
    int points = 0;               // evaluation points of the phase test
    double gain_fraction = 0;     // points with >= 3 phase classes
    std::vector<int> classes;     // per point
    bool gain = false;
    std::string verdict;          // "gain" or "no_gain"
    double hole_fraction = 0;     // output samples (per colour) where the kernels' weight sum is below base_weight
    double sigma_g = 0, sigma_rb = 0;  // kernels used
    double ms_grey = 0, ms_register = 0, ms_weights = 0, ms_gather = 0;
};

// CFA colour (0 R, 1 G, 2 B) at 2x2 position k (row-major) of a Camera2 layout (0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR); -1
// for any other layout (super_res refuses it).
int cfa_colour(int cfa, int k);

// Super-resolves the frames (same size, white level and CFA) onto a 2w x 2h grid. sr and base (optional) receive
// interleaved linear RGB (3 floats per pixel, DN above black in the reference's exposure units): sr the burst's
// result, base the reference frame alone (bilinear demosaic, then bicubic 2x) for comparison. Output pixel (X, Y) is
// centred at raw position ((X + 0.5) / 2 - 0.5, (Y + 0.5) / 2 - 0.5) of the reference. Returns false for unusable
// arguments (sizes, CFA, reference, gains outside 1/64 .. 32).
bool super_res(const std::vector<RawFrame>& frames, int w, int h, int white, int cfa, const NoiseModel& nm,
               const SrParams& p, std::vector<float>& sr, std::vector<float>* base, SrStats* st);

// Linear camera RGB (n pixels, interleaved) -> 8-bit sRGB: x wb (per channel), then ccm (row-major 3x3, camera RGB
// after white balance -> linear sRGB), times gain, clipped to [0, 1], sRGB transfer, rounded.
void render_srgb(const float* rgb, size_t n, const double wb[3], const double ccm[9], double gain, uint8_t* out,
                 int threads = 0);

// The gain that maps the q-quantile (e.g. 0.995) of the white-balanced, colour-corrected luminance (Rec. 709) to
// `target`, clamped to [lo, hi] / (white - black). Computed on a fixed subsample (every 7th pixel).
double render_gain(const float* rgb, size_t n, const double wb[3], const double ccm[9], double q, double target,
                   double range, double lo, double hi);

}  // namespace holoscope
