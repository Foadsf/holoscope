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

#ifdef __cplusplus
}
#endif
#endif
