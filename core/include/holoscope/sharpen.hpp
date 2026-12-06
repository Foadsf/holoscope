// holoscope: Photo's sharpened RAW merge (PSF-SHARP). A merged linear CFA image is white-balanced and demosaicked at
// full resolution (Malvar-He-Cutler); its luminance is deconvolved against the measured lens blur (a Gaussian PSF of
// sigma px) towards a Gaussian of 0.8 sigma, limited by noise: W = Ht H / (H^2 + c f^2), with c = Pn / A from the
// image itself (Pn its noise floor, A its 1/f^2 signal amplitude). The 25 x 25 kernel is applied as 4 separable
// terms, and the luminance change is added to each channel before the colour matrix and sRGB. Deterministic for any
// thread count. The reference is python/holoscope/sharpen.py; core/tests/test_sharpen.cpp checks they agree.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>

namespace holoscope {

constexpr int kSharpenBins = 64;     // radial frequency bins over 0..0.5 cycles/px
constexpr int kSharpenCrop = 512;    // centre crop whose spectrum stands for the image's
constexpr int kSharpenGrid = 128;    // frequency grid the kernel is designed on
constexpr int kSharpenKsize = 25;    // kernel size
constexpr int kSharpenRank = 4;      // separable terms kept
constexpr double kSharpenTarget = 0.8;  // target Gaussian sigma as a fraction of the measured one
constexpr double kSharpenBandLo = 0.02, kSharpenBandHi = 0.08;  // cycles/px where A is fitted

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

// The noise floor: the median of the top eighth of the bins.
double noise_from_spectrum(const double* pobs, int bins);

// A of the signal spectrum A / f^2: the median over the band of (pobs - pn)+ / H^2 * f^2.
double prior_amplitude(const double* pobs, int bins, double pn, double sigma);

// The kSharpenKsize^2 kernel (row-major) of W = Ht H / (H^2 + c f^2), W(0) = 1, on the kSharpenGrid grid, centre
// kept, scaled to sum 1.
bool design_kernel(double sigma, double c, double* k);

// The symmetric kernel as sum lambda_i v_i v_i^T over the kSharpenRank largest |lambda| (Jacobi), scaled to sum 1.
// lam: kSharpenRank, vec: kSharpenRank * kSharpenKsize.
bool separable_terms(const double* k, double* lam, double* vec);

// Sharpens rgb in place: y' = sum lambda_i (v_i x v_i) (*) y with mirrored borders, and y' - y added to each channel.
bool sharpen_rgb(float* rgb, int w, int h, const double* lam, const double* vec, int threads = 0);

// Linear white-balanced camera RGB through the colour matrix (row-major, to linear sRGB) to 8-bit sRGB, w*h*3.
bool rgb_to_srgb8(const float* rgb, int w, int h, const double ccm[9], uint8_t* out, int threads = 0);

}  // namespace holoscope
