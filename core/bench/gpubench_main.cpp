// gpubench: runs holoscope's GPU kernels on every compute API the device offers and prints one JSON line per
// (backend, kernel, variant), then a summary line with the end-to-end speed-up of each alternative over Vulkan.
// Exit status 1 if any available integer result differs from the CPU reference.
//   gpubench [--repeat N] [--small] [--perturb] [--backends cpu,vulkan,opencl,gles]
// SPDX-License-Identifier: Apache-2.0
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

#include "gpubench.hpp"
#include "gpubench_ahb.hpp"

using namespace gpubench;

int main(int argc, char** argv) {
    std::setvbuf(stdout, nullptr, _IOLBF, 1 << 16);  // a line printed is a line kept, even if a driver crashes later
    Options o;
    std::string backends = "cpu,vulkan,opencl,gles";
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--repeat") && i + 1 < argc) o.repeat = std::max(1, std::atoi(argv[++i]));
        else if (!std::strcmp(argv[i], "--small")) o.small = true;
        else if (!std::strcmp(argv[i], "--perturb")) o.perturb = true;
        else if (!std::strcmp(argv[i], "--backends") && i + 1 < argc) backends = argv[++i];
        else {
            std::fprintf(stderr, "usage: gpubench [--repeat N] [--small] [--perturb] [--backends cpu,vulkan,opencl,gles]\n");
            return 2;
        }
    }
    auto want = [&](const char* b) { return ("," + backends + ",").find(std::string(",") + b + ",") != std::string::npos; };

    // Phone-size problems: 4 x 16-channel 3x3 layers on a quarter-resolution (1008x756) plane stack; 8-frame merge (full 4032x3024 mosaic)
    // of the RAW mosaic; SGM as below; 1440x1080 live-view focus.
    ConvProblem cp = o.small ? make_conv(160, 120, 4) : make_conv(1008, 756, 4);
    MergeProblem mp = o.small ? make_merge(256, 192, 8) : make_merge(4032, 3024, 8);
    // hs-topo's SGM: the analysis stream (1008x756) with 64 labels, and 512 labels (their micro-scale sweep) at the
    // largest size whose volume a phone GPU buffer can hold (cost uint8 + path sums uint16 = 3 bytes per label).
    std::vector<SgmProblem> sps;
    if (o.small) {
        sps.push_back(make_sgm(96, 64, 64));
        sps.push_back(make_sgm(48, 32, 512));
    } else {
        sps.push_back(make_sgm(1008, 756, 64));
        sps.push_back(make_sgm(336, 252, 512));
        sps.push_back(make_sgm(504, 378, 512));
    }
    for (auto& sp : sps) sp.ref_labels = ref_sgm(sp);
    FocusProblem fp = o.small ? make_focus(320, 240) : make_focus(1440, 1080);

    std::map<std::string, std::string> info;
    std::fprintf(stderr, "gpubench: problems ready\n");
#if GPUBENCH_HAVE_AHB
    auto cam = std::make_unique<CameraBuffer>();
    if (cam->create(fp.rgba.data(), fp.w, fp.h)) {
        fp.cam = cam.get();
        info["camera_buffer"] = "AHardwareBuffer RGBA8 stride " + std::to_string(cam->stride_px) + " px";
    } else {
        info["camera_buffer"] = cam->error;
    }
#else
    info["camera_buffer"] = "none (host memory; AHardwareBuffer needs Android API 26+)";
#endif
    char sz[256];
    std::snprintf(sz, sizeof sz, "conv %dx%dx%d x%d layers; merge %dx%d x%d frames; sgm %zu sizes; focus %dx%d",
                  cp.w, cp.h, cp.c, cp.layers, mp.w, mp.h, mp.n, sps.size(), fp.w, fp.h);
    info["problems"] = sz;
    info["repeat"] = std::to_string(o.repeat);

    std::vector<Timing> out;
    // Progress on stderr (unbuffered), so a crash in a vendor driver still says where it happened.
    auto stage = [&](const char* b) { std::fprintf(stderr, "gpubench: %s\n", b); };
    if (want("cpu")) stage("cpu"), bench_cpu(o, cp, mp, sps, fp, out);
    if (want("vulkan")) stage("vulkan"), bench_vulkan(o, cp, mp, sps, fp, out, info);
    if (want("opencl")) stage("opencl"), bench_opencl(o, cp, mp, sps, fp, out, info);
    if (want("gles")) stage("gles"), bench_gles(o, cp, mp, sps, fp, out, info);
    stage("done");

    std::string js = "{\"info\":{";
    bool first = true;
    for (const auto& kv : info) {
        js += (first ? "\"" : ",\"") + json_escape(kv.first) + "\":\"" + json_escape(kv.second) + "\"";
        first = false;
    }
    std::printf("%s}}\n", js.c_str());
    int bad = 0;
    for (const auto& t : out) {
        std::printf("%s\n", to_json(t).c_str());
        if (t.available && t.mismatches > 0) ++bad;  // integer results must be exact (fp16 reports mismatches -1)
    }
    // Speed-up of each alternative over the Vulkan path, end to end (the decision rule's number).
    std::string sum = "{\"summary\":[";
    first = true;
    for (const auto& t : out) {
        if (!t.available || t.backend == "vulkan" || t.backend == "cpu") continue;
        for (const auto& v : out) {
            if (v.backend != "vulkan" || v.kernel != t.kernel || !v.available) continue;
            if (v.variant != (t.kernel == "focus" ? "copy" : "int")) continue;
            char b[256];
            std::snprintf(b, sizeof b, "%s{\"kernel\":\"%s\",\"alt\":\"%s/%s\",\"vulkan_e2e_ms\":%.2f,\"alt_e2e_ms\":%.2f,"
                          "\"speedup_e2e\":%.2f,\"alt_exact\":%s}",
                          first ? "" : ",", t.kernel.c_str(), t.backend.c_str(), t.variant.c_str(), v.e2e_ms, t.e2e_ms,
                          t.e2e_ms > 0 ? v.e2e_ms / t.e2e_ms : 0.0, t.exact ? "true" : "false");
            sum += b;
            first = false;
        }
    }
    std::printf("%s]}\n", sum.c_str());
    if (bad) std::printf("GPUBENCH FAIL: %d integer result(s) differ from the CPU reference\n", bad);
    else std::printf("GPUBENCH PASS: every available integer result equals the CPU reference\n");
    return bad ? 1 : 0;
}
