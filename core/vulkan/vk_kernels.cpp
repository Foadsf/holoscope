// SPDX-License-Identifier: Apache-2.0
#include "vk_kernels.hpp"

#include <algorithm>
#include <cstddef>
#include <vector>

#include "focus_ml_spv.h"

namespace holoscope {

bool vk_modified_laplacian(VkCompute& vk, const uint8_t* img, int w, int h, int stride, int32_t* out,
                           std::string* err, bool inject_error) {
    if (!img || !out || w <= 0 || h <= 0 || stride < w) {
        if (err) *err = "invalid arguments";
        return false;
    }
    const size_t in_bytes = static_cast<size_t>(h - 1) * stride + w;
    std::vector<uint8_t> in((in_bytes + 3) & ~static_cast<size_t>(3), 0);
    for (int y = 0; y < h; ++y)
        std::copy(img + static_cast<size_t>(y) * stride, img + static_cast<size_t>(y) * stride + w,
                  in.begin() + static_cast<ptrdiff_t>(static_cast<size_t>(y) * stride));
    std::vector<VkBufferArg> bufs(2);
    bufs[0].host = in.data();
    bufs[0].bytes = in.size();
    bufs[1].host = out;
    bufs[1].bytes = static_cast<size_t>(w) * h * sizeof(int32_t);
    bufs[1].upload = false;
    bufs[1].download = true;
    const int32_t push[4] = {w, h, stride, inject_error ? 1 : 0};
    return vk.run(holoscope_vk_spv::kFocusMl, holoscope_vk_spv::kFocusMlWords, bufs, push, sizeof push,
                  static_cast<uint32_t>((w + 15) / 16), static_cast<uint32_t>((h + 15) / 16), 1, err);
}

}  // namespace holoscope
