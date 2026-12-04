// gpubench, Vulkan side: the shipping VkCompute::run_sequence path (buffers created, uploaded, dispatched, read
// back and freed per call, as holoscope runs today). SPIR-V from core/vulkan (nn_conv: the shipping NN kernel).
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <string>
#include <vector>

#include "bench_focus_spv.h"
#include "bench_merge_spv.h"
#include "bench_sgm_agg_spv.h"
#include "bench_sgm_census_spv.h"
#include "bench_sgm_cost_spv.h"
#include "bench_sgm_wta_spv.h"
#include "gpubench.hpp"
#include "nn_conv_spv.h"
#include "vk_compute.hpp"

namespace gpubench {

namespace {

template <typename T>
std::vector<uint8_t> bytes_of(std::initializer_list<T> v) {
    std::vector<T> a(v);
    const uint8_t* p = reinterpret_cast<const uint8_t*>(a.data());
    return std::vector<uint8_t>(p, p + a.size() * sizeof(T));
}

// Times fn(reps) (median of repeat runs after a warm-up) for reps 1 and 3: e2e = T(1), kernel = (T(3) - T(1)) / 2.
template <typename Fn>
bool timed(const Options& o, Timing& t, Fn&& fn, std::string* err) {
    std::vector<double> a, b;
    bool slow = false;  // over 1 s per run: skip the 3-repetition runs (kernel time not estimated)
    for (int i = 0; i <= o.repeat; ++i) {
        auto t0 = Clock::now();
        if (!fn(1, err)) return false;
        const double ms = ms_since(t0);
        if (i) a.push_back(ms);
        else slow = ms > 1000;
        if (slow) continue;
        t0 = Clock::now();
        if (!fn(3, err)) return false;
        if (i) b.push_back(ms_since(t0));
    }
    t.e2e_ms = median(a);
    t.kernel_ms = slow ? -1 : std::max(0.0, (median(b) - t.e2e_ms) / 2);
    return true;
}

}  // namespace

void bench_vulkan(const Options& o, const ConvProblem& cp, const MergeProblem& mp, const std::vector<SgmProblem>& sps,
                  const FocusProblem& fp, std::vector<Timing>& out, std::map<std::string, std::string>& info) {
    std::string err;
    auto vk = holoscope::VkCompute::create(&err);
    auto base = [&](const char* kernel, const char* variant) {
        Timing t;
        t.backend = "vulkan";
        t.kernel = kernel;
        t.variant = variant;
        return t;
    };
    if (!vk) {
        for (const char* k : {"conv", "merge", "sgm", "focus"}) {
            Timing t = base(k, "int");
            t.note = "no Vulkan device: " + err;
            out.push_back(t);
        }
        return;
    }
    info["vulkan_device"] = vk->device_name();
    info["vulkan_api"] = vk->api_version();
    std::string exts;
    for (const auto& e : vk->device_extensions())
        if (e.find("float16") != std::string::npos || e.find("16bit") != std::string::npos ||
            e.find("8bit") != std::string::npos || e.find("hardware_buffer") != std::string::npos ||
            e.find("external_memory") != std::string::npos)
            exts += (exts.empty() ? "" : " ") + e;
    info["vulkan_relevant_extensions"] = exts.empty() ? "(none of float16/16bit/8bit/external memory)" : exts;

    // ---- conv: cp.layers chained 16->16 layers, input and output through host memory.
    {
        Timing t = base("conv", "int");
        t.available = true;
        const size_t plane = static_cast<size_t>(cp.w) * cp.h, n = plane * cp.c;
        std::vector<std::vector<int32_t>> wt(cp.model.layers.size()), prm(cp.model.layers.size());
        int g4 = 4;
        for (size_t i = 0; i < cp.model.layers.size(); ++i) pack_conv(cp.model.layers[i], wt[i], prm[i], g4);
        std::vector<int32_t> in(cp.in), res(n);
        auto run = [&](int reps, std::string* e) {
            std::vector<holoscope::VkBufferArg> bufs(3);
            bufs[0].host = in.data();
            bufs[0].bytes = n * 4;
            bufs[1].bytes = bufs[2].bytes = n * 4;
            bufs[1].upload = bufs[2].upload = false;
            for (size_t i = 0; i < wt.size(); ++i) {
                holoscope::VkBufferArg w, p;
                w.host = wt[i].data();
                w.bytes = wt[i].size() * 4;
                p.host = prm[i].data();
                p.bytes = prm[i].size() * 4;
                bufs.push_back(w);
                bufs.push_back(p);
            }
            std::vector<holoscope::VkStep> steps;
            uint32_t last = 0;
            for (int r = 0; r < reps; ++r) {
                uint32_t src = 0;
                for (size_t i = 0; i < wt.size(); ++i) {
                    const uint32_t dst = src == 1 ? 2 : 1;
                    holoscope::VkStep s;
                    s.spirv = holoscope_vk_spv::kNnConv;
                    s.words = holoscope_vk_spv::kNnConvWords;
                    s.bindings = {src, static_cast<uint32_t>(3 + 2 * i), static_cast<uint32_t>(4 + 2 * i), dst};
                    s.push = bytes_of<int32_t>({cp.w, cp.h, cp.c, cp.c, g4, 3, o.perturb ? 0 : 1, 0});
                    s.gx = static_cast<uint32_t>((cp.w + 7) / 8);
                    s.gy = static_cast<uint32_t>((cp.h + 7) / 8);
                    s.gz = static_cast<uint32_t>((g4 + 3) / 4);
                    steps.push_back(s);
                    src = last = dst;
                }
            }
            bufs[last].host = res.data();
            bufs[last].download = true;
            return vk->run_sequence(bufs, steps, e);
        };
        if (!timed(o, t, run, &err)) {
            t.available = false;
            t.note = err;
        } else {
            const std::vector<int16_t> ref = ref_conv(cp);
            t.mismatches = 0;
            for (size_t i = 0; i < n; ++i) t.mismatches += ref[i] != res[i];
            t.exact = t.mismatches == 0;
        }
        out.push_back(t);
        Timing f = base("conv", "fp16");
        f.note = exts.find("VK_KHR_shader_float16_int8") == std::string::npos
                     ? "no VK_KHR_shader_float16_int8 on this driver: no fp16 arithmetic in Vulkan shaders"
                     : "not benchmarked (fp16 is preview-only and the NN must stay integer)";
        out.push_back(f);
    }

    // ---- merge
    {
        Timing t = base("merge", "int");
        t.available = true;
        const int pairs = mp.w * mp.h / 2;
        std::vector<uint32_t> fr(static_cast<size_t>(mp.n) * pairs), res(static_cast<size_t>(pairs));
        std::memcpy(fr.data(), mp.frames.data(), fr.size() * 4);
        const uint32_t groups = static_cast<uint32_t>((pairs + 63) / 64);
        const uint32_t gx = std::min<uint32_t>(groups, 65535u), gy = (groups + gx - 1) / gx;
        auto run = [&](int reps, std::string* e) {
            std::vector<holoscope::VkBufferArg> bufs(2);
            bufs[0].host = fr.data();
            bufs[0].bytes = fr.size() * 4;
            bufs[1].host = res.data();
            bufs[1].bytes = res.size() * 4;
            bufs[1].upload = false;
            bufs[1].download = true;
            std::vector<holoscope::VkStep> steps(static_cast<size_t>(reps));
            for (auto& s : steps) {
                s.spirv = holoscope_vk_spv::kBenchMerge;
                s.words = holoscope_vk_spv::kBenchMergeWords;
                s.bindings = {0, 1};
                s.push = bytes_of<int32_t>({pairs, mp.n, mp.a_q8, mp.b});
                s.gx = gx;
                s.gy = gy;
            }
            return vk->run_sequence(bufs, steps, e);
        };
        if (!timed(o, t, run, &err)) {
            t.available = false;
            t.note = err;
        } else {
            const std::vector<uint16_t> ref = ref_merge(mp);
            t.mismatches = 0;
            for (size_t i = 0; i < ref.size(); ++i)
                t.mismatches += ref[i] != static_cast<uint16_t>(res[i / 2] >> ((i & 1) * 16));
            t.exact = t.mismatches == 0;
        }
        out.push_back(t);
    }

    // ---- sgm (hs-topo's shape): census of every view, plane-sweep cost, 8 aggregation paths, winner-take-all;
    // luma views in, label map out, one command sequence.
    for (const auto& sp : sps) {
        Timing t = base(sp.name.c_str(), "int");
        t.available = true;
        const size_t wh = static_cast<size_t>(sp.w) * sp.h;
        std::vector<uint32_t> luma((sp.luma.size() + 3) / 4, 0), lab(wh);
        std::memcpy(luma.data(), sp.luma.data(), sp.luma.size());
        std::vector<int32_t> aff(sp.aff), starts(sp.starts);
        const uint32_t px_groups = static_cast<uint32_t>((wh + 63) / 64);
        const uint32_t pgx = std::min<uint32_t>(px_groups, 65535u), pgy = (px_groups + pgx - 1) / pgx;
        auto run = [&](int reps, std::string* e) {
            std::vector<holoscope::VkBufferArg> bufs(7);
            bufs[0].host = luma.data();
            bufs[0].bytes = luma.size() * 4;
            bufs[1].bytes = wh * (1 + sp.ns) * 4;
            bufs[2].host = aff.data();
            bufs[2].bytes = aff.size() * 4;
            bufs[3].bytes = wh * sp.d;
            bufs[4].bytes = wh * sp.d * 2;
            bufs[5].host = starts.data();
            bufs[5].bytes = starts.size() * 4;
            bufs[6].host = lab.data();
            bufs[6].bytes = wh * 4;
            bufs[1].upload = bufs[3].upload = bufs[4].upload = bufs[6].upload = false;
            bufs[6].download = true;
            std::vector<holoscope::VkStep> steps;
            for (int r = 0; r < reps; ++r) {
                for (int v = 0; v <= sp.ns; ++v) {
                    holoscope::VkStep st;
                    st.spirv = holoscope_vk_spv::kBenchSgmCensus;
                    st.words = holoscope_vk_spv::kBenchSgmCensusWords;
                    st.bindings = {0, 1};
                    st.push = bytes_of<int32_t>({sp.w, sp.h, v});
                    st.gx = static_cast<uint32_t>((sp.w + 7) / 8);
                    st.gy = static_cast<uint32_t>((sp.h + 7) / 8);
                    steps.push_back(st);
                }
                holoscope::VkStep c;
                c.spirv = holoscope_vk_spv::kBenchSgmCost;
                c.words = holoscope_vk_spv::kBenchSgmCostWords;
                c.bindings = {1, 2, 3};
                c.push = bytes_of<int32_t>({sp.w, sp.h, sp.d, sp.ns});
                c.gx = pgx;
                c.gy = pgy;
                steps.push_back(c);
                for (int k = 0; k < 8; ++k) {
                    holoscope::VkStep g;
                    g.spirv = holoscope_vk_spv::kBenchSgmAgg;
                    g.words = holoscope_vk_spv::kBenchSgmAggWords;
                    g.bindings = {3, 4, 5};
                    g.push = bytes_of<int32_t>({sp.w, sp.h, sp.d, kSgmDirs[k][0], kSgmDirs[k][1], sp.p1 + (o.perturb ? 5 : 0), sp.p2,
                                                k == 0 ? 1 : 0, sp.start_off[k]});
                    g.gx = static_cast<uint32_t>(sp.start_n[k]);
                    steps.push_back(g);
                }
                holoscope::VkStep wt;
                wt.spirv = holoscope_vk_spv::kBenchSgmWta;
                wt.words = holoscope_vk_spv::kBenchSgmWtaWords;
                wt.bindings = {4, 6};
                wt.push = bytes_of<int32_t>({sp.w, sp.h, sp.d});
                wt.gx = pgx;
                wt.gy = pgy;
                steps.push_back(wt);
            }
            return vk->run_sequence(bufs, steps, e);
        };
        if (!timed(o, t, run, &err)) {
            t.available = false;
            t.note = err;
        } else {
            t.mismatches = 0;
            for (size_t i = 0; i < wh; ++i) t.mismatches += sp.ref_labels[i] != lab[i];
            t.exact = t.mismatches == 0;
        }
        t.detail["volume_mb"] = std::to_string(wh * sp.d * 3 / 1000000);
        out.push_back(t);
    }

    // ---- focus: the frame is copied from host (camera) memory into a Vulkan buffer (no AHardwareBuffer import:
    // see vulkan_relevant_extensions).
    {
        Timing t = base("focus", "copy");
        t.available = true;
        const int tx = fp.w / fp.tile, ty = fp.h / fp.tile;
        std::vector<int32_t> res(static_cast<size_t>(tx) * ty);
        std::vector<uint8_t> scratch;
        auto run = [&](int reps, std::string* e) {
            std::vector<holoscope::VkBufferArg> bufs(2);
            bufs[0].host = const_cast<uint8_t*>(camera_frame(fp, scratch));
            bufs[0].bytes = fp.rgba.size();
            bufs[1].host = res.data();
            bufs[1].bytes = res.size() * 4;
            bufs[1].upload = false;
            bufs[1].download = true;
            std::vector<holoscope::VkStep> steps(static_cast<size_t>(reps));
            for (auto& s : steps) {
                s.spirv = holoscope_vk_spv::kBenchFocus;
                s.words = holoscope_vk_spv::kBenchFocusWords;
                s.bindings = {0, 1};
                s.push = bytes_of<int32_t>({fp.w, fp.h, tx});
                s.gx = static_cast<uint32_t>(tx);
                s.gy = static_cast<uint32_t>(ty);
            }
            return vk->run_sequence(bufs, steps, e);
        };
        if (!timed(o, t, run, &err)) {
            t.available = false;
            t.note = err;
        } else {
            const std::vector<int32_t> ref = ref_focus(fp);
            t.mismatches = 0;
            for (size_t i = 0; i < ref.size(); ++i) t.mismatches += ref[i] != res[i];
            t.exact = t.mismatches == 0;
        }
        out.push_back(t);
    }
}

}  // namespace gpubench
