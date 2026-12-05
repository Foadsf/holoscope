// holoscope: a viewable rendering of a linear CFA image (a merged RAW burst or HDR bracket): each 2x2 Bayer quad
// becomes one sRGB pixel (half resolution, no interpolation), white-balanced with the capture's gains, turned into
// linear sRGB with its colour correction matrix, tone-mapped and encoded with the sRGB curve. A preview for the
// gallery; the DNG stays the result.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>

namespace holoscope {

struct RawRender {
    int cfa = 0;  // Camera2 SENSOR_INFO_COLOR_FILTER_ARRANGEMENT: 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR
    // Camera2 COLOR_CORRECTION_GAINS order: R, G on even rows, G on odd rows, B
    double gains[4] = {1, 1, 1, 1};
    // Camera2 COLOR_CORRECTION_TRANSFORM, row-major: white-balanced camera RGB to linear sRGB
    double ccm[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    // input value (after gains) that is display white before tone mapping: the reference exposure's clip level
    double white = 1;
    // > 1: highlights compressed so that `compress` x white maps to display white (extended Reinhard on luminance,
    // hue kept); <= 1: values above white clip
    double compress = 0;
};

// in: w x h floats, rows of w (w and h even, > 0). out: (w/2) x (h/2) x 3 bytes. Deterministic for any thread count.
// Returns false on bad arguments.
bool render_cfa_rgb8(const float* in, int w, int h, const RawRender& p, uint8_t* out, int threads = 0);

// The tone curve on luminance in units of white: x for compress <= 1 (then clipped), else x (1 + x / L^2) / (1 + x)
// with L = compress, which maps L to 1. Pure.
double raw_tone(double x, double compress);

// sRGB encoding of a linear value in [0, 1] to 0..255 (IEC 61966-2-1). Pure.
uint8_t srgb8(double v);

}  // namespace holoscope
