/* holoscope: C ABI of the core. The JNI bridge and the Python tools (ctypes) call only this. No C++ exception
 * crosses it: every entry point catches and returns an error code (negative) or NULL.
 * SPDX-License-Identifier: Apache-2.0 */
#ifndef HOLOSCOPE_C_API_H
#define HOLOSCOPE_C_API_H

#include <stddef.h>
#include <stdint.h>

#if defined(_WIN32)
#if defined(HOLOSCOPE_BUILDING_CAPI)
#define HSP_API __declspec(dllexport)
#else
#define HSP_API __declspec(dllimport)
#endif
#else
#define HSP_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define HSP_OK 0
#define HSP_ERR_ARG (-1)
#define HSP_ERR_IO (-2)
#define HSP_ERR_INTERNAL (-3)

HSP_API int hsp_abi_version(void);
/* Threads used by every call that does not take its own count (0 = hardware count capped at 8). */
HSP_API void hsp_set_threads(int threads);

/* Capture writer: the code the phone runs, also used by the host parity tests. */
HSP_API void* hsp_capture_open(const char* path, const char* library, const char* device_json,
                               const char* session_json, uint64_t create_time_ns, const char* run_id);
HSP_API int hsp_capture_write_frame(void* cap, const char* camera_id, const uint8_t* header128,
                                    const uint8_t* pixels, uint64_t publish_time_ns);
HSP_API int hsp_capture_write_sensor(void* cap, const uint8_t* event40, uint64_t publish_time_ns);
/* Writes stats.json, closes and frees the writer. */
HSP_API int hsp_capture_close(void* cap, const char* stats_json, uint64_t time_ns);

/* Focus measures on 8-bit luma (see focus.hpp). */
HSP_API int hsp_modified_laplacian(const uint8_t* img, int w, int h, int stride, int32_t* out);
HSP_API double hsp_focus_score(const uint8_t* img, int w, int h, int stride, int x0, int y0, int x1, int y1);

/* NV21 to 8-bit RGB (JFIF matrix); rgb has 3*w*h bytes. */
HSP_API int hsp_nv21_to_rgb(const uint8_t* y, int y_stride, const uint8_t* vu, int vu_stride, int w, int h,
                            uint8_t* rgb);
/* PNG of 8- or 16-bit samples (1 or 3 channels). text: "key\0value\0key\0value\0\0" or NULL (iTXt chunks).
 * pixels_per_metre > 0 writes the pHYs scale. */
HSP_API int hsp_write_png(const char* path, const void* pixels, int w, int h, int channels, int bit_depth,
                          double pixels_per_metre, const char* text, int level);
/* 1 when PNG output is zlib-compressed in this build, 0 when it uses stored blocks. */
HSP_API int hsp_png_compressed(void);

/* Object-plane measurement (measure.hpp, docs/MEASURE.md). params: {k1, k2, cx, cy, norm, f, down_x, down_y, down_z,
 * height_mm}. hsp_plane_map maps n image points (xy interleaved) to plane mm; a point whose ray misses the plane
 * gives NaN. */
HSP_API int hsp_plane_map(const double* params, int n, const double* xy_in, double* xy_out);
HSP_API double hsp_plane_distance(const double* params, double x0, double y0, double x1, double y1);
/* Gravity direction in the camera frame from an accelerometer reading (device frame); back: 1 for a back camera. */
HSP_API int hsp_camera_down(int sensor_orientation_deg, int back, const double* accel_device3, double* down_cam3);

/* DNG of a Bayer RAW16 frame (dng.hpp, docs/RAW.md). nums (HSP_DNG_NUMS doubles): cfa, white_level, black_level[4],
 * as_shot_neutral[3], color_matrix1[9], color_matrix2[9], forward_matrix1[9], forward_matrix2[9],
 * camera_calibration1[9], camera_calibration2[9], illuminant1, illuminant2 (0 = none), has_forward, orientation,
 * exposure_s, f_number, focal_length_mm, iso. strs: "make\0model\0unique_model\0software\0description\0". */
#define HSP_DNG_NUMS 71
HSP_API int hsp_write_dng(const char* path, const uint16_t* raw, int w, int h, int64_t row_stride_bytes,
                          const double* nums, const char* strs);
/* Exact integer mean of n aligned RAW16 frames, scaled by 2^shift: out = (sum * 2^shift + n/2) / n. */
HSP_API int hsp_raw_merge(const uint16_t* const* frames, const int64_t* strides_bytes, int n, int w, int h, int shift,
                          uint16_t* out);

#ifdef __cplusplus
}
#endif
#endif
