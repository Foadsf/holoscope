// gpubench: Vulkan vs OpenCL vs OpenGL ES 3.1 on the kernels holoscope runs (docs/COMPUTE.md).
// Every kernel is integer and must equal its CPU reference exactly (G-DET-1); the fp16 conv is preview-only and is
// compared with a tolerance. The harness structure (dlopen'd OpenCL ICD with a minimal ABI, headless EGL, blocking
// timed runs after an untimed prepare, truthful "unavailable" reasons) is ported from android-hpc
// (https://github.com/Foadsf/android-hpc, Apache-2.0).
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <chrono>
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#include <vector>

#include "holoscope/nn.hpp"

namespace gpubench {

// ---------------------------------------------------------------- problems

struct ConvProblem {  // L chained 16->16 3x3 conv layers (ReLU), the shipping NN arithmetic
    int w = 1008, h = 756, c = 16, layers = 4;
    holoscope::nn::Model model;
    std::vector<int32_t> in;  // c x h x w, int16 range
};

struct MergeProblem {  // robust temporal merge of N RAW16 frames onto frame 0 (hs-capture's weight shape)
    int w = 4032, h = 3024, n = 8;  // w even; the full Bayer mosaic
    int32_t a_q8 = 128, b = 4;      // noise var = a_q8 / 256 * signal + b (DN^2); weight 1 to z = 3, 0 at z = 5
    std::vector<uint16_t> frames;     // n x h x w
};

// Plane-sweep SGM in hs-topo's shape (core/src/topo_mv/sgm.cpp on topo/multiview): census 5x5 of each view, cost =
// mean Hamming distance x 8 over the source views at each depth label (24 x 8 where none sees it), 8-path aggregation
// with P1/P2 on uint16 path costs, winner-take-all. The projection per label and source is a fixed-point affine map
// (hs-topo: rolling-shutter projection in double precision, which no GPU reproduces bit for bit).
struct SgmProblem {
    std::string name;  // e.g. "sgm D64 1008x756"
    int w = 1008, h = 756, d = 64, ns = 2;  // w multiple of 4, d multiple of 64 (<= 512)
    int32_t p1 = 10, p2 = 120;
    std::vector<uint8_t> luma;   // (1 + ns) views of h x w: reference first
    std::vector<int32_t> aff;    // [d][ns][6] Q16: u = a x + b y + c, v = d x + e y + f
    std::vector<int32_t> starts; // scanline starts (x, y) of the 8 directions, in kSgmDirs order
    int start_off[8] = {}, start_n[8] = {};
    std::vector<uint16_t> ref_labels;  // CPU reference result (filled once by main)
};
constexpr int kSgmDirs[8][2] = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}, {1, 1}, {-1, 1}, {1, -1}, {-1, -1}};

struct CameraBuffer;  // gpubench_ahb.hpp (Android): the frame in an AHardwareBuffer, as a camera delivers it

struct FocusProblem {  // modified Laplacian summed over 16x16 tiles of the luma (R) of an RGBA8 frame
    int w = 1440, h = 1080, tile = 16;
    std::vector<uint8_t> rgba;    // h x w x 4
    CameraBuffer* cam = nullptr;  // when set, copy paths read the frame from it (CPU lock) and zero-copy paths import it
};

// The frame as copy paths must read it: from the camera buffer (locked, rows gathered if its stride differs) when
// there is one, else from rgba. Returns a contiguous w*h*4 view; *ms gets the CPU time spent (part of e2e).
const uint8_t* camera_frame(const FocusProblem& p, std::vector<uint8_t>& scratch);

ConvProblem make_conv(int w, int h, int layers);
MergeProblem make_merge(int w, int h, int n);
SgmProblem make_sgm(int w, int h, int d);
FocusProblem make_focus(int w, int h);

// CPU references (integer, exact).
std::vector<int16_t> ref_conv(const ConvProblem& p);                // c x h x w
std::vector<uint16_t> ref_merge(const MergeProblem& p);             // h x w
std::vector<uint16_t> ref_sgm(const SgmProblem& p);                 // h x w winning labels
std::vector<int32_t> ref_focus(const FocusProblem& p);              // tiles_y x tiles_x
std::vector<float> ref_conv_float(const ConvProblem& p);            // float twin (fp16 tolerance check)

// ---------------------------------------------------------------- results

struct Timing {
    std::string backend, kernel, variant;  // variant: "int", "fp16", "copy", "zero-copy", ...
    bool available = false, exact = false;
    std::string note;
    double e2e_ms = -1, kernel_ms = -1;  // medians; e2e includes host<->device transfers
    long long mismatches = -1;
    double max_abs_err = -1;  // fp16 only
    std::map<std::string, std::string> detail;
};

using Clock = std::chrono::steady_clock;
inline double ms_since(Clock::time_point t0) {
    return std::chrono::duration<double, std::milli>(Clock::now() - t0).count();
}
double median(std::vector<double> v);

std::string json_escape(const std::string& s);
std::string to_json(const Timing& t);

// Backends (each fills Timings; unavailable ones keep their reason).
struct Options {
    int repeat = 5;
    bool small = false;    // CI-size problems
    bool perturb = false;  // negative control: GPU convs run without ReLU and GPU SGM with P1 + 5, so they must mismatch
};
void bench_vulkan(const Options& o, const ConvProblem&, const MergeProblem&, const std::vector<SgmProblem>&, const FocusProblem&,
                  std::vector<Timing>& out, std::map<std::string, std::string>& info);
void bench_opencl(const Options& o, const ConvProblem&, const MergeProblem&, const std::vector<SgmProblem>&, const FocusProblem&,
                  std::vector<Timing>& out, std::map<std::string, std::string>& info);
void bench_gles(const Options& o, const ConvProblem&, const MergeProblem&, const std::vector<SgmProblem>&, const FocusProblem&,
                std::vector<Timing>& out, std::map<std::string, std::string>& info);
void bench_cpu(const Options& o, const ConvProblem&, const MergeProblem&, const std::vector<SgmProblem>&, const FocusProblem&,
               std::vector<Timing>& out);

// Conv weight layout shared by every GPU conv kernel (nn_conv.comp): [ci][ky][kx][g] x 4, params [bias|mult|shift] x g4.
void pack_conv(const holoscope::nn::Layer& l, std::vector<int32_t>& wt, std::vector<int32_t>& prm, int& g4);

}  // namespace gpubench
