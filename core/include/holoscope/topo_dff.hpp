// holoscope: depth from focus. A focus stack in, a depth map in diopters with a per-cell uncertainty and an
// all-in-focus image out.
//
// Slices are streamed one at a time in focus order (either direction), so memory does not grow with the number of
// slices: per depth cell the state is the best focus value so far, the values around it, the last few values and the
// lowest value. Each slice's modified Laplacian is computed on the slice as captured and then resampled onto the
// reference grid by a similarity about the image centre (focus breathing changes the magnification from slice to
// slice; resampling the image instead would smooth its noise by a magnification-dependent amount and bias the focus
// curve). The focus measure is then box-summed:
//  - on a coarse grid (one cell every `stride` pixels, box radius `window_r`) for depth;
//  - at every pixel (box radius `aif_r`) to pick the sharpest slice for the all-in-focus image, whose pixels are
//    taken from that slice by nearest-neighbour lookup, so they keep the sharpness they were captured with.
//
// Depth of a cell: the centroid, in focus distance (diopters), of the focus curve above a threshold one third of the
// way from the cell's lowest value to its peak, over the best slice and `fit_half` slices either side. A parabola or
// Gaussian fitted to the peak locks onto the nearest slice, because near focus the blur stays under the optical floor
// and the curve is flat-topped; the thresholded centroid does not assume a shape. Choose fit_half so the window spans
// about +-0.8 depths of field. The curve must fall below the threshold inside the window on both sides, or the cell
// is flagged (edge peak at the stack's ends, bad fit inside it).
//
// Uncertainty: each focus value has noise sqrt((rel_noise * v)^2 + floor^2), the floor estimated from the stack's
// least-focused cells, propagated linearly through the centroid. A cell is reported only if its focus curve rises
// significantly above that noise (`min_ratio`, `min_z`).
//
// Every result is bit-identical for any thread count (fixed row bands, each band writes only its own outputs).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <vector>

namespace holoscope {

struct DffParams {
    int stride = 4;              // depth grid step, pixels
    int window_r = 6;            // depth focus window radius, pixels (window 2r+1); capped at kDffMaxRadius
    int aif_r = 2;               // all-in-focus selection window radius, pixels; capped at kDffMaxRadius
    int fit_half = 4;            // slices either side of the best one in the centroid window (1..8)
    double threshold = 1.0 / 3;  // centroid threshold, fraction of the way from the lowest value to the peak
    double rel_noise = 0.03;     // relative noise of one focus value (exposure, flicker, lens settling)
    double min_ratio = 1.10;     // a cell is reported only if its peak focus value is this many times its lowest
    double min_z = 6.0;          // ... and if ln(peak / lowest) is this many noise sd (at the lowest); the range of
                                 // 16-32 pure-noise values is 3.5-4.1 sd on average, so 6 leaves ~1e-4
};

// Largest focus-window radius accepted (CO-4): the all-in-focus box sums are
// 64-bit, so a radius of this size cannot overflow them, and it bounds the
// per-pixel work of a slice to a sane amount. Larger radii are clamped to it.
inline constexpr int kDffMaxRadius = 4096;

// Maps a reference pixel (x, y) to slice coordinates: xs = cx + scale * (x - cx) + tx, ys = cy + scale * (y - cy) + ty,
// with (cx, cy) the image centre ((w - 1) / 2, (h - 1) / 2). A slice is refused unless scale is in (0, 16] and
// tx/ty are finite and within +-1e6 px (CO-1): outside that, the float-to-int casts in the warp are UB.
struct DffSliceXform {
    double scale = 1.0, tx = 0.0, ty = 0.0;
};

enum DffFlags : uint8_t {
    kDffValid = 1,        // depth reported
    kDffEdgePeak = 2,     // the curve is cut by the first or last slice: the peak is not inside the stack
    kDffLowContrast = 4,  // peak / lowest focus value below min_ratio or not significant: no texture or no focus change
    kDffBadFit = 8,       // the curve stays above the threshold at a window end inside the stack: widen fit_half
};

struct DffResult {
    int grid_w = 0, grid_h = 0, stride = 0;
    std::vector<float> depth_d;   // focus distance of the peak, diopters; NaN where not valid
    std::vector<float> sigma_d;   // its standard uncertainty, diopters; NaN where not valid
    std::vector<float> peak;      // peak focus value (window sum of the modified Laplacian)
    std::vector<uint8_t> flags;   // DffFlags
    std::vector<uint8_t> aif;     // all-in-focus luma, w*h
    std::vector<uint8_t> aif_vu;  // all-in-focus chroma, NV21 VU, 2*ceil(w/2)*ceil(h/2); empty without chroma
    std::vector<uint8_t> index;   // slice chosen per pixel for the all-in-focus image, w*h
    double noise_floor = 0.0;     // absolute floor of the focus measure used in the noise model
};

class DepthFromFocus {
public:
    DepthFromFocus(int w, int h, const DffParams& p = DffParams());

    // Adds the next slice (8-bit luma, row stride in bytes) with its focus distance in diopters. Slices must come in
    // monotonic focus order. Returns false on a bad argument or more than 255 slices.
    //
    // Optional chroma (NV21 interleaved VU at half resolution, row stride in bytes): every slice or none. Each 2x2
    // block of the all-in-focus image takes the chroma of the slice chosen for its top-left pixel, at that pixel's
    // nearest-neighbour position in the slice. Chroma changes no other output (aif, index, depth stay bit-identical).
    bool add_slice(const uint8_t* luma, int stride, double focus_d, const DffSliceXform& xf, int threads = 0,
                   const uint8_t* vu = nullptr, int vu_stride = 0);

    // Estimates every cell and returns the result. May be called once.
    DffResult finish(int threads = 0);

    int width() const { return w_; }
    int height() const { return h_; }
    int grid_w() const { return gw_; }
    int grid_h() const { return gh_; }
    int slices() const { return static_cast<int>(focus_d_.size()); }

    // Cell centre in reference pixels (also used by the Python twin).
    static int cell_centre(int g, int stride, int size) {
        const int c = g * stride + stride / 2;
        return c < size ? c : size - 1;
    }

private:
    int w_, h_, gw_, gh_;
    DffParams p_;
    std::vector<double> focus_d_;
    // Per-cell streaming state.
    std::vector<int32_t> best_i_;
    std::vector<float> win_;    // (2*fit_half+1) per cell: values around the best slice, NaN = not seen
    std::vector<float> ring_;   // fit_half per cell: the last values, oldest first
    std::vector<float> min_v_;  // lowest focus value per cell
    // Per-pixel all-in-focus state.
    std::vector<int64_t> aif_best_;  // best box sum so far (64-bit: the sums pass 2^31 for large radii, CO-4)
    std::vector<uint8_t> aif_, aif_idx_;
    std::vector<uint8_t> aif_vu_;  // chroma of the all-in-focus image, allocated by the first slice that has chroma
    bool has_vu_ = false;
    // Scratch, reused per slice.
    std::vector<uint8_t> warped_;
    std::vector<int32_t> ml_, hs_;
};

// Thresholded centroid of n samples (x_i, v_i) with noise sd s_i: weights max(v_i - thr, 0). Returns false if no
// weight is positive. var from linear propagation of the s_i. Exposed for tests and the Python twin.
bool dff_centroid(const double* x, const double* v, const double* s, int n, double thr, double* centre,
                  double* var);

}  // namespace holoscope
