// SPDX-License-Identifier: Apache-2.0
#include "merge_vk.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstring>
#include <thread>

#include "holoscope/raw_merge_plan.hpp"
#include "merge_samples_spv.h"
#include "merge_tiles_spv.h"
#include "merge_weights_spv.h"

namespace holoscope {
namespace {

constexpr int kPrmStride = 20;  // words per frame in the prm buffer (the kernels' PRM_STRIDE)
constexpr int kRawBuffers = 4;  // raw0 .. raw3 in merge_samples.comp
constexpr int32_t kOutBias = 1 << 22;
constexpr int kSlotBase = 1000;  // VkCompute buffer slots of the merge: kSlotBase + buffer index

// The kernels' push constants (all three declare the same block).
struct Push {
    int32_t w, h, W0, H0, nf, ref, tile, tx_n, ty_n, ncand, clip_at, uniform_, co[4], inject, fpb;
};
static_assert(sizeof(Push) == 18 * 4, "push block");

void put64(uint32_t* p, int64_t v) {
    const uint64_t u = static_cast<uint64_t>(v);
    p[0] = static_cast<uint32_t>(u & 0xffffffffu);
    p[1] = static_cast<uint32_t>(u >> 32);
}

VkBufferArg host_arg(void* host, size_t bytes, bool upload, bool download) {
    VkBufferArg a;
    a.host = host;
    a.bytes = bytes;
    a.upload = upload;
    a.download = download;
    return a;
}

bool fail(std::string* err, const std::string& m) {
    if (err) *err = m;
    return false;
}

// The kernels' arithmetic stays exact inside this envelope (merge_u64.glsl keeps 64 bits, merge_samples.comp's
// sample value fits 32 bits for white <= 2047 and gains >= 1/8, the tile SAD fits 32 bits for tiles <= 32).
bool in_envelope(const mq::Plan& pl, const VkCompute& vk, int fpb_max, int* fpb, std::string* err) {
    if (pl.nf > 16) return fail(err, "more than 16 frames");
    if (pl.white > 2047) return fail(err, "white level above 2047");
    if (pl.search > 5) return fail(err, "tile search radius above 5");
    if (pl.tile > 32) return fail(err, "tile above 32");
    for (int i = 0; i < pl.nf; ++i) {
        const size_t k = static_cast<size_t>(i);
        if (pl.gq[k] < 8192 || pl.gq[k] > 524288) return fail(err, "gain outside 1/8 .. 8");
        for (int64_t c : {pl.A16[k], pl.B16[k], pl.Ca[k], pl.Cb[k], pl.Sh[k], pl.Rd[k]})
            if (c < 0 || c > (int64_t(1) << 40)) return fail(err, "noise constant out of range");
    }
    const uint64_t lim = vk.max_buffer_bytes();
    const uint64_t frame_bytes = static_cast<uint64_t>(pl.w) * pl.h * 2;
    const uint64_t plane = static_cast<uint64_t>(pl.W0) * pl.H0;
    *fpb = static_cast<int>(std::min<uint64_t>(fpb_max > 0 ? static_cast<uint64_t>(fpb_max) : 16, lim / frame_bytes));
    if (*fpb < 1 || (pl.nf + *fpb - 1) / *fpb > kRawBuffers) return fail(err, "raw frames exceed the buffer limit");
    if (plane * 4 * pl.nf > lim || static_cast<uint64_t>(pl.w) * pl.h * 4 > lim)
        return fail(err, "grey/weight/output planes exceed the buffer limit");
    if (plane * pl.nf > (uint64_t(1) << 31)) return fail(err, "too many samples");
    return true;
}

}  // namespace

VkMergeResult vk_merge_raw(VkCompute& vk, const std::vector<RawFrame>& frames, int w, int h, int white,
                           const NoiseModel& nm, const MergeParams& p, std::vector<float>& out,
                           std::vector<uint8_t>* clip_mask, MergeStats* st, std::string* err,
                           const VkMergeOptions& opt) {
    mq::Plan pl;
    if (!mq::make_plan(frames, w, h, white, nm, p, &pl)) {
        fail(err, "invalid merge arguments");
        return VkMergeResult::Unsupported;
    }
    int fpb = 1;
    if (!in_envelope(pl, vk, opt.frames_per_buffer, &fpb, err)) return VkMergeResult::Unsupported;
    using clk = std::chrono::steady_clock;
    auto ms_since = [](clk::time_point t) { return std::chrono::duration<double, std::milli>(clk::now() - t).count(); };
    const int nf = pl.nf;
    const size_t plane = static_cast<size_t>(pl.W0) * pl.H0, npix = static_cast<size_t>(w) * h;
    const size_t r = static_cast<size_t>(pl.ref);
    const bool align = pl.align && nf > 1;

    // stage 1 (CPU): grey images
    auto t_stage = clk::now();
    std::vector<std::vector<int32_t>> G(static_cast<size_t>(nf));
    std::vector<std::vector<uint8_t>> C(static_cast<size_t>(nf));
    for (int i = 0; i < nf; ++i) {
        const size_t k = static_cast<size_t>(i);
        mq::grey(pl, frames[k], i, G[k], C[k], p.threads);
    }
    const double ms_grey = ms_since(t_stage);

    // stage 2a (CPU): global offsets, one single-threaded search per frame, all frames at once
    t_stage = clk::now();
    std::vector<int> gdx(static_cast<size_t>(nf), 0), gdy(static_cast<size_t>(nf), 0);
    if (align) {
        std::vector<std::thread> th;
        for (int i = 0; i < nf; ++i) {
            if (i == pl.ref) continue;
            th.emplace_back([&, i] {
                const size_t fi = static_cast<size_t>(i);
                const auto go = mq::global_offset(pl, G[r], G[fi], i, 1);
                gdx[fi] = go.first;
                gdy[fi] = go.second;
            });
        }
        for (auto& t : th) t.join();
    }
    const double ms_global = ms_since(t_stage);

    // stages 2b, 3, 4 (GPU)
    t_stage = clk::now();
    double ms_io = 0, ms_read = 0;
    const int nraw = (nf + fpb - 1) / fpb;
    std::vector<uint32_t> prm(static_cast<size_t>(kPrmStride) * nf, 0);
    for (int i = 0; i < nf; ++i) {
        const size_t k = static_cast<size_t>(i);
        uint32_t* q = prm.data() + k * kPrmStride;
        q[0] = static_cast<uint32_t>(pl.gq[k]);
        for (int ph = 0; ph < 4; ++ph) q[1 + ph] = static_cast<uint32_t>(pl.bq[k][static_cast<size_t>(ph)]);
        put64(q + 5, pl.A16[k]);
        put64(q + 7, pl.B16[k]);
        put64(q + 9, pl.Ca[k]);
        put64(q + 11, pl.Cb[k]);
        put64(q + 13, pl.Sh[k]);
        put64(q + 15, pl.Rd[k]);
        q[17] = static_cast<uint32_t>(gdx[k]);
        q[18] = static_cast<uint32_t>(gdy[k]);
    }
    const auto order = mq::search_order(pl.search);
    std::vector<int32_t> cand;
    for (const auto& c : order) {
        cand.push_back(c.first);
        cand.push_back(c.second);
    }
    const size_t per_frame = static_cast<size_t>(pl.tx_n) * pl.ty_n;
    std::vector<int32_t> T(per_frame * nf * 2, 0);
    const uint32_t wgx = static_cast<uint32_t>((pl.W0 + 15) / 16), wgy = static_cast<uint32_t>((pl.H0 + 15) / 16);
    std::vector<uint32_t> wst(static_cast<size_t>(wgx) * wgy * nf * 2, 0);
    out.resize(npix);
    std::vector<uint8_t> clip(npix, 0);
    int64_t clipped = 0;

    // buffers: 0..3 raw, 4 G, 5 C, 6 prm, 7 cand, 8 T, 9 W (device scratch), 10 out, 11 wst. The large ones are
    // written into (and read from) the mapped device memory directly and stay allocated between merges.
    std::vector<VkBufferArg> bufs(12);
    for (int b = 0; b < kRawBuffers; ++b) {
        VkBufferArg& a = bufs[static_cast<size_t>(b)];
        a.slot = kSlotBase + b;
        if (b >= nraw) {
            a.bytes = 4;  // unused binding
            a.upload = false;
            continue;
        }
        const int f0 = b * fpb, f1 = std::min(nf, f0 + fpb);
        a.bytes = npix * 2 * static_cast<size_t>(f1 - f0);
        a.fill = [&, f0, f1](void* dst) {
            const auto t = clk::now();
            for (int i = f0; i < f1; ++i) {
                const RawFrame& f = frames[static_cast<size_t>(i)];
                uint16_t* d = static_cast<uint16_t*>(dst) + npix * static_cast<size_t>(i - f0);
                if (f.stride == w) {
                    std::memcpy(d, f.data, npix * 2);
                    continue;
                }
                for (int y = 0; y < h; ++y)
                    std::memcpy(d + static_cast<size_t>(y) * w, f.data + static_cast<size_t>(y) * f.stride,
                                sizeof(uint16_t) * static_cast<size_t>(w));
            }
            ms_io += ms_since(t);
        };
    }
    bufs[4].slot = kSlotBase + 4;
    bufs[4].bytes = plane * 4 * static_cast<size_t>(nf);
    bufs[4].fill = [&](void* dst) {
        const auto t = clk::now();
        for (int i = 0; i < nf; ++i)
            std::memcpy(static_cast<int32_t*>(dst) + plane * static_cast<size_t>(i), G[static_cast<size_t>(i)].data(),
                        plane * 4);
        ms_io += ms_since(t);
    };
    bufs[5].slot = kSlotBase + 5;
    bufs[5].bytes = plane * static_cast<size_t>(nf);
    bufs[5].fill = [&](void* dst) {
        const auto t = clk::now();
        for (int i = 0; i < nf; ++i)
            std::memcpy(static_cast<uint8_t*>(dst) + plane * static_cast<size_t>(i), C[static_cast<size_t>(i)].data(),
                        plane);
        ms_io += ms_since(t);
    };
    bufs[6] = host_arg(prm.data(), prm.size() * 4, true, false);
    bufs[7] = host_arg(cand.data(), cand.size() * 4, true, false);
    bufs[8] = host_arg(T.data(), T.size() * 4, true, true);
    bufs[9].slot = kSlotBase + 9;
    bufs[9].bytes = plane * 4 * static_cast<size_t>(nf);
    bufs[9].upload = false;
    bufs[10].slot = kSlotBase + 10;
    bufs[10].bytes = npix * 4;
    bufs[10].upload = false;
    bufs[10].download = true;
    bufs[10].read = [&](const void* src) {
        const auto t = clk::now();
        const uint32_t* q = static_cast<const uint32_t*>(src);
        for (size_t k = 0; k < npix; ++k) {
            const uint32_t v = q[k];
            out[k] = static_cast<float>(static_cast<int32_t>(v & 0x7fffffffu) - kOutBias) / 16.0f;
            clip[k] = static_cast<uint8_t>(v >> 31);
            clipped += clip[k];
        }
        ms_read = ms_since(t);
        ms_io += ms_read;
    };
    bufs[11] = host_arg(wst.data(), wst.size() * 4, false, true);

    Push pc{};
    pc.w = w;
    pc.h = h;
    pc.W0 = pl.W0;
    pc.H0 = pl.H0;
    pc.nf = nf;
    pc.ref = pl.ref;
    pc.tile = pl.tile;
    pc.tx_n = pl.tx_n;
    pc.ty_n = pl.ty_n;
    pc.ncand = static_cast<int32_t>(order.size());
    pc.clip_at = pl.clip_at;
    pc.uniform_ = pl.uniform ? 1 : 0;
    for (int ph = 0; ph < 4; ++ph) pc.co[ph] = pl.clip_out[static_cast<size_t>(ph)];
    pc.inject = opt.inject ? 1 : 0;
    pc.fpb = fpb;
    std::vector<uint8_t> push(sizeof(Push));
    std::memcpy(push.data(), &pc, sizeof(Push));

    std::vector<VkStep> steps;
    if (align) {
        VkStep s;
        s.spirv = holoscope_vk_spv::kMergeTiles;
        s.words = holoscope_vk_spv::kMergeTilesWords;
        s.bindings = {4, 5, 6, 7, 8};
        s.push = push;
        s.gx = static_cast<uint32_t>(pl.tx_n);
        s.gy = static_cast<uint32_t>(pl.ty_n);
        s.gz = static_cast<uint32_t>(nf);
        steps.push_back(s);
    }
    {
        VkStep s;
        s.spirv = holoscope_vk_spv::kMergeWeights;
        s.words = holoscope_vk_spv::kMergeWeightsWords;
        s.bindings = {4, 5, 6, 8, 9, 11};
        s.push = push;
        s.gx = wgx;
        s.gy = wgy;
        s.gz = static_cast<uint32_t>(nf);
        steps.push_back(s);
    }
    {
        VkStep s;
        s.spirv = holoscope_vk_spv::kMergeSamples;
        s.words = holoscope_vk_spv::kMergeSamplesWords;
        s.bindings = {0, 1, 2, 3, 6, 8, 9, 10};
        s.push = push;
        s.gx = static_cast<uint32_t>((w + 15) / 16);
        s.gy = static_cast<uint32_t>((h + 15) / 16);
        s.gz = 1;
        steps.push_back(s);
    }
    std::string e;
    const bool ran = vk.run_sequence(bufs, steps, &e);
    if (!opt.keep_buffers) vk.release_slots();
    if (!ran) {
        fail(err, "vulkan: " + e);
        return VkMergeResult::Failed;
    }
    if (clip_mask) *clip_mask = std::move(clip);
    const double ms_gpu = ms_since(t_stage);
    if (st) {
        st->frames = nf;
        st->tiles_x = pl.tx_n;
        st->tiles_y = pl.ty_n;
        st->global_dx = gdx;
        st->global_dy = gdy;
        st->tile_dx.resize(per_frame * nf);
        st->tile_dy.resize(per_frame * nf);
        for (size_t k = 0; k < per_frame * nf; ++k) {
            st->tile_dx[k] = T[2 * k];
            st->tile_dy[k] = T[2 * k + 1];
        }
        // per-workgroup sums: integers, so the same totals as merge_stats
        int64_t ws = 0, wz = 0;
        const size_t per_z = static_cast<size_t>(wgx) * wgy;
        for (int i = 0; i < nf; ++i) {
            if (i == pl.ref) continue;
            for (size_t g = per_z * static_cast<size_t>(i); g < per_z * static_cast<size_t>(i + 1); ++g) {
                ws += wst[2 * g];
                wz += wst[2 * g + 1];
            }
        }
        const int64_t wn = static_cast<int64_t>(plane) * (nf - 1);
        st->mean_weight =
            wn ? static_cast<double>(ws) / (static_cast<double>(mq::kWeightOne) * static_cast<double>(wn)) : 1.0;
        st->rejected_fraction = wn ? static_cast<double>(wz) / static_cast<double>(wn) : 0.0;
        st->clipped_out = clipped;
        st->default_noise = pl.default_noise;
        st->ms_grey = ms_grey;
        st->ms_global = ms_global;
        st->ms_align = ms_global;
        st->ms_weights = 0;
        st->ms_merge = 0;
        st->ms_gpu = ms_gpu;
        st->ms_gpu_io = ms_io;
        st->ms_gpu_read = ms_read;
        st->backend = "vulkan";
    }
    return VkMergeResult::Done;
}

bool vk_merge_prepare(VkCompute& vk, int w, int h, int n, std::string* err) {
    if (w < 4 || h < 4 || (w & 1) || (h & 1) || n < 1 || n > 16) return fail(err, "invalid burst size");
    const uint64_t lim = vk.max_buffer_bytes();
    const uint64_t npix = static_cast<uint64_t>(w) * h, plane = npix / 4;
    const int fpb = static_cast<int>(std::min<uint64_t>(16, lim / (npix * 2)));
    if (fpb < 1 || (n + fpb - 1) / fpb > kRawBuffers) return fail(err, "raw frames exceed the buffer limit");
    for (int b = 0; b < kRawBuffers; ++b) {
        const int frames_b = std::max(0, std::min(fpb, n - b * fpb));
        if (!vk.reserve_slot(kSlotBase + b, frames_b ? npix * 2 * static_cast<uint64_t>(frames_b) : 4, false, err))
            return false;
    }
    if (!vk.reserve_slot(kSlotBase + 4, plane * 4 * static_cast<uint64_t>(n), false, err) ||
        !vk.reserve_slot(kSlotBase + 5, plane * static_cast<uint64_t>(n), false, err) ||
        !vk.reserve_slot(kSlotBase + 9, plane * 4 * static_cast<uint64_t>(n), false, err) ||
        !vk.reserve_slot(kSlotBase + 10, npix * 4, true, err))
        return false;
    // compile the kernels (VkCompute keeps the pipelines) on a small aligned two-frame burst
    const int sw = 64, sh = 64;
    std::vector<uint16_t> a(static_cast<size_t>(sw) * sh), b2(a.size());
    for (int y = 0; y < sh; ++y)
        for (int x = 0; x < sw; ++x) {
            a[static_cast<size_t>(y) * sw + x] = static_cast<uint16_t>(64 + ((x / 8 + y / 8) % 2) * 300);
            b2[static_cast<size_t>(y) * sw + x] = static_cast<uint16_t>(64 + (((x + 2) / 8 + y / 8) % 2) * 300);
        }
    std::vector<RawFrame> fr(2);
    fr[0].data = a.data();
    fr[1].data = b2.data();
    for (auto& f : fr) {
        f.stride = sw;
        for (float& k : f.black) k = 64;
        f.exposure_s = 0.01;
        f.iso = 100;
    }
    MergeParams p;
    p.tile = 8;
    std::vector<float> out;
    const VkMergeResult r = vk_merge_raw(vk, fr, sw, sh, 1023, NoiseModel(), p, out, nullptr, nullptr, err);
    return r == VkMergeResult::Done;
}

bool merge_raw_best(VkCompute* vk, const std::vector<RawFrame>& frames, int w, int h, int white, const NoiseModel& nm,
                    const MergeParams& p, std::vector<float>& out, std::vector<uint8_t>* clip_mask, MergeStats* st,
                    std::string* why, const VkMergeOptions& opt) {
    std::string e = "no Vulkan device";
    if (vk && vk_merge_raw(*vk, frames, w, h, white, nm, p, out, clip_mask, st, &e, opt) == VkMergeResult::Done) {
        if (why) why->clear();
        return true;
    }
    if (why) *why = e;
    const bool ok = merge_raw(frames, w, h, white, nm, p, out, clip_mask, st);
    if (st) st->backend = "cpu";
    return ok;
}

}  // namespace holoscope
