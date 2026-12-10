// SPDX-License-Identifier: Apache-2.0
#include "holoscope/topo_mv/micro.hpp"

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdio>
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
    if (!ref.image || !sources || !depth_out || num_sources < 1 || ref.width <= 0 || ref.height <= 0) return -1;
    for (int i = 0; i < num_sources; ++i)
        if (!sources[i].image) return -1;  // a null source image used to reach census5x5 unguarded (CO-3)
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

// ------------------------------------------------------------------------------------------------ poses
// Ported from holoscan-core (https://github.com/Foadsf/holoscan-core) core/src/recon.cpp at 0dda201, Apache-2.0:
// PoseEstimate::pose_at_rows and the steps of estimate_poses, with the capture file replaced by MvFrame/MvImu.
namespace {
std::string fmt(const char* f, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, f);
    std::vsnprintf(buf, sizeof buf, f, ap);
    va_end(ap);
    return buf;
}
}  // namespace

void MvPoses::pose_at_rows(int frame, std::vector<double>* R9, std::vector<double>* C3) const {
    const int h = timing.height, n = static_cast<int>(p_wc.size());
    R9->resize(9 * static_cast<size_t>(h));
    C3->resize(3 * static_cast<size_t>(h));
    const double td = sfm.t_d;
    std::vector<double> an;
    if (!intra.valid()) an = timing.anchors(gyro, td);
    for (int r = 0; r < h; ++r) {
        const double t = timing.row_time(gyro, frame, r, td);
        const M3 R = R_align * gyro.rotation_s(t, &sfm.b_g);
        std::copy(R.begin(), R.end(), R9->begin() + 9 * r);
        V3 C;
        if (intra.valid()) {
            C = p_wc[frame] + R_align * intra.metric(frame, r, td);
        } else {  // sfm.interp_weights with INTERP_ORDER 2 (linear between the bracketing anchors)
            const int k = std::min(2, n);
            const int ia = t >= an[frame] ? frame : frame - 1;
            const int k0 = std::max(0, std::min(ia - (k / 2 - 1), n - k));
            if (k == 1) {
                C = p_wc[k0];
            } else {
                const double T0 = an[k0], T1 = an[k0 + 1];
                C = ((t - T1) / (T0 - T1)) * p_wc[k0] + ((t - T0) / (T1 - T0)) * p_wc[k0 + 1];
            }
        }
        std::copy(C.begin(), C.end(), C3->begin() + 3 * r);
    }
}

bool mv_poses(const std::vector<MvFrame>& frames, const MvImu& gyro_c, const MvImu& acc_c, const Intrinsics& K,
              const MvPoseOptions& opt, MvPoses* out, std::string* error) {
    std::string no_error;
    if (!error) error = &no_error;  // the message is optional (issue #90)
    const int n = static_cast<int>(frames.size());
    auto emit = [&](const std::string& s) { out->log += s + "\n"; };
    if (n < 3) {
        *error = "need at least 3 frames";
        return false;
    }
    if (gyro_c.t_ns.size() < 10 || acc_c.t_ns.size() < 10) {
        *error = "too few gyroscope/accelerometer events for visual-inertial recon";
        return false;
    }
    out->K = K;
    out->t_acc = acc_c.t_ns;
    out->acc = acc_c.v;
    out->gyro = GyroIntegrator(gyro_c.t_ns, gyro_c.v);
    const GyroIntegrator& gyro = out->gyro;
    FrameTiming& tm = out->timing;
    tm.t_sensor_ns.clear();
    tm.exposure_s.clear();
    tm.skew_s.clear();
    double readout_prior_ms = 0;
    for (const auto& f : frames) {
        tm.t_sensor_ns.push_back(f.t_sensor_ns);
        tm.exposure_s.push_back(f.exposure_s);
        tm.skew_s.push_back(f.skew_s);
        readout_prior_ms += f.skew_s * 1e3 / n;
    }
    tm.height = frames[0].image.height;

    // tracks
    const std::vector<double> a0 = tm.anchors(gyro, opt.t_d0);
    std::vector<M3> R_rel(n - 1);
    {
        M3 prev = gyro.rotation_s(a0[0]);
        for (int i = 0; i + 1 < n; ++i) {
            const M3 cur = gyro.rotation_s(a0[i + 1]);
            R_rel[i] = transpose(prev) * cur;
            prev = cur;
        }
    }
    std::vector<GrayImage> imgs(n);
    for (int i = 0; i < n; ++i) imgs[i] = frames[i].image;
    TrackerParams tp;
    tp.max_features = opt.max_features;
    Tracks tr = track_frames(imgs, out->K, R_rel, tp);
    if (out->K.has_distortion())
        for (size_t o = 0; o < tr.size(); ++o) out->K.undistort_pixel(tr.u[o], tr.v[o], &tr.u[o], &tr.v[o]);
    emit(fmt("tracks: %d tracks, %zu observations over %d frames", tr.n_tracks, tr.size(), n));
    if (tr.n_tracks < 8) {
        *error = fmt("only %d feature tracks: not enough texture or motion", tr.n_tracks);
        return false;
    }

    // linear init and rolling-shutter BA
    std::vector<int> kf;
    std::vector<char> kf_mask;
    if (opt.pose_keyframes) {
        kf = pose_keyframes(tr, out->K, gyro, tm, opt.t_d0, opt.keyframes);
        if (static_cast<int>(kf.size()) >= n || kf.size() < 5) kf.clear();
    }
    if (!kf.empty()) {
        kf_mask.assign(n, 0);
        for (int f : kf) kf_mask[f] = 1;
    }
    std::vector<V3> P0, X0;
    LinearInitInfo li;
    if (!linear_init(out->K, gyro, tm, tr, opt.t_d0, &P0, &X0, &li)) {
        *error = "linear initialisation failed";
        return false;
    }
    emit(fmt("linear init: eig_ratio %.1f, positive depth %.3f", li.eig_ratio, li.positive_depth));
    BaOptions bo;
    bo.keyframe = kf_mask;
    SfmResult sfm = bundle_adjust(out->K, gyro, tm, tr, P0, X0, opt.t_d0, bo, nullptr);
    emit(fmt("BA: rms %.3f px, inliers %.3f, t_d %.3f ms", sfm.rms_px, sfm.inlier_ratio, sfm.t_d * 1e3));

    // loosely coupled scale, then the tightly coupled VI-BA
    auto anchor_ns = [&](double td) {
        const std::vector<double> a = tm.anchors(gyro, td);
        std::vector<int64_t> rr(a.size());
        for (size_t i = 0; i < a.size(); ++i) rr[i] = gyro.t0_ns + static_cast<int64_t>(std::llround(a[i] * 1e9));
        return rr;
    };
    const std::vector<M3> cov = position_covariance(out->K, gyro, tm, sfm);
    const ScaleResult sc0 = estimate_scale(sfm.positions, anchor_ns(sfm.t_d), gyro, out->t_acc, out->acc, sfm.b_g, &cov);
    out->scale_loose = sc0.s;
    emit(fmt("scale (loose): s %.4f (naive %.4f), sigma_acc %.5f", sc0.s, sc0.linear_s, sc0.sigma_acc));
    ScaleResult sc = sc0, sc_init = sc0;
    if (!(sc0.s > 0) && sc0.linear_s > 0) {
        const std::vector<double> an = tm.anchors(gyro, sfm.t_d);
        const std::vector<int64_t> ans = anchor_ns(sfm.t_d);
        const double s0 = sc0.linear_s;
        sc_init.s = s0;
        sc_init.v.assign(n, V3{});
        for (int k = 0; k < n; ++k) {
            const int a = std::max(k - 1, 0), b = std::min(k + 1, n - 1);
            if (an[b] > an[a]) sc_init.v[k] = (s0 / (an[b] - an[a])) * (sfm.positions[b] - sfm.positions[a]);
        }
        V3 fsum{};
        for (int k = 0; k < n; ++k)
            fsum = fsum + gyro.rotation_s(an[k], &sfm.b_g) * interp3(out->t_acc, out->acc, static_cast<double>(ans[k]));
        const double gn = norm(fsum);
        sc_init.g_w = gn > 0 ? (-9.80665 / gn) * fsum : v3(0, 9.80665, 0);
        sc_init.b_a = V3{};
        emit(fmt("loose scale %.4f is not positive; VI-BA starts from the linear estimate %.4f", sc0.s, s0));
    }
    out->intra = IntraFrameMotion();
    if (opt.vi_outer > 0) {
        SfmResult sfm_vi = sfm;
        ScaleResult sc_vi = sc_init;
        IntraFrameMotion intra;
        ViBaOptions vo;
        vo.outer = opt.vi_outer;
        vo.keyframe = kf_mask;
        vo.readout = readout_prior_ms > 0 ? opt.readout : "off";
        vo.readout_prior_sigma = opt.readout_prior_sigma;
        const bool ok = vi_bundle_adjust(out->K, gyro, tm, out->t_acc, out->acc, &sfm_vi, &sc_vi, &intra, vo,
                                         [&](const std::string& s) { emit(s); }, nullptr);
        if (ok && std::isfinite(sc_vi.s) && sc_vi.s > 0) {
            sfm = std::move(sfm_vi);
            sc = sc_vi;
            if (sfm.readout.scale != 1.0) {
                tm = tm.with_readout(sfm.readout.scale);
                intra = IntraFrameMotion(sc.s, sc.v, sc.g_w, sc.b_a, tm, gyro, out->t_acc, out->acc, sfm.b_g, sfm.t_d);
            }
            out->intra = intra;
        } else {
            emit(fmt("VI-BA returned s = %g; keeping the loosely coupled scale", sc_vi.s));
        }
    }
    emit(fmt("scale: s %.4f +- %.4f, t_d %.3f ms", sc.s, sc.sigma_s, sfm.t_d * 1e3));

    // metric, gravity-aligned outputs
    const std::vector<double> as_ = tm.anchors(gyro, sfm.t_d);
    const M3 Ra = gravity_alignment(sc.g_w);
    out->R_align = Ra;
    out->R_wc.resize(n);
    out->p_wc.resize(n);
    for (int i = 0; i < n; ++i) {
        out->R_wc[i] = Ra * gyro.rotation_s(as_[i], &sfm.b_g);
        out->p_wc[i] = Ra * (sc.s * sfm.positions[i]);
    }
    out->points_w.resize(sfm.points.size());
    for (size_t i = 0; i < sfm.points.size(); ++i) out->points_w[i] = Ra * (sc.s * sfm.points[i]);
    out->sfm = std::move(sfm);
    out->scale = sc;
    return true;
}

}  // namespace holoscope_mv
