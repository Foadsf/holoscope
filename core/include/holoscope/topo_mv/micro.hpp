// holoscope: multi-view depth at micro scale on top of the ported holoscan-core dense stage (namespace holoscope_mv).
// A reference view and its sources, each with intrinsics and one pose (global shutter; a rolling-shutter capture
// passes row poses through RowPoseView directly), give a z-depth map of the reference by the texture-gated plane
// sweep with SGM and its coarse-to-fine fill (depth_coarse_to_fine), then the speckle filter.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <vector>

#include "holoscope/topo_mv/dense.hpp"

namespace holoscope_mv {

struct MvView {
    const uint8_t* image = nullptr;  // undistorted luma
    int width = 0, height = 0, stride = 0;
    double fx = 0, fy = 0, cx = 0, cy = 0;
    double R[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};  // camera to world, row-major
    double C[3] = {0, 0, 0};                    // camera centre, world
};

struct MvDepthParams {
    double depth_min = 0.09, depth_max = 0.13;  // metres, labels uniform in 1/z
    int num_depths = 128;
    int levels = 3;
    int speckle_px = 0;  // < 0: off; 0: w*h/10000
    float speckle_rel = 0.01f;
};

struct MvDepthStats {
    int valid = 0, removed_speckles = 0;
    long long px_level[4] = {0, 0, 0, 0};
};

// z-depth (metres, 0 = none) of `ref` from `sources`; depth_out has ref.width * ref.height entries.
int mv_depth(const MvView& ref, const MvView* sources, int num_sources, const MvDepthParams& p, float* depth_out,
             MvDepthStats* stats);

}  // namespace holoscope_mv
