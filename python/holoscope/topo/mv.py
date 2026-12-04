"""Multi-view height at micro scale: the core's ported plane sweep (hsp_mv_depth), a heightfield multi-view renderer
for twin truth, and G-TOPO-TWIN-2.

Twin results test the code only and are never phone measurements. The renderer casts each pixel's ray against a
textured heightfield made of a base plane and raised blocks with vertical walls. It shares nothing with the estimator,
which sees only the images and poses perturbed by IMU-like noise.
"""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass, field

import numpy as np

# Camera looking down the world -z axis: camera x = world x, camera y = world -y, camera z = world -z.
R_DOWN = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])


def _lib() -> C.CDLL:
    from .. import native

    L = native.lib()
    if not getattr(L, "_hsp_mv_sigs", False):
        vp, i, d = C.c_void_p, C.c_int, C.c_double
        L.hsp_mv_depth.restype = i
        L.hsp_mv_depth.argtypes = [i, i, i, C.POINTER(C.c_void_p), vp, vp, vp, i, vp, i, d, d, i, i, i, vp]
        L._hsp_mv_sigs = True
    return L


@dataclass
class View:
    image: np.ndarray  # (h, w) uint8, undistorted
    K: np.ndarray  # fx, fy, cx, cy
    R: np.ndarray  # camera to world, 3x3
    C: np.ndarray  # centre, world (m)


def mv_depth(views: list[View], ref: int, sources: list[int], depth_min: float, depth_max: float,
             num_depths: int = 128, levels: int = 3, speckle_px: int = 0) -> np.ndarray:
    """z-depth (m, NaN = none) of view `ref` from the core's plane sweep with SGM."""
    L = _lib()
    h, w = views[0].image.shape
    imgs = [np.ascontiguousarray(v.image, dtype=np.uint8) for v in views]
    ptrs = (C.c_void_p * len(imgs))(*[im.ctypes.data for im in imgs])
    K4 = np.ascontiguousarray(np.array([v.K for v in views], dtype=np.float64))
    R9 = np.ascontiguousarray(np.array([v.R for v in views], dtype=np.float64))
    C3 = np.ascontiguousarray(np.array([v.C for v in views], dtype=np.float64))
    src = np.ascontiguousarray(np.array(sources, dtype=np.int32))
    out = np.zeros((h, w), np.float32)
    n = L.hsp_mv_depth(w, h, len(views), ptrs, K4.ctypes.data, R9.ctypes.data, C3.ctypes.data, ref, src.ctypes.data,
                       len(sources), depth_min, depth_max, num_depths, levels, speckle_px, out.ctypes.data)
    if n < 0:
        raise ValueError(f"hsp_mv_depth failed ({n})")
    out[out <= 0] = np.nan
    return out


def backproject(view: View, depth: np.ndarray) -> np.ndarray:
    """World points (h, w, 3) of a z-depth map."""
    h, w = depth.shape
    fx, fy, cx, cy = view.K
    u, v = np.meshgrid(np.arange(w), np.arange(h))
    d = np.stack([(u - cx) / fx, (v - cy) / fy, np.ones_like(depth, dtype=np.float64)], -1) * depth[..., None]
    return d @ view.R.T + view.C


def rot(axis: str, deg: float) -> np.ndarray:
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return {"x": np.array([[1, 0, 0], [0, c, -s], [0, s, c]]), "y": np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]),
            "z": np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])}[axis]


def look_at(C_w: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Camera-to-world rotation looking from C_w at target, with camera x close to world x."""
    z = target - C_w
    z = z / np.linalg.norm(z)
    x = np.array([1.0, 0.0, 0.0]) - z[0] * z
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.stack([x, y, z], 1)


@dataclass
class Heightfield:
    """Base plane z = 0 with raised rectangular blocks (x0, x1, y0, y1, height) in metres; texture on a grid."""
    blocks: list[tuple[float, float, float, float, float]]
    tex: np.ndarray  # texture values on a world grid
    tex_pitch: float  # metres per texel
    tex_origin: np.ndarray = field(default_factory=lambda: np.zeros(2))

    def height(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        z = np.zeros_like(x)
        for x0, x1, y0, y1, hb in self.blocks:
            z = np.where((x >= x0) & (x < x1) & (y >= y0) & (y < y1), np.maximum(z, hb), z)
        return z

    def texture(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        gx = (x - self.tex_origin[0]) / self.tex_pitch
        gy = (y - self.tex_origin[1]) / self.tex_pitch
        h, w = self.tex.shape
        gx = np.clip(gx, 0, w - 1.001)
        gy = np.clip(gy, 0, h - 1.001)
        x0, y0 = np.floor(gx).astype(int), np.floor(gy).astype(int)
        fx, fy = gx - x0, gy - y0
        t = self.tex
        return (t[y0, x0] * (1 - fx) + t[y0, x0 + 1] * fx) * (1 - fy) + (t[y0 + 1, x0] * (1 - fx)
                                                                         + t[y0 + 1, x0 + 1] * fx) * fy


def make_heightfield(rng: np.random.Generator, size_m: float = 0.04, pitch: float = 10e-6,
                     blocks=((-0.004, 0.006, -0.003, 0.004, 0.1e-3), (-0.012, -0.006, -0.006, 0.006, 0.5e-3))
                     ) -> Heightfield:
    n = int(size_m / pitch)
    tex = np.zeros((n, n))
    for sig, amp in ((6.0, 0.5), (15.0, 0.3), (40.0, 0.2)):  # 60-400 um features: a print, not pixel noise
        f = np.fft.rfft2(rng.standard_normal((n, n)))
        fy, fx = np.fft.fftfreq(n)[:, None], np.fft.rfftfreq(n)[None, :]
        layer = np.fft.irfft2(f * np.exp(-2 * (np.pi * sig) ** 2 * (fx ** 2 + fy ** 2)), s=(n, n))
        tex += amp * layer / layer.std()
    tex = np.clip(0.5 + tex / (4 * tex.std()), 0, 1)
    return Heightfield(list(blocks), tex, pitch, np.array([-size_m / 2, -size_m / 2]))


def render_view(hf: Heightfield, K: np.ndarray, R: np.ndarray, Cw: np.ndarray, h: int, w: int,
                rng: np.random.Generator, ss: int = 2, noise_dn: float = 1.5) -> np.ndarray:
    """Ray-cast the heightfield (top faces first, then the base plane), 2x2 supersampled, noise, 8 bits."""
    fx, fy, cx, cy = K
    acc = np.zeros((h, w))
    tops = sorted({b[4] for b in hf.blocks}, reverse=True) + [0.0]
    for sy in range(ss):
        for sx in range(ss):
            u, v = np.meshgrid(np.arange(w) + (sx + 0.5) / ss - 0.5, np.arange(h) + (sy + 0.5) / ss - 0.5)
            d = np.stack([(u - cx) / fx, (v - cy) / fy, np.ones_like(u)], -1) @ R.T
            val = np.full((h, w), np.nan)
            for zt in tops:
                t = (zt - Cw[2]) / d[..., 2]
                X, Y = Cw[0] + t * d[..., 0], Cw[1] + t * d[..., 1]
                hit = np.isnan(val) & (np.abs(hf.height(X, Y) - zt) < 1e-9)
                val[hit] = hf.texture(X[hit], Y[hit])
            acc += np.nan_to_num(val, nan=0.5)
    img = 25 + 200 * acc / (ss * ss) + rng.standard_normal((h, w)) * noise_dn
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def twin_mv(seed: int = 0, baseline_m: float = 0.026, z0: float = 0.100, w: int = 640, h: int = 480,
            f_px: float = 3071.4, rot_noise_deg: float = 0.02, pos_noise_m: float = 20e-6, delta_d_px: float = 0.1,
            num_depths: int = 512) -> dict:
    """G-TOPO-TWIN-2: five views on a 2B-wide arc converging on the target, the middle one the reference; poses given
    to the estimator are perturbed (rotation rot_noise_deg, position pos_noise_m, per view). Step heights are the
    median top-face height above a plane fitted to the base around each block."""
    rng = np.random.default_rng(seed)
    hf = make_heightfield(rng)
    K = np.array([f_px, f_px, (w - 1) / 2, (h - 1) / 2])
    xs = np.linspace(-baseline_m, baseline_m, 5)
    target = np.array([0.0, 0.0, 0.0])
    truth, given = [], []
    for x in xs:
        Cw = np.array([x, 0.3 * x, z0])
        R = look_at(Cw, target)
        img = render_view(hf, K, R, Cw, h, w, rng)
        truth.append(View(img, K, R, Cw))
        Rn = R @ rot("x", rng.normal(0, rot_noise_deg)) @ rot("y", rng.normal(0, rot_noise_deg))
        given.append(View(img, K, Rn, Cw + rng.normal(0, pos_noise_m, 3)))
    ref = 2
    depth = mv_depth(given, ref, [0, 1, 3, 4], 0.9 * z0, 1.1 * z0, num_depths=num_depths)  # same as srcs below
    P = backproject(given[ref], depth)
    ok = np.isfinite(depth)
    hz = P[..., 2]
    X, Y = P[..., 0], P[..., 1]
    base = ok & (hf.height(X, Y) == 0)
    margin = 0.0008
    steps = []
    srcs = [0, 1, 3, 4]
    B = float(np.median([np.linalg.norm(given[k].C - given[ref].C) for k in srcs]))
    T = 3 * delta_d_px * z0 ** 2 / (f_px * B)
    for x0, x1, y0, y1, hb in hf.blocks:
        top = ok & (X > x0 + margin) & (X < x1 - margin) & (Y > y0 + margin) & (Y < y1 - margin)
        ring = base & (X > x0 - 0.004) & (X < x1 + 0.004) & (Y > y0 - 0.004) & (Y < y1 + 0.004)
        ring &= ~((X > x0 - margin) & (X < x1 + margin) & (Y > y0 - margin) & (Y < y1 + margin))
        A = np.stack([np.ones(ring.sum()), X[ring], Y[ring]], 1)
        c = np.linalg.lstsq(A, hz[ring], rcond=None)[0]
        meas = float(np.median(hz[top] - (c[0] + c[1] * X[top] + c[2] * Y[top])))
        steps.append({"truth_mm": hb * 1e3, "measured_mm": meas * 1e3, "tolerance_mm": T * 1e3,
                      "evaluable": bool(T <= hb / 2), "cells": int(top.sum()),
                      "pass": bool(abs(meas - hb) <= T)})
    out = {"gate": "G-TOPO-TWIN-2", "source": "twin", "sim3d_twin": True, "renderer": "holoscope.topo.mv",
           "seed": seed, "baseline_mm": B * 1e3, "z_mm": z0 * 1e3, "f_px": f_px, "delta_d_px": delta_d_px,
           "rot_noise_deg": rot_noise_deg, "pos_noise_um": pos_noise_m * 1e6, "valid_fraction": float(ok.mean()),
           "steps": steps}
    out["pass"] = bool(all(s["pass"] for s in steps if s["evaluable"]) and any(s["evaluable"] for s in steps))
    return out
# ------------------------------------------------------------------------------------------- pose stage (burst)


def _lib_poses() -> C.CDLL:
    L = _lib()
    if not getattr(L, "_hsp_mv_pose_sigs", False):
        vp, i = C.c_void_p, C.c_int
        L.hsp_mv_poses.restype = i
        L.hsp_mv_poses.argtypes = [i, i, i, C.POINTER(C.c_void_p), vp, vp, vp, i, vp, vp, i, vp, vp, vp, i, vp, vp, vp]
        L._hsp_mv_pose_sigs = True
    return L


@dataclass
class Burst:
    images: list[np.ndarray]
    t_sensor_ns: np.ndarray
    exposure_s: np.ndarray
    skew_s: np.ndarray
    t_gyro_ns: np.ndarray
    gyro: np.ndarray  # (n, 3) rad/s, camera frame
    t_acc_ns: np.ndarray
    acc: np.ndarray  # (n, 3) m/s^2, camera frame
    K: np.ndarray


def mv_poses(b: Burst, vi_outer: int = 3) -> tuple[np.ndarray, np.ndarray, dict]:
    """The core's ported pose stage: (R_wc (n,3,3), C (n,3) metres, info)."""
    L = _lib_poses()
    h, w = b.images[0].shape
    n = len(b.images)
    imgs = [np.ascontiguousarray(im, dtype=np.uint8) for im in b.images]
    ptrs = (C.c_void_p * n)(*[im.ctypes.data for im in imgs])
    a = lambda x, t: np.ascontiguousarray(x, dtype=t)  # noqa: E731
    ts, ex, sk = a(b.t_sensor_ns, np.int64), a(b.exposure_s, np.float64), a(b.skew_s, np.float64)
    tg, g, ta, ac = a(b.t_gyro_ns, np.int64), a(b.gyro, np.float64), a(b.t_acc_ns, np.int64), a(b.acc, np.float64)
    K4 = a(b.K, np.float64)
    R = np.zeros((n, 9))
    Cc = np.zeros((n, 3))
    info = np.zeros(6)
    rc = L.hsp_mv_poses(w, h, n, ptrs, ts.ctypes.data, ex.ctypes.data, sk.ctypes.data, len(tg), tg.ctypes.data,
                        g.ctypes.data, len(ta), ta.ctypes.data, ac.ctypes.data, K4.ctypes.data, vi_outer,
                        R.ctypes.data, Cc.ctypes.data, info.ctypes.data)
    if rc != 0:
        raise RuntimeError(f"hsp_mv_poses failed ({rc})")
    return R.reshape(n, 3, 3), Cc, {"rms_px": info[0], "inliers": info[1], "scale": info[2], "sigma_s": info[3],
                                    "tracks": int(info[4]), "scale_loose": info[5]}


def _so3_log(R: np.ndarray) -> np.ndarray:
    c = np.clip((np.trace(R) - 1) / 2, -1, 1)
    th = np.arccos(c)
    w = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    return w * (0.5 if th < 1e-9 else th / (2 * np.sin(th)))


def burst_twin(hf: Heightfield, rng: np.random.Generator, duration_s: float = 2.0, fps: float = 20.0,
               baseline_m: float = 0.026, z0: float = 0.100, w: int = 640, h: int = 480, f_px: float = 3071.4,
               exposure_s: float = 0.004, gyro_noise: float = 0.004, acc_noise: float = 0.03,
               ) -> tuple[Burst, callable]:
    """A handheld burst: an arc from -B to +B in x with a wobble in y and z, always looking at the target; gyro and
    accelerometer at 500 Hz from the exact trajectory plus white noise and constant biases (camera frame, world z
    up, gravity -z). Returns the burst and the true pose function t -> (R_wc, C)."""
    T = duration_s
    target = np.zeros(3)

    def pose(t: float) -> tuple[np.ndarray, np.ndarray]:
        s = np.clip(t / T, 0, 1)
        Cw = np.array([-baseline_m * np.cos(np.pi * s), 0.3 * baseline_m * np.sin(2 * np.pi * s),
                       z0 + 0.002 * np.sin(np.pi * s)])
        R = look_at(Cw, target) @ rot("z", 1.5 * np.sin(2 * np.pi * s))
        return R, Cw

    K = np.array([f_px, f_px, (w - 1) / 2, (h - 1) / 2])
    t_frames = np.arange(0.05, T - 0.05, 1.0 / fps)
    images = []
    for t in t_frames:
        R, Cw = pose(t + exposure_s / 2)
        images.append(render_view(hf, K, R, Cw, h, w, rng))
    t_imu = np.arange(0.0, T, 0.002)
    dt = 1e-4
    gyro, acc = [], []
    g_w = np.array([0.0, 0.0, -9.80665])
    b_g, b_a = np.array([0.003, -0.002, 0.001]), np.array([0.02, -0.01, 0.015])
    for t in t_imu:
        R0, C0 = pose(t - dt)
        R1, C1 = pose(t)
        R2, C2 = pose(t + dt)
        omega = _so3_log(R0.T @ R2) / (2 * dt)
        pdd = (C2 - 2 * C1 + C0) / dt ** 2
        gyro.append(omega + b_g + rng.normal(0, gyro_noise, 3))
        acc.append(R1.T @ (pdd - g_w) + b_a + rng.normal(0, acc_noise, 3))
    t0 = 1_000_000_000
    b = Burst(images, (t0 + t_frames * 1e9).astype(np.int64), np.full(len(t_frames), exposure_s),
              np.zeros(len(t_frames)), (t0 + t_imu * 1e9).astype(np.int64), np.array(gyro),
              (t0 + t_imu * 1e9).astype(np.int64), np.array(acc), K)
    return b, pose


def twin_mv_burst(seed: int = 0, baseline_m: float = 0.026, delta_d_px: float = 0.1, num_depths: int = 512,
                  n_sources: int = 4, scale_from: str = "card") -> dict:
    """G-TOPO-TWIN-2 end to end: burst -> ported pose stage (tracks, BA, IMU scale, VI-BA) -> plane sweep of the
    middle frame -> step heights above a plane fitted to the base around each block, in the reconstruction's frame.

    scale_from "imu" keeps the VI-BA's metric scale; "card" rescales the reconstruction so that a printed 20 mm
    length on the base plane (as the card's ruler on the bench) has its printed length: the twin picks two base
    points 20 mm apart through the true pose and measures them in the reconstruction."""
    rng = np.random.default_rng(seed)
    hf = make_heightfield(rng)
    b, true_pose = burst_twin(hf, rng, baseline_m=baseline_m)
    R, Cc, info = mv_poses(b)
    n = len(b.images)
    views = [View(b.images[i], b.K, R[i], Cc[i]) for i in range(n)]
    ref = n // 2
    z_est = float(np.median([np.linalg.norm(Cc[i] - Cc[ref]) for i in range(n)]))  # path size, for the report
    # sources: spread over the burst on both sides of the reference
    order = np.argsort([np.linalg.norm(Cc[i] - Cc[ref]) for i in range(n)])[::-1]
    left = [i for i in order if i < ref][:n_sources // 2]
    right = [i for i in order if i > ref][:n_sources // 2]
    srcs = sorted(left + right)
    # Depth range: the working distance -15 %/+15 %, wide enough for a scale error of several per cent (recon takes
    # it from the BA points). The labels must be finer than the steps measured: sub-label refinement locks toward
    # labels by a fraction of one, so with 192 labels (0.16 mm at 100 mm) a 0.1 mm step read 0.115 mm with exact
    # poses; with 512 (0.06 mm) it reads 0.094-0.097 mm.
    depth = mv_depth(views, ref, srcs, 0.085, 0.115, num_depths=num_depths)
    P = backproject(views[ref], depth)
    ok = np.isfinite(depth)
    # Locate blocks in the reference image through the true reference pose (truth only selects regions).
    Rt, Ct = true_pose(b.t_sensor_ns[ref] * 1e-9 - 1.0 + b.exposure_s[ref] / 2)
    Pt = backproject(View(b.images[ref], b.K, Rt, Ct), np.where(ok, depth, np.nan))
    Xt, Yt = Pt[..., 0], Pt[..., 1]
    base = ok & (hf.height(Xt, Yt) == 0)
    card_factor = 1.0
    if scale_from == "card":
        # two base pixels whose true positions are about 20 mm apart along the image x axis
        rows = np.nonzero(base.any(1))[0]
        rr = rows[len(rows) * 4 // 5]
        cols = np.nonzero(base[rr])[0]
        ua, ub = cols[0] + 5, cols[-1] - 5
        def on_base(uu: int, vv: int) -> np.ndarray:  # the true ray of pixel (uu, vv) meets the base plane z = 0
            d = Rt @ np.array([(uu - b.K[2]) / b.K[0], (vv - b.K[3]) / b.K[1], 1.0])
            return Ct + (-Ct[2] / d[2]) * d

        true_len = float(np.linalg.norm(on_base(ub, rr) - on_base(ua, rr)))
        est_len = float(np.linalg.norm(P[rr, ub] - P[rr, ua]))
        card_factor = true_len / est_len
        P = P * card_factor + views[ref].C * (1 - card_factor)  # scale about the reference camera centre
        Cc = Cc * card_factor + views[ref].C * (1 - card_factor)
    # Heights along the reference's optical axis toward the camera (frame-independent), after any rescale.
    hgt = P @ -views[ref].R[:, 2]
    margin = 0.0008
    B = float(np.median([np.linalg.norm(Cc[k] - Cc[ref]) for k in srcs]))
    T = 3 * delta_d_px * 0.1 ** 2 / (b.K[0] * B)
    u, v = np.meshgrid(np.arange(depth.shape[1]), np.arange(depth.shape[0]))
    steps = []
    for x0, x1, y0, y1, hb in hf.blocks:
        top = ok & (Xt > x0 + margin) & (Xt < x1 - margin) & (Yt > y0 + margin) & (Yt < y1 - margin)
        ring = base & (Xt > x0 - 0.004) & (Xt < x1 + 0.004) & (Yt > y0 - 0.004) & (Yt < y1 + 0.004)
        ring &= ~((Xt > x0 - margin) & (Xt < x1 + margin) & (Yt > y0 - margin) & (Yt < y1 + margin))
        A = np.stack([np.ones(ring.sum()), u[ring], v[ring]], 1)
        c = np.linalg.lstsq(A, hgt[ring], rcond=None)[0]
        meas = float(np.median(hgt[top] - (c[0] + c[1] * u[top] + c[2] * v[top])))
        steps.append({"truth_mm": hb * 1e3, "measured_mm": meas * 1e3, "tolerance_mm": T * 1e3,
                      "evaluable": bool(T <= hb / 2), "cells": int(top.sum()), "pass": bool(abs(meas - hb) <= T)})
    true_C = np.array([true_pose(t * 1e-9 - 1.0 + b.exposure_s[0] / 2)[1] for t in b.t_sensor_ns])
    scale_true = float(np.median([np.linalg.norm(true_C[i] - true_C[ref]) for i in srcs]) / B)
    out = {"gate": "G-TOPO-TWIN-2", "source": "twin", "sim3d_twin": True, "renderer": "holoscope.topo.mv",
           "mode": "burst: ported pose stage + plane sweep", "seed": seed, "frames": n, "pose": info,
           "scale_from": scale_from, "card_factor": card_factor,
           "baseline_mm": B * 1e3, "path_median_mm": z_est * 1e3, "true_over_estimated_baseline": scale_true,
           "delta_d_px": delta_d_px, "valid_fraction": float(ok.mean()), "steps": steps}
    out["pass"] = bool(all(s["pass"] for s in steps if s["evaluable"]) and any(s["evaluable"] for s in steps))
    return out
