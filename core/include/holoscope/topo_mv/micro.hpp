// holoscope: multi-view depth at micro scale on top of the ported holoscan-core dense stage (namespace holoscope_mv).
// A reference view and its sources, each with intrinsics and one pose (global shutter; a rolling-shutter capture
// passes row poses through RowPoseView directly), give a z-depth map of the reference by the texture-gated plane
// sweep with SGM and its coarse-to-fine fill (depth_coarse_to_fine), then the speckle filter.
// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <vector>

#include <string>

#include "holoscope/topo_mv/dense.hpp"
#include "holoscope/topo_mv/pose.hpp"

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
    int num_depths = 512;  // labels must be finer than the heights measured (sub-label refinement locks by a
                           // fraction of a label): 512 over 85-115 mm is 0.06 mm per label at 100 mm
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

// ------------------------------------------------------------------------------------------------ poses
// The pose stage of holoscan-core's estimate_poses (recon.cpp) behind a small input instead of its CaptureFile:
// gyro attitude, KLT tracks seeded by the gyro, keyframes, linear initialisation, rolling-shutter bundle
// adjustment, loosely coupled IMU scale, then the tightly coupled VI-BA, gravity alignment. The stereo, marker,
// long-track and profile branches are left out (not used at micro scale); the code of each step is unchanged.
struct MvFrame {
    GrayImage image;
    int64_t t_sensor_ns = 0;   // start of exposure of the first row, on the IMU clock
    double exposure_s = 0, skew_s = 0;
};
struct MvImu {
    std::vector<int64_t> t_ns;
    std::vector<V3> v;  // camera frame
};
struct MvPoseOptions {
    int max_features = 400;
    bool pose_keyframes = true;
    KeyframeOptions keyframes;
    double t_d0 = 0.0;
    int vi_outer = 3;
    std::string readout = "auto";
    double readout_prior_sigma = 0.1;
};
struct MvPoses {
    MvPoses() = default;
    MvPoses(const MvPoses&) = delete;  // intra points at timing/gyro
    MvPoses& operator=(const MvPoses&) = delete;
    Intrinsics K;
    FrameTiming timing;
    GyroIntegrator gyro;
    std::vector<int64_t> t_acc;
    std::vector<V3> acc;
    SfmResult sfm;
    ScaleResult scale;
    double scale_loose = 0;
    M3 R_align = eye3();
    std::vector<M3> R_wc;
    std::vector<V3> p_wc, points_w;
    IntraFrameMotion intra;
    std::string log;
    // Camera-to-world rotation (row-major) and centre for rows [0, height) of a frame (rolling shutter).
    void pose_at_rows(int frame, std::vector<double>* R9, std::vector<double>* C3) const;
};

bool mv_poses(const std::vector<MvFrame>& frames, const MvImu& gyro_c, const MvImu& acc_c, const Intrinsics& K,
              const MvPoseOptions& opt, MvPoses* out, std::string* error);

}  // namespace holoscope_mv
