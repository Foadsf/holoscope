// SPDX-License-Identifier: Apache-2.0
#include "holoscope/c_api.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

#include "holoscope/capture.hpp"
#include "holoscope/focus.hpp"
#include "holoscope/nn.hpp"
#include "holoscope/image_io.hpp"
#include "holoscope/measure.hpp"
#include "holoscope/parallel.hpp"
#include "holoscope/topo_dff.hpp"
#include "holoscope/topo_mv/micro.hpp"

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

void hsp_set_threads(int threads) { set_default_threads(threads); }  // 0: back to the hardware count (c_api.h)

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

namespace {
struct DffHandle {
    DepthFromFocus dff;
    bool finished = false;
    DffHandle(int w, int h, const DffParams& p) : dff(w, h, p) {}
};
}  // namespace

extern "C" {

void* hsp_dff_create(int w, int h, int stride, int window_r, int aif_r, int fit_half, double threshold,
                     double rel_noise, double min_ratio, double min_z) {
    if (w <= 0 || h <= 0 || stride <= 0 || window_r < 0 || aif_r < 0 || fit_half < 1 || fit_half > 8 ||
        !(threshold >= 0.0 && threshold < 1.0) || !(rel_noise >= 0.0) || !(min_ratio >= 1.0) || !(min_z >= 0.0))
        return nullptr;
    try {
        DffParams p;
        p.stride = stride;
        p.window_r = std::min(window_r, kDffMaxRadius);  // the constructor clamps as well; keep the cap visible here
        p.aif_r = std::min(aif_r, kDffMaxRadius);
        p.fit_half = fit_half;
        p.threshold = threshold;
        p.rel_noise = rel_noise;
        p.min_ratio = min_ratio;
        p.min_z = min_z;
        return new DffHandle(w, h, p);
    } catch (...) {
        return nullptr;
    }
}

int hsp_dff_add_slice(void* dff, const uint8_t* luma, int stride, double focus_d, double scale, double tx,
                      double ty) {
    if (!dff || !luma) return HSP_ERR_ARG;
    return guarded([&] {
        auto* hd = static_cast<DffHandle*>(dff);
        if (hd->finished) return HSP_ERR_ARG;
        DffSliceXform xf;
        xf.scale = scale;
        xf.tx = tx;
        xf.ty = ty;
        return hd->dff.add_slice(luma, stride, focus_d, xf) ? HSP_OK : HSP_ERR_ARG;
    });
}

int hsp_dff_add_slice_vu(void* dff, const uint8_t* luma, int stride, const uint8_t* vu, int vu_stride, double focus_d,
                         double scale, double tx, double ty) {
    if (!dff || !luma || !vu) return HSP_ERR_ARG;
    return guarded([&] {
        auto* hd = static_cast<DffHandle*>(dff);
        if (hd->finished) return HSP_ERR_ARG;
        DffSliceXform xf;
        xf.scale = scale;
        xf.tx = tx;
        xf.ty = ty;
        return hd->dff.add_slice(luma, stride, focus_d, xf, 0, vu, vu_stride) ? HSP_OK : HSP_ERR_ARG;
    });
}

int hsp_dff_grid_size(void* dff, int* grid_w, int* grid_h) {
    if (!dff || !grid_w || !grid_h) return HSP_ERR_ARG;
    auto* hd = static_cast<DffHandle*>(dff);
    *grid_w = hd->dff.grid_w();
    *grid_h = hd->dff.grid_h();
    return HSP_OK;
}

int hsp_dff_image_size(void* dff, int* w, int* h) {
    if (!dff || !w || !h) return HSP_ERR_ARG;
    auto* hd = static_cast<DffHandle*>(dff);
    *w = hd->dff.width();
    *h = hd->dff.height();
    return HSP_OK;
}

int hsp_dff_finish(void* dff, float* depth_d, float* sigma_d, float* peak, uint8_t* flags, uint8_t* aif,
                   uint8_t* index, double* noise_floor) {
    return hsp_dff_finish_vu(dff, depth_d, sigma_d, peak, flags, aif, nullptr, index, noise_floor);
}

int hsp_dff_finish_vu(void* dff, float* depth_d, float* sigma_d, float* peak, uint8_t* flags, uint8_t* aif,
                      uint8_t* aif_vu, uint8_t* index, double* noise_floor) {
    if (!dff) return HSP_ERR_ARG;
    return guarded([&] {
        auto* hd = static_cast<DffHandle*>(dff);
        if (hd->finished) return HSP_ERR_ARG;
        hd->finished = true;
        const DffResult r = hd->dff.finish();
        auto put = [](const auto& v, auto* out) {
            if (out) std::copy(v.begin(), v.end(), out);
        };
        put(r.depth_d, depth_d);
        put(r.sigma_d, sigma_d);
        put(r.peak, peak);
        put(r.flags, flags);
        put(r.aif, aif);
        put(r.aif_vu, aif_vu);  // empty (nothing written) when the slices had no chroma
        put(r.index, index);
        if (noise_floor) *noise_floor = r.noise_floor;
        return HSP_OK;
    });
}

int hsp_nv21_to_rgb(const uint8_t* y, int y_stride, const uint8_t* vu, int vu_stride, int w, int h, uint8_t* rgb) {
    if (!y || !vu || !rgb || w <= 0 || h <= 0 || y_stride < w || vu_stride < 2 * ((w + 1) / 2)) return HSP_ERR_ARG;
    return guarded([&] {
        nv21_to_rgb(y, y_stride, vu, vu_stride, w, h, rgb);
        return HSP_OK;
    });
}

void hsp_dff_free(void* dff) { delete static_cast<DffHandle*>(dff); }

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

int hsp_camera_down(int sensor_orientation_deg, int back, const double* accel_device3, double* down_cam3) {
    if (!accel_device3 || !down_cam3) return HSP_ERR_ARG;
    return holoscope::camera_down(sensor_orientation_deg, back != 0, accel_device3, down_cam3) ? HSP_OK : HSP_ERR_ARG;
}

}  // extern "C"

namespace {
// fx, fy > 0 and every entry finite: fx = 0 made the tracker's rotation prediction NaN (issue #90).
bool mv_intrinsics_ok(const double* K4) {
    return K4[0] > 0 && K4[1] > 0 && std::isfinite(K4[0]) && std::isfinite(K4[1]) && std::isfinite(K4[2]) &&
           std::isfinite(K4[3]);
}
}  // namespace

extern "C" int hsp_mv_depth(int w, int h, int n, const uint8_t* const* images, const double* K4, const double* R9,
                            const double* C3, int ref, const int* sources, int num_sources, double depth_min,
                            double depth_max, int num_depths, int levels, int speckle_px, float* depth_out) {
    if (w <= 0 || h <= 0 || n < 2 || !images || !K4 || !R9 || !C3 || !sources || num_sources < 1 || !depth_out ||
        ref < 0 || ref >= n || !(depth_min > 0.0) || !(depth_max > depth_min) || num_depths < 2 || levels < 1)
        return HSP_ERR_ARG;
    if (!mv_intrinsics_ok(K4 + 4 * ref)) return HSP_ERR_ARG;
    for (int k = 0; k < num_sources; ++k)
        if (sources[k] >= 0 && sources[k] < n && !mv_intrinsics_ok(K4 + 4 * sources[k])) return HSP_ERR_ARG;
    return guarded([&] {
        auto view = [&](int i) {
            holoscope_mv::MvView v;
            v.image = images[i];
            v.width = w;
            v.height = h;
            v.stride = w;
            v.fx = K4[4 * i];
            v.fy = K4[4 * i + 1];
            v.cx = K4[4 * i + 2];
            v.cy = K4[4 * i + 3];
            std::copy(R9 + 9 * i, R9 + 9 * i + 9, v.R);
            std::copy(C3 + 3 * i, C3 + 3 * i + 3, v.C);
            return v;
        };
        std::vector<holoscope_mv::MvView> srcs;
        for (int k = 0; k < num_sources; ++k) {
            if (sources[k] < 0 || sources[k] >= n || sources[k] == ref || !images[sources[k]]) return HSP_ERR_ARG;
            srcs.push_back(view(sources[k]));
        }
        if (!images[ref]) return HSP_ERR_ARG;
        holoscope_mv::MvDepthParams p;
        p.depth_min = depth_min;
        p.depth_max = depth_max;
        p.num_depths = num_depths;
        p.levels = levels;
        p.speckle_px = speckle_px;
        const int got = holoscope_mv::mv_depth(view(ref), srcs.data(), num_sources, p, depth_out, nullptr);
        return got < 0 ? HSP_ERR_INTERNAL : got;
    });
}

extern "C" int hsp_mv_poses(int w, int h, int n, const uint8_t* const* images, const int64_t* t_sensor_ns,
                            const double* exposure_s, const double* skew_s, int n_gyro, const int64_t* t_gyro,
                            const double* gyro3, int n_acc, const int64_t* t_acc, const double* acc3,
                            const double* K4, int vi_outer, double* R9_out, double* C3_out, double* info_out) {
    if (w <= 0 || h <= 0 || n < 3 || !images || !t_sensor_ns || !exposure_s || !skew_s || n_gyro < 10 || !t_gyro ||
        !gyro3 || n_acc < 10 || !t_acc || !acc3 || !K4 || !R9_out || !C3_out)
        return HSP_ERR_ARG;
    if (h < 2 || !mv_intrinsics_ok(K4)) return HSP_ERR_ARG;  // the row time divides by h - 1
    return guarded([&] {
        using namespace holoscope_mv;
        std::vector<MvFrame> frames(n);
        for (int i = 0; i < n; ++i) {
            if (!images[i]) return HSP_ERR_ARG;
            frames[i].image = GrayImage{images[i], w, h, w};
            frames[i].t_sensor_ns = t_sensor_ns[i];
            frames[i].exposure_s = exposure_s[i];
            frames[i].skew_s = skew_s[i];
        }
        MvImu g, a;
        for (int i = 0; i < n_gyro; ++i) {
            g.t_ns.push_back(t_gyro[i]);
            g.v.push_back(v3(gyro3[3 * i], gyro3[3 * i + 1], gyro3[3 * i + 2]));
        }
        for (int i = 0; i < n_acc; ++i) {
            a.t_ns.push_back(t_acc[i]);
            a.v.push_back(v3(acc3[3 * i], acc3[3 * i + 1], acc3[3 * i + 2]));
        }
        Intrinsics K;
        K.fx = K4[0];
        K.fy = K4[1];
        K.cx = K4[2];
        K.cy = K4[3];
        MvPoseOptions opt;
        opt.vi_outer = vi_outer;
        MvPoses pr;
        std::string err;
        if (!mv_poses(frames, g, a, K, opt, &pr, &err)) return HSP_ERR_INTERNAL;
        for (int i = 0; i < n; ++i) {
            std::copy(pr.R_wc[i].begin(), pr.R_wc[i].end(), R9_out + 9 * i);
            for (int k = 0; k < 3; ++k) C3_out[3 * i + k] = pr.p_wc[i][k];
        }
        if (info_out) {
            info_out[0] = pr.sfm.rms_px;
            info_out[1] = pr.sfm.inlier_ratio;
            info_out[2] = pr.scale.s;
            info_out[3] = pr.scale.sigma_s;
            info_out[4] = pr.sfm.tracks.n_tracks;
            info_out[5] = pr.scale_loose;
        }
        return HSP_OK;
    });
}
