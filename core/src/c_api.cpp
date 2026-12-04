// SPDX-License-Identifier: Apache-2.0
#include "holoscope/c_api.h"

#include <cstring>
#include <memory>
#include <string>
#include <vector>

#include "holoscope/capture.hpp"
#include "holoscope/dng.hpp"
#include "holoscope/focus.hpp"
#include "holoscope/image_io.hpp"
#include "holoscope/measure.hpp"
#include "holoscope/parallel.hpp"

using namespace holoscope;

namespace {
template <typename F>
int guarded(F&& f) {
    try {
        return f();
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}
}  // namespace

extern "C" {

int hsp_abi_version(void) { return 1; }

void hsp_set_threads(int threads) {
    if (threads > 0) default_threads() = threads;
}

void* hsp_capture_open(const char* path, const char* library, const char* device_json, const char* session_json,
                       uint64_t create_time_ns, const char* run_id) {
    if (!path) return nullptr;
    try {
        std::unique_ptr<CaptureWriter> w(new CaptureWriter());
        if (!w->open(path, library ? library : "", device_json ? device_json : "{}",
                     session_json ? session_json : "{}", create_time_ns, {{"run_id", run_id ? run_id : ""}}))
            return nullptr;
        return w.release();
    } catch (...) {
        return nullptr;
    }
}

int hsp_capture_write_frame(void* cap, const char* camera_id, const uint8_t* header128, const uint8_t* pixels,
                            uint64_t publish_time_ns) {
    if (!cap || !camera_id || !header128) return HSP_ERR_ARG;
    return guarded([&] {
        FrameHeaderV1 h;
        if (!decode_frame_header(header128, kFrameHeaderBytes, &h)) return HSP_ERR_ARG;
        return static_cast<CaptureWriter*>(cap)->write_frame(camera_id, h, pixels, publish_time_ns) ? HSP_OK
                                                                                                    : HSP_ERR_IO;
    });
}

int hsp_capture_write_sensor(void* cap, const uint8_t* event40, uint64_t publish_time_ns) {
    if (!cap || !event40) return HSP_ERR_ARG;
    return guarded([&] {
        SensorEventV1 e;
        decode_sensor_event(event40, kSensorEventBytes, &e);
        return static_cast<CaptureWriter*>(cap)->write_sensor(e, publish_time_ns) ? HSP_OK : HSP_ERR_IO;
    });
}

int hsp_capture_close(void* cap, const char* stats_json, uint64_t time_ns) {
    if (!cap) return HSP_ERR_ARG;
    std::unique_ptr<CaptureWriter> w(static_cast<CaptureWriter*>(cap));
    return guarded([&] { return w->close(stats_json ? stats_json : "{}", time_ns) ? HSP_OK : HSP_ERR_IO; });
}

int hsp_modified_laplacian(const uint8_t* img, int w, int h, int stride, int32_t* out) {
    if (!img || !out || w <= 0 || h <= 0 || stride < w) return HSP_ERR_ARG;
    return guarded([&] {
        modified_laplacian(img, w, h, stride, out);
        return HSP_OK;
    });
}

double hsp_focus_score(const uint8_t* img, int w, int h, int stride, int x0, int y0, int x1, int y1) {
    if (!img || w <= 0 || h <= 0 || stride < w) return -1.0;
    try {
        return focus_score(img, w, h, stride, x0, y0, x1, y1);
    } catch (...) {
        return -1.0;
    }
}

int hsp_nv21_to_rgb(const uint8_t* y, int y_stride, const uint8_t* vu, int vu_stride, int w, int h, uint8_t* rgb) {
    if (!y || !vu || !rgb || w <= 0 || h <= 0 || y_stride < w || vu_stride < 2 * ((w + 1) / 2)) return HSP_ERR_ARG;
    return guarded([&] {
        nv21_to_rgb(y, y_stride, vu, vu_stride, w, h, rgb);
        return HSP_OK;
    });
}

int hsp_write_png(const char* path, const void* pixels, int w, int h, int channels, int bit_depth,
                  double pixels_per_metre, const char* text, int level) {
    if (!path || !pixels) return HSP_ERR_ARG;
    return guarded([&] {
        PngOptions o;
        o.level = level;
        o.pixels_per_metre = pixels_per_metre;
        if (text) {
            const char* p = text;
            while (*p) {
                std::string k = p;
                p += k.size() + 1;
                std::string v = p;
                p += v.size() + 1;
                o.text.emplace_back(k, v);
            }
        }
        if (w <= 0 || h <= 0 || (channels != 1 && channels != 3) || (bit_depth != 8 && bit_depth != 16))
            return HSP_ERR_ARG;
        return write_png(path, pixels, w, h, channels, bit_depth, o) ? HSP_OK : HSP_ERR_IO;
    });
}

int hsp_png_compressed(void) { return png_compressed() ? 1 : 0; }

namespace {
bool plane_model(const double* p, holoscope::PlaneModel* m) {
    if (!p) return false;
    m->k1 = p[0];
    m->k2 = p[1];
    m->cx = p[2];
    m->cy = p[3];
    m->norm = p[4];
    m->f = p[5];
    m->down[0] = p[6];
    m->down[1] = p[7];
    m->down[2] = p[8];
    m->height_mm = p[9];
    return m->norm > 0 && m->f > 0;
}
}  // namespace

int hsp_plane_map(const double* params, int n, const double* xy_in, double* xy_out) {
    holoscope::PlaneModel m;
    if (!plane_model(params, &m) || n < 0 || (n > 0 && (!xy_in || !xy_out))) return HSP_ERR_ARG;
    for (int i = 0; i < n; ++i) holoscope::to_plane(m, xy_in[2 * i], xy_in[2 * i + 1], &xy_out[2 * i], &xy_out[2 * i + 1]);
    return HSP_OK;
}

double hsp_plane_distance(const double* params, double x0, double y0, double x1, double y1) {
    holoscope::PlaneModel m;
    if (!plane_model(params, &m)) return -1.0;
    return holoscope::plane_distance(m, x0, y0, x1, y1);
}

namespace {
const char* next_str(const char*& p) {
    const char* s = p;
    if (p) p += std::strlen(p) + 1;
    return s ? s : "";
}
}  // namespace

int hsp_write_dng(const char* path, const uint16_t* raw, int w, int h, int64_t row_stride_bytes, const double* nums,
                  const char* strs) {
    if (!path || !raw || !nums || w <= 0 || h <= 0 || row_stride_bytes < 2LL * w) return HSP_ERR_ARG;
    return guarded([&] {
        holoscope::DngMeta m;
        const double* p = nums;
        m.cfa = static_cast<int>(*p++);
        m.white_level = static_cast<int>(*p++);
        for (double& v : m.black_level) v = *p++;
        for (double& v : m.as_shot_neutral) v = *p++;
        for (double& v : m.color_matrix1) v = *p++;
        for (double& v : m.color_matrix2) v = *p++;
        for (double& v : m.forward_matrix1) v = *p++;
        for (double& v : m.forward_matrix2) v = *p++;
        for (double& v : m.camera_calibration1) v = *p++;
        for (double& v : m.camera_calibration2) v = *p++;
        m.illuminant1 = static_cast<int>(*p++);
        m.illuminant2 = static_cast<int>(*p++);
        m.has_forward = *p++ != 0.0;
        m.orientation = static_cast<int>(*p++);
        m.exposure_s = *p++;
        m.f_number = *p++;
        m.focal_length_mm = *p++;
        m.iso = static_cast<int>(*p++);
        const char* q = strs;
        if (q) {
            m.make = next_str(q);
            m.model = next_str(q);
            m.unique_model = next_str(q);
            m.software = next_str(q);
            m.description = next_str(q);
        }
        return holoscope::write_dng(path, raw, w, h, static_cast<size_t>(row_stride_bytes), m) ? HSP_OK : HSP_ERR_IO;
    });
}

int hsp_raw_merge(const uint16_t* const* frames, const int64_t* strides_bytes, int n, int w, int h, int shift,
                  uint16_t* out) {
    if (!frames || !strides_bytes || !out || n <= 0 || w <= 0 || h <= 0) return HSP_ERR_ARG;
    return guarded([&] {
        std::vector<size_t> st(static_cast<size_t>(n));
        for (int i = 0; i < n; ++i) st[static_cast<size_t>(i)] = static_cast<size_t>(strides_bytes[i]);
        return holoscope::raw_merge(frames, st.data(), n, w, h, shift, out, 0) ? HSP_OK : HSP_ERR_ARG;
    });
}

int hsp_camera_down(int sensor_orientation_deg, int back, const double* accel_device3, double* down_cam3) {
    if (!accel_device3 || !down_cam3) return HSP_ERR_ARG;
    return holoscope::camera_down(sensor_orientation_deg, back != 0, accel_device3, down_cam3) ? HSP_OK : HSP_ERR_ARG;
}

}  // extern "C"
