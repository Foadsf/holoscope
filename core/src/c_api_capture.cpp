// holoscope: C ABI of the capture engine (c_api_capture.h).
// SPDX-License-Identifier: Apache-2.0
#include "holoscope/c_api_capture.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <exception>
#include <memory>
#include <new>
#include <vector>

#include <mutex>
#include <string>

#include <atomic>

#include "holoscope/dng.hpp"
#include "holoscope/image_io.hpp"
#include "holoscope/raw_merge.hpp"
#include "holoscope/sharpen.hpp"
#include "holoscope/raw_sr.hpp"
#include "holoscope/raw_render.hpp"
#if defined(HOLOSCOPE_HAS_VK)
#include "merge_vk.hpp"
#endif

using namespace holoscope;

namespace {

void put_str(const std::string& s, char* buf, int cap) {
    if (!buf || cap <= 0) return;
    const size_t n = std::min(s.size(), static_cast<size_t>(cap - 1));
    std::memcpy(buf, s.data(), n);
    buf[n] = 0;
}

#if defined(HOLOSCOPE_HAS_VK)
// One Vulkan device for the process; the merge holds the lock (its buffers are kept between merges).
std::mutex g_vk_mu;
std::unique_ptr<VkCompute> g_vk;
bool g_vk_tried = false;
std::string g_vk_err;
VkCompute* vk_locked() {
    if (!g_vk_tried) {
        g_vk_tried = true;
        g_vk = VkCompute::create(&g_vk_err);
    }
    return g_vk.get();
}
#endif

struct Frame {
    std::vector<uint16_t> px;
    float black[4] = {0, 0, 0, 0};
    double exposure_s = 0;
    int iso = 0;
};

struct Merged {
    std::vector<float> v;
    double clip = 0;
    MergeStats st;
    std::string why;  // why the CPU ran on a build with the GPU path
};

struct SrResult {
    std::vector<float> rgb, base;
    SrStats st;
    double min_black = 0;
    std::atomic<int> progress{0};
    SrParams params;  // hsp_burst_sr_params; defaults otherwise
};

struct Burst {
    int w = 0, h = 0, white = 0;
    std::vector<Frame> frames;
    Merged merged[8];
    SrResult sr;
};

Burst* B(void* b) { return static_cast<Burst*>(b); }

const char* s(const char* p) { return p ? p : ""; }

DngMeta to_meta(const hsp_dng_meta& m) {
    DngMeta d;
    d.width = m.width;
    d.height = m.height;
    d.cfa = m.cfa;
    for (int i = 0; i < 4; ++i) d.black[i] = m.black[i];
    d.white = m.white;
    for (int i = 0; i < 9; ++i) {
        d.color_matrix1[i] = m.color_matrix1[i];
        d.color_matrix2[i] = m.color_matrix2[i];
        d.forward_matrix1[i] = m.forward_matrix1[i];
        d.forward_matrix2[i] = m.forward_matrix2[i];
        d.calibration1[i] = m.calibration1[i];
        d.calibration2[i] = m.calibration2[i];
    }
    d.illuminant1 = m.illuminant1;
    d.illuminant2 = m.illuminant2;
    d.has_matrix2 = m.has_matrix2 != 0;
    d.has_forward = m.has_forward != 0;
    for (int i = 0; i < 3; ++i) d.as_shot_neutral[i] = m.as_shot_neutral[i];
    d.orientation = m.orientation;
    d.exposure_s = m.exposure_s;
    d.fnumber = m.fnumber;
    d.focal_mm = m.focal_mm;
    d.iso = m.iso;
    d.baseline_exposure = m.baseline_exposure;
    d.noise_n = m.noise_n == 3 ? 3 : 0;
    for (int i = 0; i < 6; ++i) d.noise_profile[i] = m.noise_profile[i];
    d.make = s(m.make);
    d.model = s(m.model);
    d.unique_model = s(m.unique_model);
    d.software = s(m.software);
    d.datetime = s(m.datetime);
    d.description = s(m.description);
    return d;
}

RawFrame view(const Burst& b, int i) {
    const Frame& f = b.frames[static_cast<size_t>(i)];
    RawFrame r;
    r.data = f.px.data();
    r.stride = b.w;
    for (int k = 0; k < 4; ++k) r.black[k] = f.black[k];
    r.exposure_s = f.exposure_s;
    r.iso = f.iso;
    return r;
}

bool valid_frame(const Burst* b, int i) {
    return b && i >= 0 && i < static_cast<int>(b->frames.size()) && !b->frames[static_cast<size_t>(i)].px.empty();
}

}  // namespace

extern "C" {

int hsp_capture_abi(void) { return HSP_CAPTURE_ABI; }

int hsp_dng_write(const char* path, const uint16_t* pixels, int stride, const hsp_dng_meta* m) {
    if (!path || !pixels || !m) return HSP_ERR_ARG;
    try {
        return dng_write(path, pixels, stride, to_meta(*m)) ? HSP_OK : HSP_ERR_IO;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_dng_encode(const uint16_t* pixels, int stride, const hsp_dng_meta* m, uint8_t* out, size_t cap, size_t* len) {
    if (!pixels || !m || !len) return HSP_ERR_ARG;
    try {
        std::vector<uint8_t> buf;
        if (!dng_encode(pixels, stride, to_meta(*m), buf)) return HSP_ERR_ARG;
        *len = buf.size();
        if (out) std::memcpy(out, buf.data(), std::min(cap, buf.size()));
        return HSP_OK;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

void* hsp_burst_new(int w, int h, int white) {
    if (w < 4 || h < 4 || (w & 1) || (h & 1) || white <= 2) return nullptr;
    try {
        auto* b = new Burst;
        b->w = w;
        b->h = h;
        b->white = white;
        return b;
    } catch (...) {
        return nullptr;
    }
}

void hsp_burst_free(void* b) { delete B(b); }

int hsp_burst_add(void* bp, const uint16_t* pixels, int stride, const float* black4, double exposure_s, int iso) {
    Burst* b = B(bp);
    if (!b || !pixels || stride < b->w || !std::isfinite(exposure_s)) return HSP_ERR_ARG;
    if (black4)
        for (int k = 0; k < 4; ++k)
            if (!std::isfinite(black4[k])) return HSP_ERR_ARG;  // non-finite black/exposure is UB in make_plan (CO-8)
    try {
        Frame f;
        f.px.resize(static_cast<size_t>(b->w) * b->h);
        for (int y = 0; y < b->h; ++y)
            std::memcpy(f.px.data() + static_cast<size_t>(y) * b->w, pixels + static_cast<size_t>(y) * stride,
                        static_cast<size_t>(b->w) * sizeof(uint16_t));
        for (int k = 0; k < 4; ++k) f.black[k] = black4 ? black4[k] : 0.0f;
        f.exposure_s = exposure_s;
        f.iso = iso;
        b->frames.push_back(std::move(f));
        return static_cast<int>(b->frames.size()) - 1;
    } catch (const std::bad_alloc&) {
        return HSP_ERR_INTERNAL;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_burst_count(void* b) { return b ? static_cast<int>(B(b)->frames.size()) : HSP_ERR_ARG; }

int hsp_burst_width(void* b) { return b ? B(b)->w : HSP_ERR_ARG; }

int hsp_burst_height(void* b) { return b ? B(b)->h : HSP_ERR_ARG; }

const uint16_t* hsp_burst_frame(void* b, int i) {
    return valid_frame(B(b), i) ? B(b)->frames[static_cast<size_t>(i)].px.data() : nullptr;
}

int hsp_burst_drop(void* b, int i) {
    if (!B(b) || i < 0 || i >= static_cast<int>(B(b)->frames.size())) return HSP_ERR_ARG;
    std::vector<uint16_t>().swap(B(b)->frames[static_cast<size_t>(i)].px);
    return HSP_OK;
}

int hsp_burst_frame_stats(void* bp, int i, double* st) {
    Burst* b = B(bp);
    if (!valid_frame(b, i) || !st) return HSP_ERR_ARG;
    const Frame& f = b->frames[static_cast<size_t>(i)];
    double sum[4] = {0, 0, 0, 0}, all = 0;
    int64_t clip = 0;
    int mn = 65535, mx = 0;
    for (int y = 0; y < b->h; ++y) {
        const uint16_t* r = f.px.data() + static_cast<size_t>(y) * b->w;
        double rs[2] = {0, 0};
        for (int x = 0; x < b->w; ++x) {
            rs[x & 1] += r[x];
            if (r[x] >= b->white - 2) ++clip;
            mn = std::min<int>(mn, r[x]);
            mx = std::max<int>(mx, r[x]);
        }
        sum[((y & 1) << 1) | 0] += rs[0];
        sum[((y & 1) << 1) | 1] += rs[1];
    }
    const double n4 = static_cast<double>(b->w) * b->h / 4.0;
    for (int k = 0; k < 4; ++k) {
        st[k] = sum[k] / n4 - f.black[k];
        all += st[k];
    }
    st[4] = static_cast<double>(clip) / (static_cast<double>(b->w) * b->h);
    st[5] = all / 4.0;
    st[6] = mn;
    st[7] = mx;
    return HSP_OK;
}

int hsp_burst_frame_dng(void* bp, int i, const char* path, const hsp_dng_meta* m) {
    Burst* b = B(bp);
    if (!valid_frame(b, i) || !path || !m || m->width != b->w || m->height != b->h) return HSP_ERR_ARG;
    try {
        return dng_write(path, b->frames[static_cast<size_t>(i)].px.data(), b->w, to_meta(*m)) ? HSP_OK : HSP_ERR_IO;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_burst_ptc(void* bp, int i, int j, int tile, double* mean, double* var, int cap) {
    Burst* b = B(bp);
    if (!valid_frame(b, i) || !valid_frame(b, j) || cap < 0) return HSP_ERR_ARG;
    try {
        std::vector<double> m, v;
        const int n = ptc_pair(view(*b, i), view(*b, j), b->w, b->h, b->white, tile, m, v);
        for (int k = 0; k < std::min(n, cap); ++k) {
            if (mean) mean[k] = m[static_cast<size_t>(k)];
            if (var) var[k] = v[static_cast<size_t>(k)];
        }
        return n;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_fit_ptc(const double* mean, const double* var, int n, int bins, double* out4) {
    if (!mean || !var || n < 0 || !out4) return HSP_ERR_ARG;
    try {
        const LineFit f = fit_ptc(std::vector<double>(mean, mean + n), std::vector<double>(var, var + n), bins);
        out4[0] = f.slope;
        out4[1] = f.intercept;
        out4[2] = f.bins;
        out4[3] = f.rms_rel;
        return f.bins > 0 ? HSP_OK : HSP_ERR_ARG;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_fit_noise(const double* iso, const double* slope, const double* intercept, int n, hsp_noise* out) {
    if (!iso || !slope || !intercept || n <= 0 || !out) return HSP_ERR_ARG;
    try {
        const NoiseModel m = fit_noise_model(std::vector<double>(iso, iso + n), std::vector<double>(slope, slope + n),
                                             std::vector<double>(intercept, intercept + n));
        out->shot_per_iso = m.shot_per_iso;
        out->read_per_iso2 = m.read_per_iso2;
        out->read_floor = m.read_floor;
        return HSP_OK;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_burst_merge(void* bp, int slot, const int* idx, int n, int ref_pos, const hsp_noise* nm, int align,
                    double* stats8, int* offsets) {
    Burst* b = B(bp);
    if (!b || slot < 0 || slot >= 8 || !idx || n < 1 || ref_pos < 0 || ref_pos >= n) return HSP_ERR_ARG;
    for (int k = 0; k < n; ++k)
        if (!valid_frame(b, idx[k])) return HSP_ERR_ARG;
    try {
        const auto t0 = std::chrono::steady_clock::now();
        std::vector<RawFrame> fr;
        for (int k = 0; k < n; ++k) fr.push_back(view(*b, idx[k]));
        NoiseModel m;
        if (nm) {
            m.shot_per_iso = nm->shot_per_iso;
            m.read_per_iso2 = nm->read_per_iso2;
            m.read_floor = nm->read_floor;
        }
        MergeParams p;
        p.ref = ref_pos;
        p.align = align != 0;
        Merged& out = b->merged[slot];
        out.st = MergeStats();
        out.why.clear();
        MergeStats& st = out.st;
#if defined(HOLOSCOPE_HAS_VK)
        {
            std::lock_guard<std::mutex> lk(g_vk_mu);
            VkCompute* vk = vk_locked();
            if (!vk) out.why = "no Vulkan device: " + g_vk_err;
            if (!merge_raw_best(vk, fr, b->w, b->h, b->white, m, p, out.v, nullptr, &st, vk ? &out.why : nullptr))
                return HSP_ERR_ARG;
        }
#else
        if (!merge_raw(fr, b->w, b->h, b->white, m, p, out.v, nullptr, &st)) return HSP_ERR_ARG;
#endif
        const double ref_e = fr[static_cast<size_t>(ref_pos)].exposure_s * fr[static_cast<size_t>(ref_pos)].iso;
        double gmin = 1.0, bmin = 1e30;
        for (const auto& f : fr) {
            const double e = f.exposure_s * f.iso;
            if (ref_e > 0 && e > 0) gmin = std::min(gmin, e / ref_e);
            for (int k = 0; k < 4; ++k) bmin = std::min(bmin, static_cast<double>(f.black[k]));
        }
        out.clip = (b->white - bmin) / gmin;
        const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        if (stats8) {
            stats8[0] = st.mean_weight;
            stats8[1] = st.rejected_fraction;
            stats8[2] = static_cast<double>(st.clipped_out);
            stats8[3] = st.default_noise ? 1 : 0;
            stats8[4] = st.tiles_x;
            stats8[5] = st.tiles_y;
            stats8[6] = ms;
            stats8[7] = 0;
        }
        if (offsets)
            for (int k = 0; k < n; ++k) {
                offsets[2 * k] = 2 * st.global_dx[static_cast<size_t>(k)];
                offsets[2 * k + 1] = 2 * st.global_dy[static_cast<size_t>(k)];
            }
        return HSP_OK;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_merge_prepare(int w, int h, int n, char* info, int cap) {
#if defined(HOLOSCOPE_HAS_VK)
    try {
        std::lock_guard<std::mutex> lk(g_vk_mu);
        VkCompute* vk = vk_locked();
        if (!vk) {
            put_str("no Vulkan device: " + g_vk_err, info, cap);
            return HSP_ERR_ARG;
        }
        std::string err;
        if (!vk_merge_prepare(*vk, w, h, n, &err)) {
            put_str(err, info, cap);
            return HSP_ERR_ARG;
        }
        put_str(vk->device_name(), info, cap);
        return HSP_OK;
    } catch (...) {
        put_str("exception", info, cap);
        return HSP_ERR_INTERNAL;
    }
#else
    (void)w;
    (void)h;
    (void)n;
    put_str("built without Vulkan", info, cap);
    return HSP_ERR_ARG;
#endif
}

int hsp_burst_merge_info(void* bp, int slot, double* t8, char* why, int cap) {
    Burst* b = B(bp);
    if (!b || slot < 0 || slot >= 8 || !t8) return HSP_ERR_ARG;
    const Merged& m = b->merged[slot];
    const MergeStats& s = m.st;
    const double v[8] = {s.backend == "vulkan" ? 1.0 : 0.0, s.ms_grey, s.ms_align, s.ms_global,
                         s.ms_weights, s.ms_merge, s.ms_gpu, s.ms_gpu_io};
    std::memcpy(t8, v, sizeof(v));
    put_str(m.why, why, cap);
    return HSP_OK;
}

int hsp_burst_merged(void* bp, int slot, float* out) {
    Burst* b = B(bp);
    if (!b || slot < 0 || slot >= 8 || !out || b->merged[slot].v.empty()) return HSP_ERR_ARG;
    std::memcpy(out, b->merged[slot].v.data(), b->merged[slot].v.size() * sizeof(float));
    return HSP_OK;
}

int hsp_burst_merged_dng(void* bp, int slot, const char* path, const hsp_dng_meta* m, double scale, double offset) {
    Burst* b = B(bp);
    if (!b || slot < 0 || slot >= 8 || !path || !m || b->merged[slot].v.empty() || !(scale > 0)) return HSP_ERR_ARG;
    if (m->width != b->w || m->height != b->h) return HSP_ERR_ARG;
    try {
        const Merged& mg = b->merged[slot];
        std::vector<uint16_t> px(mg.v.size());
        for (size_t k = 0; k < px.size(); ++k) {
            const double v = std::floor(static_cast<double>(mg.v[k]) * scale + offset + 0.5);
            px[k] = static_cast<uint16_t>(std::min(65535.0, std::max(0.0, v)));
        }
        DngMeta d = to_meta(*m);
        for (int k = 0; k < 4; ++k) d.black[k] = offset;
        d.white = std::min(65535.0, std::floor(mg.clip * scale + offset + 0.5));
        return dng_write(path, px.data(), b->w, d) ? HSP_OK : HSP_ERR_IO;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_burst_sr(void* bp, const int* idx, int n, int ref_pos, int cfa, const hsp_noise* nm, double* stats16,
                 double* frames10) {
    Burst* b = B(bp);
    if (!b || !idx || n < 1 || ref_pos < 0 || ref_pos >= n || cfa_colour(cfa, 0) < 0) return HSP_ERR_ARG;
    for (int k = 0; k < n; ++k)
        if (!valid_frame(b, idx[k])) return HSP_ERR_ARG;
    try {
        const auto t0 = std::chrono::steady_clock::now();
        std::vector<RawFrame> fr;
        double bmin = 1e30;
        for (int k = 0; k < n; ++k) {
            fr.push_back(view(*b, idx[k]));
            for (int c = 0; c < 4; ++c) bmin = std::min(bmin, static_cast<double>(fr.back().black[c]));
        }
        NoiseModel m;
        if (nm) {
            m.shot_per_iso = nm->shot_per_iso;
            m.read_per_iso2 = nm->read_per_iso2;
            m.read_floor = nm->read_floor;
        }
        SrResult& out = b->sr;
        out.rgb.clear();
        out.base.clear();
        out.min_black = bmin;
        SrParams p = out.params;
        p.ref = ref_pos;
        p.progress = &out.progress;
        if (!super_res(fr, b->w, b->h, b->white, cfa, m, p, out.rgb, &out.base, &out.st)) return HSP_ERR_ARG;
        const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        const SrStats& s = out.st;
        if (stats16) {
            const double v[16] = {s.gain ? 1.0 : 0.0, s.gain_fraction, static_cast<double>(s.points), s.hole_fraction,
                                  static_cast<double>(s.out_w), static_cast<double>(s.out_h), s.ms_grey, s.ms_register,
                                  s.ms_weights, s.ms_gather, ms, s.sigma_g, s.sigma_rb, 0, 0, 0};
            std::memcpy(stats16, v, sizeof(v));
        }
        if (frames10)
            for (int k = 0; k < n; ++k) {
                const SrFrame& f = s.frames[static_cast<size_t>(k)];
                double* o = frames10 + 10 * k;
                for (int a = 0; a < 6; ++a) o[a] = f.A[a];
                o[6] = f.model == "identity" ? 0 : f.model == "affine" ? 1 : f.model == "translation" ? 2 : 3;
                o[7] = f.tiles_used;
                o[8] = f.resid_rms;
                o[9] = f.mean_weight;
            }
        return HSP_OK;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_render_cfa(const float* in, int w, int h, int cfa, const double* gains4, const double* ccm9, double white,
                   double compress, uint8_t* rgb) {
    if (!in || !rgb || !gains4 || !ccm9) return HSP_ERR_ARG;
    try {
        RawRender p;
        p.cfa = cfa;
        for (int k = 0; k < 4; ++k) p.gains[k] = gains4[k];
        for (int k = 0; k < 9; ++k) p.ccm[k] = ccm9[k];
        p.white = white;
        p.compress = compress;
        return render_cfa_rgb8(in, w, h, p, rgb) ? HSP_OK : HSP_ERR_ARG;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_burst_sr_params(void* bp, const double* v, int n) {
    Burst* b = B(bp);
    if (!b || n < 0 || (n > 0 && !v)) return HSP_ERR_ARG;
    SrParams p;
    double* dst[7] = {&p.sigma_g, &p.sigma_g_min, &p.sigma_rb, &p.sigma_rb_min, &p.base_weight, &p.alias_tol,
                      &p.min_gain_fraction};
    for (int k = 0; k < n && k < 7; ++k) *dst[k] = v[k];
    if (n > 7) p.tile = static_cast<int>(v[7]);
    b->sr.params = p;
    return HSP_OK;
}

int hsp_burst_sr_progress(void* bp) {
    Burst* b = B(bp);
    return b ? b->sr.progress.load() : HSP_ERR_ARG;
}

int hsp_burst_sr_get(void* bp, float* sr, float* base) {
    Burst* b = B(bp);
    if (!b || b->sr.rgb.empty()) return HSP_ERR_ARG;
    if (sr) std::memcpy(sr, b->sr.rgb.data(), b->sr.rgb.size() * sizeof(float));
    if (base) std::memcpy(base, b->sr.base.data(), b->sr.base.size() * sizeof(float));
    return HSP_OK;
}

int hsp_burst_sr_png(void* bp, const char* sr_path, const char* base_path, const double* wb3, const double* ccm9,
                     double ppm, const char* text, double* gain_out) {
    Burst* b = B(bp);
    if (!b || b->sr.rgb.empty() || !wb3 || !ccm9) return HSP_ERR_ARG;
    try {
        const SrResult& r = b->sr;
        const size_t npx = static_cast<size_t>(r.st.out_w) * static_cast<size_t>(r.st.out_h);
        const double gain = render_gain(r.rgb.data(), npx, wb3, ccm9, 0.995, 0.92, b->white - r.min_black, 1, 8);
        if (gain_out) *gain_out = gain;
        PngOptions opt;
        opt.pixels_per_metre = ppm > 0 ? ppm : 0;
        if (text) opt.text.emplace_back("holoscope", text);
        opt.text.emplace_back("Software", "holoscope super-resolution");
        std::vector<uint8_t> px(npx * 3);
        if (sr_path) {
            render_srgb(r.rgb.data(), npx, wb3, ccm9, gain, px.data());
            if (!write_png(sr_path, px.data(), r.st.out_w, r.st.out_h, 3, 8, opt)) return HSP_ERR_IO;
        }
        if (base_path) {
            render_srgb(r.base.data(), npx, wb3, ccm9, gain, px.data());
            if (!write_png(base_path, px.data(), r.st.out_w, r.st.out_h, 3, 8, opt)) return HSP_ERR_IO;
        }
        return HSP_OK;
    } catch (...) {
        return HSP_ERR_INTERNAL;
    }
}

int hsp_burst_merged_render(void* bp, int slot, int cfa, const double* gains4, const double* ccm9, double white,
                            int hdr, uint8_t* rgb, double* compress) {
    Burst* b = B(bp);
    if (!b || slot < 0 || slot >= 8 || b->merged[slot].v.empty() || !(white > 0)) return HSP_ERR_ARG;
    const Merged& mg = b->merged[slot];
    const double c = hdr && mg.clip > white ? mg.clip / white : 0;
    if (compress) *compress = c;
    return hsp_render_cfa(mg.v.data(), b->w, b->h, cfa, gains4, ccm9, white, c, rgb);
}

int hsp_burst_merged_photo(void* bp, int slot, int cfa, const double* gains4, const double* ccm9, double white,
                           double sigma, uint8_t* rgb, double* info) {
    Burst* b = B(bp);
    if (!b || slot < 0 || slot >= 8 || b->merged[slot].v.empty() || !(white > 0) || !gains4 || !ccm9 || !rgb)
        return HSP_ERR_ARG;
    try {
        using clk = std::chrono::steady_clock;
        auto ms = [](clk::time_point a, clk::time_point z) { return std::chrono::duration<double, std::milli>(z - a).count(); };
        const int w = b->w, h = b->h;
        double o[10] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
        std::vector<float> img(static_cast<size_t>(w) * h * 3);
        const auto t0 = clk::now();
        if (!holoscope::demosaic_mhc(b->merged[slot].v.data(), w, h, cfa, gains4, white, img.data())) return HSP_ERR_ARG;
        const auto t1 = clk::now();
        if (sigma > 0) {
            std::vector<float> y(static_cast<size_t>(w) * h);
            holoscope::rgb_luma(img.data(), w, h, y.data());
            double p[holoscope::kSharpenBins];
            if (!holoscope::radial_power(y.data(), w, h, holoscope::kSharpenCrop, holoscope::kSharpenBins, p))
                return HSP_ERR_ARG;
            y.clear();
            y.shrink_to_fit();
            const double pn = holoscope::noise_from_spectrum(p, holoscope::kSharpenBins);
            const double a = holoscope::prior_amplitude(p, holoscope::kSharpenBins, pn, sigma);
            if (!(a > 0)) return HSP_ERR_INTERNAL;
            double k[holoscope::kSharpenKsize * holoscope::kSharpenKsize];
            double lam[holoscope::kSharpenRank], vec[holoscope::kSharpenRank * holoscope::kSharpenKsize];
            if (!holoscope::design_kernel(sigma, pn / a, k) || !holoscope::separable_terms(k, lam, vec) ||
                !holoscope::sharpen_rgb(img.data(), w, h, lam, vec))
                return HSP_ERR_INTERNAL;
            o[0] = pn, o[1] = a, o[2] = pn / a;
            for (int t = 0; t < holoscope::kSharpenRank && t < 4; ++t) o[3 + t] = lam[t];
        }
        const auto t2 = clk::now();
        if (!holoscope::rgb_to_srgb8(img.data(), w, h, ccm9, rgb)) return HSP_ERR_ARG;
        const auto t3 = clk::now();
        o[7] = ms(t0, t1), o[8] = sigma > 0 ? ms(t1, t2) : 0, o[9] = ms(t2, t3);
        if (info) std::memcpy(info, o, sizeof o);
        return HSP_OK;
    } catch (...) {  // std::bad_alloc included: 12 MP of float RGB is about 145 MB
        return HSP_ERR_INTERNAL;
    }
}
}  // extern "C"
