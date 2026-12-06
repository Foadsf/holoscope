// Degenerate inputs to topo_mv (issue #90): so3_log at and near 180 degrees, smallest_eigs whose basis collapses
// onto one unit vector, the tracker with fx = 0 (a NaN prediction), vi_bundle_adjust with no pass to run and
// mv_poses without an error string. Each used to return a wrong result, loop forever or dereference null.
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

#include "check.hpp"
#include "holoscope/topo_mv/linalg.hpp"
#include "holoscope/topo_mv/micro.hpp"
#include "holoscope/topo_mv/pose.hpp"

using namespace holoscope_mv;

namespace {

const double kPi = 3.14159265358979323846;

double max_abs_diff(const M3& a, const M3& b) {
    double e = 0;
    for (int i = 0; i < 9; ++i) e = std::max(e, std::abs(a[i] - b[i]));
    return e;
}

// The three axis-aligned half turns and one about a generic axis: angle pi, and exp(log(R)) = R. They returned
// a zero rotation (rot_angle_deg 0).
void test_so3_log_half_turn() {
    const V3 g = (1.0 / std::sqrt(14.0)) * V3{{1, -2, 3}};
    const M3 Rs[4] = {{{1, 0, 0, 0, -1, 0, 0, 0, -1}}, {{-1, 0, 0, 0, 1, 0, 0, 0, -1}},
                      {{-1, 0, 0, 0, -1, 0, 0, 0, 1}}, so3_exp(kPi * g)};
    for (const M3& R : Rs) {
        const V3 w = so3_log(R);
        CHECK(std::abs(norm(w) - kPi) < 1e-12);
        CHECK(max_abs_diff(so3_exp(w), R) < 1e-12);
        CHECK(std::abs(rot_angle_deg(eye3(), R) - 180.0) < 1e-9);
    }
    std::printf("  half turn: |log| = %.15f, angle %.12f deg\n", norm(so3_log(Rs[0])), rot_angle_deg(eye3(), Rs[0]));
}

// Just short of pi, log(exp(w)) = w. v / (2 sin(th)) lost about 1e-16 / d^2 at d from pi (2e-7 at 1e-4 before the\n// atan2 angle); small angles keep the formula they had.
void test_so3_log_near_half_turn() {
    const V3 a = (1.0 / std::sqrt(14.0)) * V3{{1, -2, 3}};
    double worst = 0;
    for (double d : {1e-9, 1e-6, 1e-4, 1e-2, 0.09, 0.11, 0.5}) {
        const V3 w = (kPi - d) * a;
        const V3 e = so3_log(so3_exp(w)) - w;
        worst = std::max(worst, norm(e));
    }
    CHECK(worst < 1e-12);
    for (double th : {0.0, 1e-8, 1e-3, 0.5, 2.0, 3.0}) {
        const V3 w = th * a;
        CHECK(norm(so3_log(so3_exp(w)) - w) < 1e-12);
    }
    std::printf("  near the half turn: worst |log(exp(w)) - w| = %.3g\n", worst);
}

// S = diag(1e300, 1, 1e300) (or with the 1 last): after two inverse iterations the first and third rows of the basis underflow to 0,
// every column is a multiple of that unit vector, and a degenerate column was replaced by it again and again.
void test_smallest_eigs_collapsed_basis() {
    for (int small : {1, 2}) {  // e_1, then e_2: the collapse hits column 1, then column 2
        const int n = 3;
        Mat S(n, n);
        for (int i = 0; i < n; ++i) S(i, i) = 1e300;
        S(small, small) = 1.0;
        std::vector<double> ev;
        Mat V;
        const bool ok = smallest_eigs(S, 1, &ev, &V);
        if (ok) CHECK(!ev.empty() && std::abs(ev[0] - 1.0) < 1e-9);
        std::printf("  collapsed basis: returned %s, smallest %.6g\n", ok ? "true" : "false", ok ? ev[0] : NAN);
    }
}

// fx = 0 makes the rotation prediction NaN; NaN passed lk_point's bounds tests and its int cast reached
// reflect101(INT_MIN), which never returned. Identical textured frames: with a valid fx every corner tracks.
void test_tracker_nan_guess() {
    const int w = 96, h = 96;
    std::vector<uint8_t> img(static_cast<size_t>(w) * h);
    uint64_t st = 0x2545F4914F6CDD1Dull;
    std::vector<uint8_t> blk(24 * 24);
    for (auto& b : blk) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        b = static_cast<uint8_t>(st % 256);
    }
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) img[static_cast<size_t>(y) * w + x] = blk[static_cast<size_t>(y / 4) * 24 + x / 4];
    const std::vector<GrayImage> frames(3, GrayImage{img.data(), w, h, w});
    const std::vector<M3> R_rel(2, eye3());
    for (double fx : {100.0, 0.0}) {
        Intrinsics K;
        K.fx = fx;
        K.fy = 100;
        K.cx = w / 2.0;
        K.cy = h / 2.0;
        const Tracks t = track_frames(frames, K, R_rel);
        if (fx > 0) CHECK(t.n_tracks > 0);
        std::printf("  tracker fx = %g: %d tracks\n", fx, t.n_tracks);
    }
}

// outer = 0 without stereo runs no pass, so no problem exists; the posterior dereferenced the null problem.
void test_vi_ba_no_pass() {
    GyroIntegrator g;
    FrameTiming tm;
    SfmResult sfm;
    ScaleResult sc;
    IntraFrameMotion intra;
    ViBaOptions opt;
    opt.outer = 0;
    Intrinsics K;
    K.fx = K.fy = 100;
    CHECK(!vi_bundle_adjust(K, g, tm, {}, {}, &sfm, &sc, &intra, opt));
}

// The error string is optional: mv_poses wrote through a null pointer on its first failure.
void test_mv_poses_null_error() {
    Intrinsics K;
    K.fx = K.fy = 100;
    MvPoses out;
    CHECK(!mv_poses({}, MvImu{}, MvImu{}, K, MvPoseOptions{}, &out, nullptr));
}

}  // namespace

int main() {
    test_so3_log_half_turn();
    test_so3_log_near_half_turn();
    test_smallest_eigs_collapsed_basis();
    test_tracker_nan_guess();
    test_vi_ba_no_pass();
    test_mv_poses_null_error();
    return check::finish("test_mv_degenerate");
}
