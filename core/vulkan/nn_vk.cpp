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

bool run_vk(VkCompute& vk, const Model& m, const int16_t* in, int w, int h, int16_t* out, int tile, std::string* err,
            bool inject_error) {
    try {
        if (!in || !out || w <= 0 || h <= 0) return fail(err, "invalid arguments");
        if (!validate_model(m, err)) return false;
        std::vector<PackedConv> packed(m.layers.size());
        for (size_t i = 0; i < m.layers.size(); ++i)
            if (m.layers[i].type == LayerType::Conv) packed[i] = pack(m.layers[i]);
        const std::vector<Tile> tiles = make_tiles(w, h, tile > 0 ? tile : 512, m.radius());
        const size_t plane = static_cast<size_t>(w) * h;
        for (size_t ti = 0; ti < tiles.size(); ++ti) {
            const Tile& t = tiles[ti];
            const int we = t.ex1 - t.ex0, he = t.ey1 - t.ey0;
            const size_t tp = static_cast<size_t>(we) * he;
            std::vector<std::vector<int32_t>> slot(static_cast<size_t>(m.num_slots));
            slot[0].resize(static_cast<size_t>(m.in_channels) * tp);
            for (int c = 0; c < m.in_channels; ++c)
                for (int y = 0; y < he; ++y)
                    for (int x = 0; x < we; ++x)
                        slot[0][c * tp + static_cast<size_t>(y) * we + x] =
                            in[c * plane + static_cast<size_t>(t.ey0 + y) * w + t.ex0 + x];
            for (size_t li = 0; li < m.layers.size(); ++li) {
                const Layer& l = m.layers[li];
                const bool inj = inject_error && ti == 0 && li + 1 == m.layers.size();
                std::vector<int32_t> dst(static_cast<size_t>(l.cout) * tp);
                std::vector<VkBufferArg> bufs;
                if (l.type == LayerType::Conv) {
                    PackedConv& p = packed[li];
                    bufs.resize(4);
                    bufs[0].host = slot[static_cast<size_t>(l.src0)].data();
                    bufs[0].bytes = slot[static_cast<size_t>(l.src0)].size() * sizeof(int32_t);
                    bufs[1].host = p.wt.data();
                    bufs[1].bytes = p.wt.size() * sizeof(int32_t);
                    bufs[2].host = p.prm.data();
                    bufs[2].bytes = p.prm.size() * sizeof(int32_t);
                    bufs[3].host = dst.data();
                    bufs[3].bytes = dst.size() * sizeof(int32_t);
                    bufs[3].upload = false;
                    bufs[3].download = true;
                    const int32_t push[8] = {we, he, l.cin, l.cout, p.g4, l.k, l.relu ? 1 : 0, inj ? 1 : 0};
                    if (!vk.run(holoscope_vk_spv::kNnConv, holoscope_vk_spv::kNnConvWords, bufs, push, sizeof push,
                                static_cast<uint32_t>((we + 7) / 8), static_cast<uint32_t>((he + 7) / 8),
                                static_cast<uint32_t>(p.g4), err))
                        return false;
                } else {
                    bufs.resize(3);
                    bufs[0].host = slot[static_cast<size_t>(l.src0)].data();
                    bufs[0].bytes = slot[static_cast<size_t>(l.src0)].size() * sizeof(int32_t);
                    bufs[1].host = slot[static_cast<size_t>(l.src1)].data();
                    bufs[1].bytes = slot[static_cast<size_t>(l.src1)].size() * sizeof(int32_t);
                    bufs[2].host = dst.data();
                    bufs[2].bytes = dst.size() * sizeof(int32_t);
                    bufs[2].upload = false;
                    bufs[2].download = true;
                    const uint32_t groups = static_cast<uint32_t>((dst.size() + 63) / 64);
                    const uint32_t gx = std::min<uint32_t>(groups, 65535u), gy = (groups + gx - 1) / gx;
                    const int32_t push[5] = {static_cast<int32_t>(dst.size()), l.m0, l.m1, l.add_shift, inj ? 1 : 0};
                    if (!vk.run(holoscope_vk_spv::kNnAdd, holoscope_vk_spv::kNnAddWords, bufs, push, sizeof push, gx,
                                gy, 1, err))
                        return false;
                }
                slot[static_cast<size_t>(l.dst)] = std::move(dst);
            }
            const std::vector<int32_t>& o = slot[static_cast<size_t>(m.out_slot)];
            for (int c = 0; c < m.out_channels; ++c)
                for (int y = t.y0; y < t.y1; ++y)
                    for (int x = t.x0; x < t.x1; ++x)
                        out[c * plane + static_cast<size_t>(y) * w + x] =
                            static_cast<int16_t>(o[c * tp + static_cast<size_t>(y - t.ey0) * we + (x - t.ex0)]);
        }
        return true;
    } catch (...) {
        return fail(err, "exception during Vulkan inference");
    }
}

}  // namespace nn
}  // namespace holoscope
