// SPDX-License-Identifier: Apache-2.0
#include "holoscope/topo_mv/micro.hpp"

#include <algorithm>
#include <memory>

namespace holoscope_mv {

namespace {
struct RowPoses {
    std::vector<double> R, C;
    RowPoseView v;
};

std::unique_ptr<RowPoses> row_view(const MvView& m) {
    std::unique_ptr<RowPoses> r(new RowPoses);
    r->R.resize(9 * static_cast<size_t>(m.height));
    r->C.resize(3 * static_cast<size_t>(m.height));
    for (int y = 0; y < m.height; ++y) {
        std::copy(m.R, m.R + 9, r->R.begin() + 9 * static_cast<size_t>(y));
        std::copy(m.C, m.C + 3, r->C.begin() + 3 * static_cast<size_t>(y));
    }
    RowPoseView& v = r->v;
    v.width = m.width;
    v.height = m.height;
    v.fx = m.fx;
    v.fy = m.fy;
    v.cx = m.cx;
    v.cy = m.cy;
    v.image = m.image;
    v.stride = m.stride;
    v.R = r->R.data();
    v.C = r->C.data();
    return r;
}
}  // namespace

int mv_depth(const MvView& ref, const MvView* sources, int num_sources, const MvDepthParams& p, float* depth_out,
             MvDepthStats* stats) {
    if (!ref.image || !depth_out || num_sources < 1 || ref.width <= 0 || ref.height <= 0) return -1;
    auto rv = row_view(ref);
    std::vector<std::unique_ptr<RowPoses>> sv;
    std::vector<RowPoseView> srcs;
    for (int i = 0; i < num_sources; ++i) {
        sv.push_back(row_view(sources[i]));
        srcs.push_back(sv.back()->v);
    }
    SweepParams sp;
    sp.num_depths = p.num_depths;
    sp.depth_min = p.depth_min;
    sp.depth_max = p.depth_max;
    CoarseToFineParams cp;
    cp.levels = p.levels;
    CoarseToFineStats cs;
    const int n = depth_coarse_to_fine(rv->v, srcs.data(), num_sources, sp, cp, SweepFn(), depth_out, nullptr, &cs);
    int removed = 0;
    if (p.speckle_px >= 0) {
        const int min_px = p.speckle_px > 0 ? p.speckle_px : std::max(1, ref.width * ref.height / 10000);
        // one sweep label in inverse depth, as recon sets it
        const double inv_tol = (1.0 / p.depth_min - 1.0 / p.depth_max) / std::max(1, p.num_depths - 1);
        removed = filter_depth_speckles(depth_out, ref.width, ref.height, p.speckle_rel, min_px, inv_tol);
    }
    if (stats) {
        stats->valid = n - removed;
        stats->removed_speckles = removed;
        for (int k = 0; k < 4; ++k) stats->px_level[k] = cs.px_level[k];
    }
    return n - removed;
}

}  // namespace holoscope_mv
