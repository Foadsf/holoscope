// G-TIME-4 merge timing (docs/gates/CAPTURE.md): times the burst merge on a seeded synthetic 8-frame burst of the
// phone's RAW size, stage by stage. Not a ctest; run on the laptop while developing and on the phone for the gate's
// merge share. Usage: merge_bench [--size WxH] [--frames N] [--no-align] [--threads T] [--reps R]
// SPDX-License-Identifier: Apache-2.0
#include <chrono>
#include <cstdio>
#include <cstring>
#include <vector>

#include "../tests/raw_test_bursts.hpp"
#include "holoscope/raw_merge.hpp"

using namespace holoscope;

int main(int argc, char** argv) {
    int w = 4032, h = 3024, n = 8, threads = 0, reps = 3;
    bool align = true;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--size") == 0 && i + 1 < argc && std::sscanf(argv[++i], "%dx%d", &w, &h) != 2) return 2;
        if (std::strcmp(argv[i], "--frames") == 0 && i + 1 < argc) n = std::atoi(argv[++i]);
        if (std::strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = std::atoi(argv[++i]);
        if (std::strcmp(argv[i], "--reps") == 0 && i + 1 < argc) reps = std::atoi(argv[++i]);
        align &= std::strcmp(argv[i], "--no-align") != 0;
    }
    const NoiseModel nm = rawtest::phone_noise();
    const rawtest::Burst b = rawtest::make_burst(w, h, n, 1, nm);
    const auto frames = b.frames();
    MergeParams p;
    p.align = align;
    p.threads = threads;
    std::vector<float> out;
    for (int r = 0; r < reps; ++r) {
        MergeStats st;
        const auto t0 = std::chrono::steady_clock::now();
        if (!merge_raw(frames, w, h, b.white, nm, p, out, nullptr, &st)) return 1;
        const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        std::printf("{\"merge\":\"cpu\",\"size\":\"%dx%d\",\"frames\":%d,\"align\":%s,\"ms\":%.1f,\"grey_ms\":%.1f,"
                    "\"align_ms\":%.1f,\"global_ms\":%.1f,\"weights_ms\":%.1f,\"sample_ms\":%.1f}\n",
                    w, h, n, align ? "true" : "false", ms, st.ms_grey, st.ms_align, st.ms_global, st.ms_weights,
                    st.ms_merge);
    }
    return 0;
}
