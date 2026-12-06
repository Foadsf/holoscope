/* holoscope: C ABI of the capture engine (RAW bursts, DNG, noise model, merge). Same rules as c_api.h: no C++
 * exception crosses it; errors are negative codes (HSP_ERR_*) or NULL. Kept apart from c_api.h so the capture engine
 * does not edit the shared header.
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef HOLOSCOPE_C_API_CAPTURE_H
#define HOLOSCOPE_C_API_CAPTURE_H

#include "holoscope/c_api.h"

#ifdef __cplusplus
extern "C" {
#endif

#define HSP_CAPTURE_ABI 1

typedef struct hsp_dng_meta {
    int width, height, cfa; /* cfa: Camera2 SENSOR_INFO_COLOR_FILTER_ARRANGEMENT 0..3 */
    double black[4];        /* row-major over the 2x2 pattern */
    double white;
    double color_matrix1[9], color_matrix2[9], forward_matrix1[9], forward_matrix2[9];
    double calibration1[9], calibration2[9];
    int illuminant1, illuminant2, has_matrix2, has_forward;
    double as_shot_neutral[3];
    int orientation;
    double exposure_s, fnumber, focal_mm;
    int iso;
    double baseline_exposure;
    int noise_n;            /* 0 or 3 */
    double noise_profile[6];
    const char* make;
    const char* model;
    const char* unique_model;
    const char* software;
    const char* datetime;
    const char* description;
} hsp_dng_meta;

typedef struct hsp_noise {
    double shot_per_iso, read_per_iso2, read_floor;
} hsp_noise;

HSP_API int hsp_capture_abi(void);

/* DNG of one 16-bit CFA image (rows of `stride` samples). encode: writes up to cap bytes, *len = full size. */
HSP_API int hsp_dng_write(const char* path, const uint16_t* pixels, int stride, const hsp_dng_meta* m);
HSP_API int hsp_dng_encode(const uint16_t* pixels, int stride, const hsp_dng_meta* m, uint8_t* out, size_t cap,
                           size_t* len);

/* A burst owns copies of its frames (w x h, even sizes). add returns the frame index. */
HSP_API void* hsp_burst_new(int w, int h, int white);
HSP_API void hsp_burst_free(void* b);
HSP_API int hsp_burst_add(void* b, const uint16_t* pixels, int stride, const float* black4, double exposure_s, int iso);
HSP_API int hsp_burst_count(void* b);
HSP_API int hsp_burst_width(void* b);
HSP_API int hsp_burst_height(void* b);
HSP_API const uint16_t* hsp_burst_frame(void* b, int i);
/* Frees frame i's pixels (its slot stays; later merges must not use it). */
HSP_API int hsp_burst_drop(void* b, int i);
/* stats8: mean above black per CFA position (4), then the fraction of samples within 2 DN of white, the mean over all,
 * min and max sample. */
HSP_API int hsp_burst_frame_stats(void* b, int i, double* stats8);
HSP_API int hsp_burst_frame_dng(void* b, int i, const char* path, const hsp_dng_meta* m);

/* Photon transfer of frames i and j (see raw_merge.hpp ptc_pair). Writes up to cap blocks; returns the block count. */
HSP_API int hsp_burst_ptc(void* b, int i, int j, int tile, double* mean, double* var, int cap);
/* out4: slope, intercept, bins used, RMS relative residual. */
HSP_API int hsp_fit_ptc(const double* mean, const double* var, int n, int bins, double* out4);
HSP_API int hsp_fit_noise(const double* iso, const double* slope, const double* intercept, int n, hsp_noise* out);

/* Merges frames idx[0..n) with idx[ref_pos] as reference into merged slot `slot` (0..7) of the burst.
 * stats8: mean weight, rejected fraction, clipped output samples, default noise used (0/1), tiles x, tiles y,
 * milliseconds, 0. offsets (nullable, 2 * n ints): each frame's global offset in raw pixels (dx, dy). */
HSP_API int hsp_burst_merge(void* b, int slot, const int* idx, int n, int ref_pos, const hsp_noise* nm, int align,
                            double* stats8, int* offsets);
/* The merge runs on the GPU (Vulkan) when this library is built with it and the device and burst allow, else on the
 * CPU: the same bits either way (core/vulkan/merge_vk.hpp). hsp_merge_prepare readies the GPU path for bursts of n
 * frames of w x h (buffers, kernels) so that a merge after the shutter does not pay for it; HSP_ERR_ARG when there
 * is no GPU path, info (nullable, cap bytes) says why or which device. */
HSP_API int hsp_merge_prepare(int w, int h, int n, char* info, int cap);
/* The last merge of slot: t8 = backend (0 CPU, 1 Vulkan) and milliseconds of the grey images, alignment, global
 * search, weights, sample merge, GPU part (upload, kernels, download) and GPU I/O within it; why (nullable, cap
 * bytes): why the CPU ran when this build has the GPU path, else empty. */
HSP_API int hsp_burst_merge_info(void* b, int slot, double* t8, char* why, int cap);
/* Copies merged slot to out (w * h floats, DN above black in the reference exposure). */
HSP_API int hsp_burst_merged(void* b, int slot, float* out);
/* Writes merged slot as a DNG with samples round(v * scale + offset) clamped to [0, 65535]; the metadata's black and
 * white levels are replaced by offset and round(clip * scale + offset), clip = max merged value of a clipped sample or,
 * with none, (white - min black) / shortest gain. */
HSP_API int hsp_burst_merged_dng(void* b, int slot, const char* path, const hsp_dng_meta* m, double scale,
                                 double offset);

/* Classical multi-frame super-resolution (raw_sr.hpp) of frames idx[0..n) with idx[ref_pos] as reference onto a 2x
 * grid; the result stays in the burst (one at a time). cfa: Camera2 layout 0..3. nm: nullable (no model: the
 * robustness noise is estimated from the frames). stats16: verdict (1 gain, 0 no_gain), gain fraction, points, hole
 * fraction, output width, output height, ms grey, register, weights, gather, total, kernel sigma green, kernel sigma red/blue (raw px), 0, 0, 0. frames10
 * (nullable, 10 * n): per frame A[6] (reference raw -> frame raw), model (0 identity, 1 affine, 2 translation,
 * 3 global), tiles used, residual RMS (raw px), mean robustness weight. */
HSP_API int hsp_burst_sr(void* b, const int* idx, int n, int ref_pos, int cfa, const hsp_noise* nm, double* stats16,
                         double* frames10);
/* Parameters of the following hsp_burst_sr calls (raw_sr.hpp SrParams), in order: sigma_g, sigma_g_min, sigma_rb,
 * sigma_rb_min, base_weight, alias_tol, min_gain_fraction, tile; the first n are set, the rest take their defaults
 * (n = 0: all defaults). For experiments on the twin; the app uses the defaults. */
HSP_API int hsp_burst_sr_params(void* b, const double* v, int n);
/* Progress of the running (or last) hsp_burst_sr, 0..100; safe to call from another thread. */
HSP_API int hsp_burst_sr_progress(void* b);
/* Copies the last result (interleaved linear RGB, 3 * out_w * out_h floats) and the reference's own 2x upscale;
 * either pointer may be NULL. */
HSP_API int hsp_burst_sr_get(void* b, float* sr, float* base);
/* Renders the last result and the reference's 2x upscale to 8-bit sRGB PNGs (either path nullable) with one gain for
 * both: white balance wb3, colour matrix ccm9 (row-major, white-balanced camera RGB -> linear sRGB), the gain that
 * puts the 99.5 % luminance of the result at 0.92 (1x .. 8x the sensor range). ppm: pHYs (0: none); text: iTXt
 * "holoscope" (nullable). gain_out (nullable): the gain used. */
HSP_API int hsp_burst_sr_png(void* b, const char* sr_path, const char* base_path, const double* wb3, const double* ccm9,
                             double ppm, const char* text, double* gain_out);
/* Half-resolution sRGB rendering of a linear CFA image (raw_render.hpp): in is w x h floats (w, h even), rgb gets
 * (w/2) x (h/2) x 3 bytes. cfa as Camera2 (0 RGGB .. 3 BGGR); gains4 as COLOR_CORRECTION_GAINS (R, G even rows,
 * G odd rows, B); ccm9 as COLOR_CORRECTION_TRANSFORM, row-major; white: the input value that is display white;
 * compress > 1 maps compress x white to display white (highlights compressed), else values above white clip. */
HSP_API int hsp_render_cfa(const float* in, int w, int h, int cfa, const double* gains4, const double* ccm9,
                           double white, double compress, uint8_t* rgb);
/* hsp_render_cfa of merged slot. white: the reference exposure's clip in merged units (DN above black). hdr != 0
 * compresses so that the merge's clip level (as in hsp_burst_merged_dng) maps to display white; *compress (nullable)
 * gets the factor used (0 without hdr). */
HSP_API int hsp_burst_merged_render(void* b, int slot, int cfa, const double* gains4, const double* ccm9,
                                    double white, int hdr, uint8_t* rgb, double* compress);
/* Full-resolution photo of merged slot (sharpen.hpp): each site white-balanced (gains4) over white, MHC demosaic,
 * then if sigma > 0 the luminance sharpened against a Gaussian PSF of sigma px (its noise and signal spectrum taken
 * from the image), then ccm9 and sRGB. rgb: w x h x 3 bytes. info (nullable, 10 doubles): noise power, prior
 * amplitude A, c = noise / A, the 4 separable weights, demosaic ms, sharpen ms (filter design and luminance), sRGB ms;
 * the sharpening entries are 0 when sigma <= 0. */
HSP_API int hsp_burst_merged_photo(void* b, int slot, int cfa, const double* gains4, const double* ccm9, double white,
                                   double sigma, uint8_t* rgb, double* info);

#ifdef __cplusplus
}
#endif
#endif
