// holoscope: deterministic integer inference for small convolutional networks.
//
// Arithmetic: int16 activations, int8 weights, int32 accumulators and a requantisation
//   y = clamp16(floor((acc * mult + 2^(shift-1)) / 2^shift)),  mult in [0, 2^31), shift in [32, 62]
// computed exactly in 64-bit integers (round half up). validate_model() proves for every layer that no accumulator
// can overflow for any int16 input, and rejects the model otherwise. Integer sums are exact and associative, so the
// result does not depend on the order of the reduction, the thread count, the tile size or the backend: the CPU path
// here, the Vulkan path (core/vulkan/nn_vk.hpp) and the numpy twin (python/holoscope/nn/engine.py) agree bit for bit
// (gate G-NN-DET, docs/gates/NN.md).
//
// Tensors are planar CHW int16 (channel c, row y, column x at [(c * h + y) * w + x]). A model is a list of layers
// over numbered tensor slots: slot 0 is the input, out_slot the output. Every layer keeps the spatial size; padding
// is zero. File format: docs/NN_FORMAT.md.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace holoscope {
namespace nn {

constexpr uint32_t kFormatVersion = 1;
constexpr int kMaxSlots = 16;
constexpr int kMaxChannels = 64;

enum class LayerType : uint32_t {
    Conv = 1,  // k x k convolution (k = 1 or 3), zero padding, requantisation, optional ReLU
    Add = 2,   // y = clamp16(floor((a * m0 + b * m1 + 2^(shift-1)) / 2^shift)), shift in [0, 30] (no rounding at 0)
};

struct Layer {
    LayerType type = LayerType::Conv;
    int src0 = 0, src1 = 0, dst = 0;
    int cin = 0, cout = 0;  // Add: cin == cout == channels
    int k = 3;
    bool relu = false;
    std::vector<int8_t> w;       // Conv: [cout][cin][k][k]
    std::vector<int32_t> bias;   // Conv: [cout], in accumulator units
    std::vector<int32_t> mult;   // Conv: [cout]
    std::vector<uint8_t> shift;  // Conv: [cout]
    int32_t m0 = 1, m1 = 1;      // Add
    int add_shift = 0;           // Add
};

struct Model {
    int in_channels = 0, out_channels = 0;
    int num_slots = 2, out_slot = 1;
    float in_scale = 1.0f, out_scale = 1.0f;  // real value = int16 * scale (informative; inference is integer)
    std::vector<Layer> layers;

    // Number of pixels by which one output pixel looks outwards (sum of conv radii along the deepest path). Tiles
    // carry this many halo pixels, so a tile's centre is exact.
    int radius() const;
    // Multiply-accumulates per pixel (all conv layers).
    long long macs_per_pixel() const;
};

// Structure, slot/channel consistency and the overflow proof. Never throws.
bool validate_model(const Model& m, std::string* err);
// Reads a model file (magic, version, layers, CRC32) and validates it. Never throws.
bool parse_model(const uint8_t* data, size_t n, Model* m, std::string* err);
std::vector<uint8_t> serialize_model(const Model& m);

// The requantisation shared by every backend (exact, round half up, saturating).
inline int16_t requantize(int32_t acc, int32_t mult, int shift, bool relu) {
    const int64_t p = static_cast<int64_t>(acc) * mult + (static_cast<int64_t>(1) << (shift - 1));
    int64_t v = p >= 0 ? (p >> shift) : ~((~p) >> shift);  // floor division by 2^shift, portable
    if (relu && v < 0) v = 0;
    if (v > 32767) v = 32767;
    if (v < -32768) v = -32768;
    return static_cast<int16_t>(v);
}

inline int16_t add_requantize(int32_t a, int32_t b, int32_t m0, int32_t m1, int shift) {
    int32_t s = a * m0 + b * m1;  // |s| <= 2^30 by validation
    if (shift > 0) s += 1 << (shift - 1);
    int32_t v = s >= 0 ? (s >> shift) : ~((~s) >> shift);
    if (v > 32767) v = 32767;
    if (v < -32768) v = -32768;
    return static_cast<int16_t>(v);
}

// Runs the model on the CPU. in: in_channels x h x w, out: out_channels x h x w (planar int16). tile: side of the
// square output tiles (0 = 256); threads: 0 = default_threads(). The result is identical for every tile size and
// thread count. Returns false with *err on invalid arguments or allocation failure. Never throws.
bool run_cpu(const Model& m, const int16_t* in, int w, int h, int16_t* out, int threads, int tile, std::string* err);

// Fixed tiling shared by the backends: output tiles of side `tile` in raster order, each computed on its region
// grown by `halo` and clipped to the image.
struct Tile {
    int x0, y0, x1, y1;      // output region
    int ex0, ey0, ex1, ey1;  // computed (extended) region
};
std::vector<Tile> make_tiles(int w, int h, int tile, int halo);

}  // namespace nn
}  // namespace holoscope
