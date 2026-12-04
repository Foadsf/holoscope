// SPDX-License-Identifier: Apache-2.0
#include "holoscope/c_api.h"

#include <cstring>
#include <memory>
#include <string>

#include "holoscope/capture.hpp"
#include "holoscope/focus.hpp"
#include "holoscope/nn.hpp"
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

void* hsp_nn_load(const uint8_t* data, size_t n) {
    if (!data || !n) return nullptr;
    try {
        std::unique_ptr<nn::Model> m(new nn::Model());
        if (!nn::parse_model(data, n, m.get(), nullptr)) return nullptr;
        return m.release();
    } catch (...) {
        return nullptr;
    }
}

int hsp_nn_info(const void* model, int64_t* info4) {
    if (!model || !info4) return HSP_ERR_ARG;
    const nn::Model& m = *static_cast<const nn::Model*>(model);
    info4[0] = m.in_channels;
    info4[1] = m.out_channels;
    info4[2] = m.radius();
    info4[3] = m.macs_per_pixel();
    return HSP_OK;
}

int hsp_nn_run(const void* model, const int16_t* in, int w, int h, int16_t* out, int threads, int tile) {
    if (!model || !in || !out || w <= 0 || h <= 0) return HSP_ERR_ARG;
    return guarded([&] {
        return nn::run_cpu(*static_cast<const nn::Model*>(model), in, w, h, out, threads, tile, nullptr) ? HSP_OK
                                                                                                          : HSP_ERR_INTERNAL;
    });
}

void hsp_nn_free(void* model) { delete static_cast<nn::Model*>(model); }

}  // extern "C"
