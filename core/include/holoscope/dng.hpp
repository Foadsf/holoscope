// holoscope: minimal DNG 1.4 writer for one uncompressed 16-bit CFA image with full colour and noise metadata.
// The bytes are a pure function of the inputs; python/holoscope/dng.py writes the same bytes (parity test).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace holoscope {

// Camera2 SENSOR_INFO_COLOR_FILTER_ARRANGEMENT: 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR (row-major 2x2 from the top left).
// Returns the 2x2 colour (0 R, 1 G, 2 B) at (row & 1, col & 1), or -1 for an unknown layout.
int cfa_color(int cfa, int row, int col);

struct DngMeta {
    int width = 0, height = 0;
    int cfa = 0;                 // Camera2 layout, see cfa_color
    double black[4] = {0, 0, 0, 0};  // row-major over the 2x2 pattern, in the stored sample units
    double white = 1023;
    double color_matrix1[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    double color_matrix2[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    double forward_matrix1[9] = {0};
    double forward_matrix2[9] = {0};
    double calibration1[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    double calibration2[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    int illuminant1 = 21, illuminant2 = 17;  // EXIF LightSource codes (Camera2 reference illuminant values)
    bool has_matrix2 = true, has_forward = false;
    double as_shot_neutral[3] = {1, 1, 1};
    int orientation = 1;         // TIFF orientation 1..8
    double exposure_s = 0, fnumber = 0, focal_mm = 0;
    int iso = 0;
    double baseline_exposure = 0;
    int noise_n = 0;             // 0 or 3 (S, O per colour plane R, G, B): variance = S * x + O, x in [0, 1]
    double noise_profile[6] = {0, 0, 0, 0, 0, 0};
    std::string make, model, unique_model, software, datetime, description;
};

// Serialises the DNG. pixels: height rows of `stride` samples (stride >= width). Returns false on bad arguments.
bool dng_encode(const uint16_t* pixels, int stride, const DngMeta& m, std::vector<uint8_t>& out);
// Writes it to path; false on bad arguments or an I/O error.
bool dng_write(const char* path, const uint16_t* pixels, int stride, const DngMeta& m);

}  // namespace holoscope
