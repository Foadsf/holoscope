// holoscope: raw noise model, photon-transfer calibration and multi-frame merge of Bayer bursts (denoise and HDR).
// Deterministic for any thread count (fixed tiles, per-pixel outputs, task-ordered reductions).
// python/holoscope/rawmerge.py is the twin; tests compare the two.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <vector>

namespace holoscope {

// Variance (DN^2) of one raw sample whose mean is x DN above black, at sensitivity s (ISO):
//   var = shot(s) * x + read(s),  shot(s) = shot_per_iso * s,  read(s) = read_per_iso2 * s^2 + read_floor.
// Shot: the sensor's DN per electron grows with the analogue gain; read: noise before the gain plus after it.
struct NoiseModel {
    double shot_per_iso = 0;
    double read_per_iso2 = 0;
    double read_floor = 0;
    double shot(double iso) const { return shot_per_iso * iso; }
    double read(double iso) const { return read_per_iso2 * iso * iso + read_floor; }
    bool valid() const { return shot_per_iso > 0 && read_per_iso2 >= 0 && read_floor >= 0; }
};

// A borrowed view of one raw frame (w x h samples, rows of `stride` samples).
struct RawFrame {
    const uint16_t* data = nullptr;
    int stride = 0;
    float black[4] = {0, 0, 0, 0};  // row-major over the 2x2 pattern
    double exposure_s = 0;
    int iso = 0;
};

// Photon transfer from one pair of frames of a static scene taken with identical settings. For every tile x tile
// block (tile even) with no sample within 2 DN of white: its mean above black (frame a) and half the variance of
// a - k * b, where k = mean(a) / mean(b) over the block (removes a brightness change between the two frames, e.g.
// mains flicker, which would otherwise add the scene's texture to the difference). Returns the number of blocks.
int ptc_pair(const RawFrame& a, const RawFrame& b, int w, int h, int white, int tile, std::vector<double>& mean,
             std::vector<double>& var);

struct LineFit {
    double slope = 0, intercept = 0;
    int bins = 0;        // number of quantile bins used
    double rms_rel = 0;  // RMS relative residual of the bin medians
};
// var = slope * mean + intercept, fitted by weighted least squares (weights 1 / var^2) to the medians of `bins`
// equal-count bins of the points sorted by mean. bins is reduced so that each holds at least 8 points.
LineFit fit_ptc(const std::vector<double>& mean, const std::vector<double>& var, int bins);

// Per-ISO slopes and intercepts -> the parametric model: shot_per_iso by least squares through the origin, read by a
// least-squares fit of intercept = read_per_iso2 * iso^2 + read_floor (both clamped at >= 0).
NoiseModel fit_noise_model(const std::vector<double>& iso, const std::vector<double>& slope,
                           const std::vector<double>& intercept);

struct MergeParams {
    int ref = 0;            // reference frame index; output is in its exposure units
    bool align = true;
    int tile = 16;          // alignment tile, half-resolution pixels (2 x tile raw pixels)
    int search = 4;         // per-tile search radius around the global offset, half-resolution pixels
    int coarse_levels = 3;  // global search on the half-resolution image downsampled 2^coarse_levels times
    int coarse_search = 8;  // global search radius at the coarsest level
    double accept = 0.95;   // a tile keeps its own offset only if its SAD is below accept * SAD at the global offset
    double z_full = 3.0;    // robustness: weight 1 up to z_full sigma, falling linearly to 0 at z_zero sigma
    double z_zero = 5.0;
    int threads = 0;
};

struct MergeStats {
    int frames = 0, tiles_x = 0, tiles_y = 0;
    std::vector<int> global_dx, global_dy;  // per frame, half-resolution pixels (raw shift = 2 x)
    std::vector<int> tile_dx, tile_dy;      // frame-major, tiles_y * tiles_x per frame
    double mean_weight = 0;                 // robustness weight averaged over non-reference quads
    double rejected_fraction = 0;           // non-reference quads with weight 0
    int64_t clipped_out = 0;                // output samples where every input was clipped
    bool default_noise = false;             // the model was invalid and a unit model was used
};

// Merges the frames (same size, CFA, white level) into out (w * h floats: DN above black in the reference frame's
// exposure units, exposure x ISO normalised). Samples within 2 DN of white are excluded; where every input is
// clipped the output is the shortest frame's clip level and clip_mask (optional, w * h) is 1. w and h must be even.
bool merge_raw(const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm,
               const MergeParams& p, std::vector<float>& out, std::vector<uint8_t>* clip_mask, MergeStats* st);

}  // namespace holoscope
