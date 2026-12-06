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

/* Deterministic integer NN engine (holoscope/nn.hpp, docs/NN_FORMAT.md). hsp_nn_load validates the model file
 * (CRC, structure, overflow proof) and returns NULL if it is invalid. Tensors are planar CHW int16. hsp_nn_info
 * fills {in_channels, out_channels, radius, macs_per_pixel}. tile 0 = default; threads 0 = hsp_set_threads value. */
HSP_API void* hsp_nn_load(const uint8_t* data, size_t n);
HSP_API int hsp_nn_info(const void* model, int64_t* info4);
HSP_API int hsp_nn_run(const void* model, const int16_t* in, int w, int h, int16_t* out, int threads, int tile);
HSP_API void hsp_nn_free(void* model);

/* Depth from focus (topo_dff.hpp): stream slices in focus order, then finish once. The grid is
 * ceil(w/stride) x ceil(h/stride) cells; the all-in-focus image and slice index are w x h. Any output may be NULL. */
HSP_API void* hsp_dff_create(int w, int h, int stride, int window_r, int aif_r, int fit_half, double threshold,
                             double rel_noise, double min_ratio, double min_z);
HSP_API int hsp_dff_add_slice(void* dff, const uint8_t* luma, int stride, double focus_d, double scale, double tx,
                              double ty);
HSP_API int hsp_dff_grid_size(void* dff, int* grid_w, int* grid_h);
/* The image size the handle was created with: every slice is read as h rows of w bytes. */
HSP_API int hsp_dff_image_size(void* dff, int* w, int* h);
HSP_API int hsp_dff_finish(void* dff, float* depth_d, float* sigma_d, float* peak, uint8_t* flags, uint8_t* aif,
                           uint8_t* index, double* noise_floor);
HSP_API void hsp_dff_free(void* dff);
/* The same with chroma (NV21 VU, half resolution) on every slice: the all-in-focus image in colour. aif_vu has
 * 2*ceil(w/2)*ceil(h/2) bytes; the other outputs are bit-identical to the luma-only calls. */
HSP_API int hsp_dff_add_slice_vu(void* dff, const uint8_t* luma, int stride, const uint8_t* vu, int vu_stride,
                                 double focus_d, double scale, double tx, double ty);
HSP_API int hsp_dff_finish_vu(void* dff, float* depth_d, float* sigma_d, float* peak, uint8_t* flags, uint8_t* aif,
                              uint8_t* aif_vu, uint8_t* index, double* noise_floor);

/* NV21 to 8-bit RGB (JFIF matrix); rgb has 3*w*h bytes. */
HSP_API int hsp_nv21_to_rgb(const uint8_t* y, int y_stride, const uint8_t* vu, int vu_stride, int w, int h,
                            uint8_t* rgb);
/* PNG of 8- or 16-bit samples (1 or 3 channels). text: "key\0value\0key\0value\0\0" or NULL (iTXt chunks).
 * pixels_per_metre > 0 writes the pHYs scale. */
HSP_API int hsp_write_png(const char* path, const void* pixels, int w, int h, int channels, int bit_depth,
                          double pixels_per_metre, const char* text, int level);
/* 1 when PNG output is zlib-compressed in this build, 0 when it uses stored blocks. */
HSP_API int hsp_png_compressed(void);

/* Multi-view depth (topo_mv/micro.hpp): z-depth in metres (0 = none) of view \ref among n views of w x h luma (row
 * stride w), each with fx, fy, cx, cy (K4, n x 4), camera-to-world rotation (R9, n x 9, row-major) and centre (C3,
 * n x 3). Sources are the other views listed in sources. Returns the valid pixel count, or a negative error. */
HSP_API int hsp_mv_depth(int w, int h, int n, const uint8_t* const* images, const double* K4, const double* R9,
                         const double* C3, int ref, const int* sources, int num_sources, double depth_min,
                         double depth_max, int num_depths, int levels, int speckle_px, float* depth_out);
/* Multi-view poses (topo_mv/micro.hpp, the pose stage of holoscan-core): n frames of w x h luma (stride w) with
 * first-row exposure start (ns, IMU clock), exposure and readout skew (s); gyro (rad/s) and accelerometer (m/s^2)
 * samples in the camera frame; K4 = fx, fy, cx, cy. Writes per frame the gravity-aligned camera-to-world rotation
 * at the frame's anchor (R9_out, n x 9 row-major) and centre (C3_out, n x 3, metres), and info_out[6] = BA rms px,
 * inlier ratio, metric scale s, its sigma, tracks, loose scale. Returns HSP_OK or an error. */
HSP_API int hsp_mv_poses(int w, int h, int n, const uint8_t* const* images, const int64_t* t_sensor_ns,
                         const double* exposure_s, const double* skew_s, int n_gyro, const int64_t* t_gyro,
                         const double* gyro3, int n_acc, const int64_t* t_acc, const double* acc3, const double* K4,
                         int vi_outer, double* R9_out, double* C3_out, double* info_out);
/* Object-plane measurement (measure.hpp, docs/MEASURE.md). params: {k1, k2, cx, cy, norm, f, down_x, down_y, down_z,
 * height_mm}. hsp_plane_map maps n image points (xy interleaved) to plane mm; a point whose ray misses the plane
 * gives NaN. */
HSP_API int hsp_plane_map(const double* params, int n, const double* xy_in, double* xy_out);
HSP_API double hsp_plane_distance(const double* params, double x0, double y0, double x1, double y1);
/* Gravity direction in the camera frame from an accelerometer reading (device frame); back: 1 for a back camera. */
HSP_API int hsp_camera_down(int sensor_orientation_deg, int back, const double* accel_device3, double* down_cam3);

#ifdef __cplusplus
}
#endif
#endif
