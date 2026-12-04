// SPDX-License-Identifier: Apache-2.0
#include "nn_vk.hpp"

#include <algorithm>
#include <cstddef>
#include <vector>

#include "nn_add_spv.h"
#include "nn_conv_spv.h"

namespace holoscope {
namespace nn {

namespace {

bool fail(std::string* err, const std::string& msg) {
    if (err) *err = msg;
    return false;
}

// Conv weights as [ci][ky][kx][g] ivec4 (4 output channels per group, zero padded) and params as
// [bias g][mult g][shift g] ivec4.
struct PackedConv {
    int g4 = 0;
    std::vector<int32_t> wt, prm;
};

PackedConv pack(const Layer& l) {
    PackedConv p;
    p.g4 = (l.cout + 3) / 4;
    const int taps = l.cin * l.k * l.k;
    p.wt.assign(static_cast<size_t>(taps) * p.g4 * 4, 0);
    for (int co = 0; co < l.cout; ++co)
        for (int t = 0; t < taps; ++t)
            p.wt[(static_cast<size_t>(t) * p.g4 + co / 4) * 4 + co % 4] = l.w[static_cast<size_t>(co) * taps + t];
    p.prm.assign(static_cast<size_t>(3) * p.g4 * 4, 0);
    for (int co = 0; co < l.cout; ++co) {
        p.prm[static_cast<size_t>(co)] = l.bias[static_cast<size_t>(co)];
        p.prm[static_cast<size_t>(p.g4 * 4 + co)] = l.mult[static_cast<size_t>(co)];
        p.prm[static_cast<size_t>(2 * p.g4 * 4 + co)] = l.shift[static_cast<size_t>(co)];
    }
    for (int co = l.cout; co < p.g4 * 4; ++co) p.prm[static_cast<size_t>(2 * p.g4 * 4 + co)] = 32;  // unused lanes
    return p;
}

}  // namespace

template <typename T>
std::vector<uint8_t> push_bytes(const T* v, size_t n) {
    const uint8_t* p = reinterpret_cast<const uint8_t*>(v);
    return std::vector<uint8_t>(p, p + n * sizeof(T));
}

bool run_vk(VkCompute& vk, const Model& m, const int16_t* in, int w, int h, int16_t* out, int tile, std::string* err,
            bool inject_error) {
    try {
        if (!in || !out || w <= 0 || h <= 0) return fail(err, "invalid arguments");
        if (!validate_model(m, err)) return false;
        std::vector<PackedConv> packed(m.layers.size());
        for (size_t i = 0; i < m.layers.size(); ++i)
            if (m.layers[i].type == LayerType::Conv) packed[i] = pack(m.layers[i]);
        // Largest channel count each slot ever holds (slots are reused by later layers).
        std::vector<int> slot_ch(static_cast<size_t>(m.num_slots), 0);
        slot_ch[0] = m.in_channels;
        for (const Layer& l : m.layers) slot_ch[static_cast<size_t>(l.dst)] = std::max(slot_ch[static_cast<size_t>(l.dst)], l.cout);
        const std::vector<Tile> tiles = make_tiles(w, h, tile > 0 ? tile : 512, m.radius());
        const size_t plane = static_cast<size_t>(w) * h;
        std::vector<int32_t> input, output;
        for (size_t ti = 0; ti < tiles.size(); ++ti) {
            const Tile& t = tiles[ti];
            const int we = t.ex1 - t.ex0, he = t.ey1 - t.ey0;
            const size_t tp = static_cast<size_t>(we) * he;
            input.resize(static_cast<size_t>(m.in_channels) * tp);
            for (int c = 0; c < m.in_channels; ++c)
                for (int y = 0; y < he; ++y) {
                    const int16_t* s = in + c * plane + static_cast<size_t>(t.ey0 + y) * w + t.ex0;
                    int32_t* d = input.data() + c * tp + static_cast<size_t>(y) * we;
                    for (int x = 0; x < we; ++x) d[x] = s[x];
                }
            output.resize(static_cast<size_t>(m.out_channels) * tp);
            // Buffers: one per slot (slot 0 uploaded, out_slot downloaded), then weights and params per conv layer.
            std::vector<VkBufferArg> bufs(static_cast<size_t>(m.num_slots));
            for (int s = 0; s < m.num_slots; ++s) {
                VkBufferArg& b = bufs[static_cast<size_t>(s)];
                b.bytes = static_cast<size_t>(std::max(slot_ch[static_cast<size_t>(s)], 1)) * tp * sizeof(int32_t);
                b.upload = false;
                b.host = nullptr;
            }
            bufs[0].host = input.data();
            bufs[0].upload = true;
            std::vector<VkStep> steps;
            for (size_t li = 0; li < m.layers.size(); ++li) {
                const Layer& l = m.layers[li];
                const bool inj = inject_error && ti == 0 && li + 1 == m.layers.size();
                VkStep st;
                if (l.type == LayerType::Conv) {
                    PackedConv& p = packed[li];
                    const uint32_t wi = static_cast<uint32_t>(bufs.size());
                    VkBufferArg bw, bp;
                    bw.host = p.wt.data();
                    bw.bytes = p.wt.size() * sizeof(int32_t);
                    bp.host = p.prm.data();
                    bp.bytes = p.prm.size() * sizeof(int32_t);
                    bufs.push_back(bw);
                    bufs.push_back(bp);
                    st.spirv = holoscope_vk_spv::kNnConv;
                    st.words = holoscope_vk_spv::kNnConvWords;
                    st.bindings = {static_cast<uint32_t>(l.src0), wi, wi + 1, static_cast<uint32_t>(l.dst)};
                    const int32_t push[8] = {we, he, l.cin, l.cout, p.g4, l.k, l.relu ? 1 : 0, inj ? 1 : 0};
                    st.push = push_bytes(push, 8);
                    st.gx = static_cast<uint32_t>((we + 7) / 8);
                    st.gy = static_cast<uint32_t>((he + 7) / 8);
                    st.gz = static_cast<uint32_t>((p.g4 + 3) / 4);
                } else {
                    const uint32_t n = static_cast<uint32_t>(static_cast<size_t>(l.cout) * tp);
                    const uint32_t groups = (n + 63) / 64;
                    st.spirv = holoscope_vk_spv::kNnAdd;
                    st.words = holoscope_vk_spv::kNnAddWords;
                    st.bindings = {static_cast<uint32_t>(l.src0), static_cast<uint32_t>(l.src1),
                                   static_cast<uint32_t>(l.dst)};
                    const int32_t push[5] = {static_cast<int32_t>(n), l.m0, l.m1, l.add_shift, inj ? 1 : 0};
                    st.push = push_bytes(push, 5);
                    st.gx = std::min<uint32_t>(groups, 65535u);
                    st.gy = (groups + st.gx - 1) / st.gx;
                }
                steps.push_back(std::move(st));
            }
            // The output slot is downloaded; it holds out_channels planes at its start.
            VkBufferArg& ob = bufs[static_cast<size_t>(m.out_slot)];
            std::vector<int32_t> whole(ob.bytes / sizeof(int32_t));
            ob.host = whole.data();
            ob.download = true;
            if (!vk.run_sequence(bufs, steps, err)) return false;
            for (int c = 0; c < m.out_channels; ++c)
                for (int y = t.y0; y < t.y1; ++y) {
                    const int32_t* s = whole.data() + c * tp + static_cast<size_t>(y - t.ey0) * we + (t.x0 - t.ex0);
                    int16_t* d = out + c * plane + static_cast<size_t>(y) * w + t.x0;
                    for (int x = 0; x < t.x1 - t.x0; ++x) d[x] = static_cast<int16_t>(s[x]);
                }
        }
        return true;
    } catch (...) {
        return fail(err, "exception during Vulkan inference");
    }
}
}  // namespace nn
}  // namespace holoscope
