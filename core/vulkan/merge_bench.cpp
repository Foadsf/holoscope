// G-TIME-4 merge timing (docs/gates/CAPTURE.md): times the burst merge on a seeded synthetic 8-frame burst of the
// phone's RAW size, stage by stage, on the CPU and (--vulkan) on the Vulkan path, which is also checked bit for bit
// against the CPU result. Not a ctest; run on the laptop while developing and on the phone for the gate's merge share.
// Usage: merge_bench [--size WxH] [--frames N] [--no-align] [--threads T] [--reps R] [--vulkan] [--no-cpu]
// SPDX-License-Identifier: Apache-2.0
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "../tests/raw_test_bursts.hpp"
#include "holoscope/raw_merge.hpp"
#include "merge_vk.hpp"

using namespace holoscope;

int main(int argc, char** argv) {
    int w = 4032, h = 3024, n = 8, threads = 0, reps = 3;
    bool align = true, vulkan = false, cpu = true;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--size") == 0 && i + 1 < argc && std::sscanf(argv[++i], "%dx%d", &w, &h) != 2)
            return 2;
        if (std::strcmp(argv[i], "--frames") == 0 && i + 1 < argc) n = std::atoi(argv[++i]);
        if (std::strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = std::atoi(argv[++i]);
        if (std::strcmp(argv[i], "--reps") == 0 && i + 1 < argc) reps = std::atoi(argv[++i]);
        align &= std::strcmp(argv[i], "--no-align") != 0;
        vulkan |= std::strcmp(argv[i], "--vulkan") == 0;
        cpu &= std::strcmp(argv[i], "--no-cpu") != 0;
    }
    const NoiseModel nm = rawtest::phone_noise();
    const rawtest::Burst b = rawtest::make_burst(w, h, n, 1, nm);
    const auto frames = b.frames();
    MergeParams p;
    p.align = align;
    p.threads = threads;
    std::vector<float> out_cpu, out_vk;
    std::vector<uint8_t> clip_cpu, clip_vk;
    using clk = std::chrono::steady_clock;
    if (cpu)
        for (int r = 0; r < reps; ++r) {
            MergeStats st;
            const auto t0 = clk::now();
            if (!merge_raw(frames, w, h, b.white, nm, p, out_cpu, &clip_cpu, &st)) return 1;
            const double ms = std::chrono::duration<double, std::milli>(clk::now() - t0).count();
            std::printf("{\"merge\":\"cpu\",\"size\":\"%dx%d\",\"frames\":%d,\"align\":%s,\"ms\":%.1f,\"grey_ms\":%.1f,"
                        "\"align_ms\":%.1f,\"global_ms\":%.1f,\"weights_ms\":%.1f,\"sample_ms\":%.1f}\n",
                        w, h, n, align ? "true" : "false", ms, st.ms_grey, st.ms_align, st.ms_global, st.ms_weights,
                        st.ms_merge);
        }
    if (!vulkan) return 0;
    std::string err;
    auto vk = VkCompute::create(&err);
    if (!vk) {
        std::printf("{\"merge\":\"vulkan\",\"error\":\"%s\"}\n", err.c_str());
        return 3;
    }
    for (int r = 0; r < reps; ++r) {
        MergeStats st;
        const auto t0 = clk::now();
        const VkMergeResult res = vk_merge_raw(*vk, frames, w, h, b.white, nm, p, out_vk, &clip_vk, &st, &err);
        const double ms = std::chrono::duration<double, std::milli>(clk::now() - t0).count();
        if (res != VkMergeResult::Done) {
            std::printf("{\"merge\":\"vulkan\",\"error\":\"%s\"}\n", err.c_str());
            return 3;
        }
        long long mm = -1;  // -1: no CPU result to compare with
        if (cpu) {
            mm = 0;
            for (size_t k = 0; k < out_cpu.size(); ++k) mm += out_cpu[k] != out_vk[k] || clip_cpu[k] != clip_vk[k];
        }
        std::printf("{\"merge\":\"vulkan\",\"device\":\"%s\",\"size\":\"%dx%d\",\"frames\":%d,\"align\":%s,\"ms\":%.1f,"
                    "\"grey_ms\":%.1f,\"global_ms\":%.1f,\"gpu_ms\":%.1f,\"gpu_io_ms\":%.1f,\"gpu_read_ms\":%.1f,"
                    "\"mismatches_vs_cpu\":%lld}\n",
                    vk->device_name().c_str(), w, h, n, align ? "true" : "false", ms, st.ms_grey, st.ms_global,
                    st.ms_gpu, st.ms_gpu_io, st.ms_gpu_read, mm);
        if (mm > 0) return 4;
    }
    return 0;
}
