// holoscope: Photo's sharpened RAW merge (PSF-SHARP). A merged linear CFA image is white-balanced and demosaicked at
// full resolution (Malvar-He-Cutler), its luminance is deconvolved against the measured lens blur with a Wiener
// filter whose signal spectrum comes from the image itself and whose noise level from the merge's noise model, and
// the result is turned into sRGB. Deterministic for any thread count. The Python reference is
// python/holoscope/sharpen.py; core/tests/test_sharpen.cpp checks the two agree.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <vector>

namespace holoscope {

constexpr int kSharpenBins = 64;   // radial frequency bins over 0..0.5 cycles/px
constexpr int kSharpenCrop = 512;  // centre crop whose spectrum stands for the image's
constexpr int kSharpenKsize = 11;  // kernel size
constexpr int kSharpenGrid = 64;   // frequency grid the kernel is designed on

// Full-resolution white-balanced camera RGB of a linear CFA image: each site times its gain (Camera2
// COLOR_CORRECTION_GAINS order R, G even row, G odd row, B) over white, then MHC demosaic with mirrored borders.
// cfa: Camera2 SENSOR_INFO_COLOR_FILTER_ARRANGEMENT 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR. rgb: w*h*3 floats.
bool demosaic_mhc(const float* in, int w, int h, int cfa, const double gains[4], double white, float* rgb,
                  int threads = 0);

// Luminance 0.2126 R + 0.7152 G + 0.0722 B of rgb into y (w*h).
void rgb_luma(const float* rgb, int w, int h, float* y, int threads = 0);

// Radially averaged power of y's centre crop (n x n, n a power of two, Hann window, mean removed), scaled so white
// noise of variance v gives v in every bin; bins over 0..0.5 cycles/px, corners in the last. False if n > w or h.
bool radial_power(const float* y, int w, int h, int n, int bins, double* pobs);

// The noise floor from the spectrum: the median of the top eighth of the bins.
double noise_from_spectrum(const double* pobs, int bins);

// The Wiener kernel for a Gaussian PSF of sigma px: per bin W = max(0, 1 - pn/pobs) / H, on a grid x grid frequency
// grid, inverse transformed, the centre ksize x ksize kept and scaled to sum 1. k: ksize*ksize floats, row-major.
bool wiener_kernel(double sigma, const double* pobs, int bins, double pn, int ksize, int grid, float* k);

// Sharpens rgb in place: y' = k (*) y with mirrored borders, and y' - y added to each channel.
bool sharpen_rgb(float* rgb, int w, int h, const float* k, int ksize, int threads = 0);

// Linear white-balanced camera RGB through the colour matrix (row-major, to linear sRGB) to 8-bit sRGB, w*h*3.
bool rgb_to_srgb8(const float* rgb, int w, int h, const double ccm[9], uint8_t* out, int threads = 0);

}  // namespace holoscope
