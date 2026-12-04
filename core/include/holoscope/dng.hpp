// SPDX-License-Identifier: Apache-2.0
// Uncompressed DNG 1.4 of a Bayer RAW16 frame (docs/RAW.md), and an exact integer merge of aligned frames.
//
// The writer emits one IFD with the image in a single strip, and every tag a raw converter needs: CFA pattern,
// black and white levels, colour matrices, illuminants, AsShotNeutral and orientation. Exposure, f-number, ISO and
// focal length are in TIFF/EP tags in the same IFD, and ImageDescription carries the app's JSON metadata.
// python/holoscope/dngio.py writes the same bytes from the same inputs (parity test).
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

namespace holoscope {

struct DngMeta {
    int cfa = 0;              // Android SENSOR_INFO_COLOR_FILTER_ARRANGEMENT: 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR
    int white_level = 1023;
    double black_level[4] = {0, 0, 0, 0};  // per CFA position, row-major over the 2 x 2 tile
    double as_shot_neutral[3] = {1, 1, 1};
    double color_matrix1[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};  // XYZ -> camera (Android SENSOR_COLOR_TRANSFORM1)
    double color_matrix2[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    double forward_matrix1[9] = {0, 0, 0, 0, 0, 0, 0, 0, 0};
    double forward_matrix2[9] = {0, 0, 0, 0, 0, 0, 0, 0, 0};
    double camera_calibration1[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    double camera_calibration2[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    int illuminant1 = 21;     // EXIF LightSource (Android SENSOR_REFERENCE_ILLUMINANT): 21 D65
    int illuminant2 = 0;      // 0: single-illuminant profile (matrix 2 and calibration 2 omitted)
    bool has_forward = false;
    int orientation = 1;      // TIFF Orientation
    double exposure_s = 0, f_number = 0, focal_length_mm = 0;
    int iso = 0;
    std::string make, model, unique_model, software, description;
};

// rows: frame data, `row_stride` bytes between rows (>= 2 * width). Returns false on an I/O error.
bool write_dng(const char* path, const uint16_t* rows, int width, int height, size_t row_stride, const DngMeta& m);
// The whole file in memory (what write_dng writes).
std::string dng_bytes(const uint16_t* rows, int width, int height, size_t row_stride, const DngMeta& m);

// out = (sum_i(frame_i) * 2^shift + n / 2) / n per pixel, in integers (C division): the same result on every
// thread count. frames[i] has frame_strides[i] bytes between rows; out is compact (width per row).
bool raw_merge(const uint16_t* const* frames, const size_t* frame_strides, int n, int width, int height, int shift,
               uint16_t* out, int threads);

}  // namespace holoscope
