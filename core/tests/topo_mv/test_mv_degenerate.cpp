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

// A source view with a null image is refused (CO-3): it used to segfault in census5x5.
void test_mv_depth_null_source() {
    const int W = 16, H = 16;
    std::vector<uint8_t> ref_img(static_cast<size_t>(W) * H, 128);
    MvView ref;
    ref.image = ref_img.data();
    ref.width = W;
    ref.height = H;
    ref.stride = W;
    ref.fx = ref.fy = 100;
    ref.cx = ref.cy = 8;
    MvView src = ref;
    src.C[0] = 0.01;
    std::vector<float> depth(static_cast<size_t>(W) * H, 0);
    MvDepthParams p;
    p.num_depths = 8;
    p.levels = 1;
    p.speckle_px = -1;
    MvView null_src = src;
    null_src.image = nullptr;
    CHECK(mv_depth(ref, &null_src, 1, p, depth.data(), nullptr) == -1);
    CHECK(mv_depth(ref, &src, 1, p, depth.data(), nullptr) >= 0);  // the same views with an image work
}

// Short IMU input must not read out of bounds (CO-5): locate() read t[1] with one sample, interp3() read ts[0]
// with none. A 0/1-sample gyro has no interval to interpolate, so its rotation is the identity.
void test_short_imu() {
    const GyroIntegrator g1(std::vector<int64_t>{1000}, std::vector<V3>{v3(0.1, 0.2, 0.3)});
    const M3 R1 = g1.rotation_s(0.0);
    CHECK(max_abs_diff(R1, eye3()) == 0.0);
    const GyroIntegrator g0(std::vector<int64_t>{}, std::vector<V3>{});
    CHECK(max_abs_diff(g0.rotation_s(0.0), eye3()) == 0.0);
    const V3 v = interp3(std::vector<int64_t>{}, std::vector<V3>{}, 0.0);
    CHECK(v[0] == 0.0 && v[1] == 0.0 && v[2] == 0.0);
    const V3 one = interp3(std::vector<int64_t>{1000}, std::vector<V3>{v3(1, 2, 3)}, 5000.0);
    CHECK(one[0] == 1.0 && one[1] == 2.0 && one[2] == 3.0);
}

// Non-monotonic anchor times leave IntraFrameMotion invalid (CO-6): a reversed span made (hi - lo) negative and
// its ceil() wrap to a gigantic allocation (bad_alloc). Monotonic anchors still build a valid object.
void test_intra_frame_motion_anchor_order() {
    std::vector<int64_t> t;
    std::vector<V3> w;
    for (int i = 0; i < 200; ++i) {
        t.push_back(i * 5000000LL);
        w.push_back(v3(0.01, 0.0, 0.0));
    }
    const GyroIntegrator g(t, w);
    std::vector<int64_t> t_acc;
    std::vector<V3> acc;
    for (int i = 0; i < 200; ++i) {
        t_acc.push_back(i * 5000000LL);
        acc.push_back(v3(0, 0, 9.81));
    }
    const std::vector<V3> v(3, V3{});
    FrameTiming tm;
    tm.exposure_s = {0.01, 0.01, 0.01};
    tm.skew_s = {0.01, 0.01, 0.01};
    tm.height = 100;
    tm.t_sensor_ns = {1000000000LL, 0, -2000000000LL};  // out of order: last anchor < first
    const IntraFrameMotion bad(1.0, v, v3(0, 0, -9.81), V3{}, tm, g, t_acc, acc, V3{}, 0.0);
    CHECK(!bad.valid());
    tm.t_sensor_ns = {0, 1000000000LL, 2000000000LL};
    const IntraFrameMotion ok(1.0, v, v3(0, 0, -9.81), V3{}, tm, g, t_acc, acc, V3{}, 0.0);
    CHECK(ok.valid());
}

}  // namespace

int main() {
    test_so3_log_half_turn();
    test_so3_log_near_half_turn();
    test_smallest_eigs_collapsed_basis();
    test_tracker_nan_guess();
    test_vi_ba_no_pass();
    test_mv_poses_null_error();
    test_mv_depth_null_source();
    test_short_imu();
    test_intra_frame_motion_anchor_order();
    return check::finish("test_mv_degenerate");
}
