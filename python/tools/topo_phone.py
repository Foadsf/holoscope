"""Evaluate a phone focus stack (pulled by topo_stack.py): depth from focus, height map, all-in-focus image, gates.

    python python/tools/topo_phone.py STACK_DIR --out EVIDENCE_DIR [--second STACK_DIR2] [--ruler x0,y0,x1,y1]

Steps:
1. Focus distances from the capture results; slices with a non-monotonic or repeated distance are dropped and listed.
2. Focus breathing: each slice is registered to its neighbour (OpenCV ECC, similarity, on a 4x reduced image) and the
   chained scale is compared with the thin-lens model. The estimator uses the measured scale and shift.
3. The core's depth from focus (holoscope.topo.dff.run_native), window +-0.8 DOF.
4. Outputs: depth and sigma (float32 .npy, metres and diopters), a colour height map and the all-in-focus image
   (PNG, reduced for the evidence), G-HEIGHT-3 per 4 x 4 tile, and with --second the G-TOPO-DFF-1 repeatability.
5. With --ruler, the card's 0-50 mm ruler: tick centres along the line, the 3D line they fix with the lead's lens fit
   (equal 0.5 mm spacing gives its direction and absolute distance), and the same line from depth from focus; their
   angles to the image plane (G-TOPO-CARD-1, along-ruler component) and absolute depths are compared.

OpenCV is used here (a tool), never in the package.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holoscope.topo import dff as D  # noqa: E402
from holoscope.topo.surface import cell_grid, depth_mm, fit_plane, robust_std, tile_focus_check  # noqa: E402

F_M, F_NUMBER, PIXEL_M = 4.30e-3, 1.70, 1.40e-6  # camera 0 of the test phone, from its reported characteristics
# Lens fit of the lead's G-SCALE-1 run (docs/evidence/G-SCALE-1/2026-12-04-card-x-axis/fit_calA.json), at 8.5 D.
LENS = {"f": 3396.364819463966, "k1": 0.007621107973818468, "k2": -0.017474137849341386, "cx": 2015.5,
        "cy": 1511.5, "norm": 2520.0, "focus_d": 8.5}


def dof_d(focus_d: float, coc_px: float = 2.0) -> float:
    v = 1.0 / (1.0 / F_M - focus_d)
    return 2.0 * coc_px * PIXEL_M / (F_M / F_NUMBER * v)


def load_stack(d: Path) -> tuple[list[Path], np.ndarray, dict]:
    meta = json.loads((d / "stack.json").read_text())
    paths, fd, dropped = [], [], []
    for e in meta["slices"]:
        f = e["focus_d_result"]
        if f is None or e.get("status") != "ok":
            dropped.append({"run_id": e["run_id"], "why": "no result"})
            continue
        if len(fd) >= 1 and (f - fd[-1]) * (meta["step"]) <= 0:
            dropped.append({"run_id": e["run_id"], "why": f"focus {f} not beyond {fd[-1]}"})
            continue
        paths.append(d / f"photo_{e['run_id']}.png")
        fd.append(float(f))
    meta["dropped"] = dropped
    return paths, np.array(fd), meta


def kept_slices(paths: list[Path], meta: dict) -> list[dict]:
    """The stack.json entries of the slices load_stack kept, in the order of its paths (it drops slices, so index i of
    its paths is not index i of meta["slices"])."""
    by_run = {e["run_id"]: e for e in meta["slices"]}
    return [by_run[p.stem[len("photo_"):]] for p in paths]


def luma(path: Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise OSError(f"cannot read {path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def register_chain(paths: list[Path], ref: int) -> tuple[np.ndarray, np.ndarray, list[float]]:
    """Similarity of every slice relative to slice `ref` (reference -> slice), from neighbour-to-neighbour ECC."""
    red = max(1, cv2.imread(str(paths[0]), cv2.IMREAD_GRAYSCALE).shape[1] // 1000)
    small = [cv2.resize(luma(p), None, fx=1 / red, fy=1 / red, interpolation=cv2.INTER_AREA).astype(np.float32)
             for p in paths]
    h, w = small[0].shape
    c = np.array([(w - 1) / 2, (h - 1) / 2])
    pair = [np.eye(3)]  # pair[i]: maps slice i-1 coords -> slice i coords (in reduced px)
    ccs = [1.0]
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-7)
    for i in range(1, len(small)):
        warp = np.eye(2, 3, dtype=np.float32)
        try:
            cc, warp = cv2.findTransformECC(small[i - 1], small[i], warp, cv2.MOTION_AFFINE, crit, None, 5)
        except cv2.error:
            cc = float("nan")
        # ECC returns W with small[i](W x) ~ small[i-1](x): W maps slice i-1 coords to slice i coords.
        M = np.vstack([warp, [0, 0, 1]]).astype(np.float64)
        pair.append(M)
        ccs.append(float(cc))
    cum = [np.eye(3)]
    for i in range(1, len(pair)):
        cum.append(pair[i] @ cum[-1])  # slice 0 -> slice i
    to_ref = [M @ np.linalg.inv(cum[ref]) for M in cum]  # ref -> slice i
    scale = np.array([math.sqrt(abs(np.linalg.det(M[:2, :2]))) for M in to_ref])
    # Express as xs = c + s (x - c) + t, in full-resolution pixels.
    shift = []
    for M, s in zip(to_ref, scale):
        t = M[:2, :2] @ c + M[:2, 2] - c
        shift.append((float(t[0] * red), float(t[1] * red)))
    return scale, np.array(shift), ccs


def undistort(pts: np.ndarray, lens: dict) -> np.ndarray:
    """The lead's radial model (holoscope.measure.PlaneModel.undistort, inverse form)."""
    d = pts - (lens["cx"], lens["cy"])
    r2 = (d ** 2).sum(1, keepdims=True) / (lens["norm"] ** 2)
    return np.array((lens["cx"], lens["cy"])) + d * (1.0 + lens["k1"] * r2 + lens["k2"] * r2 * r2)


def rays(pts: np.ndarray, lens: dict, f: float) -> np.ndarray:
    u = undistort(pts, lens)
    return np.stack([(u[:, 0] - lens["cx"]) / f, (u[:, 1] - lens["cy"]) / f, np.ones(len(u))], 1)


def ruler_ticks(gray: np.ndarray, p0, p1, pitch_px: float = 13.0, half_width: float = 2.0) -> np.ndarray:
    """Sub-pixel centres of dark ticks along p0 -> p1 (profile averaged over +-half_width across the line)."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    L = float(np.linalg.norm(p1 - p0))
    u = (p1 - p0) / L
    n = np.array([-u[1], u[0]])
    step = 0.25
    t = np.arange(0.0, L, step)
    o = np.arange(-half_width, half_width + 1e-9, 1.0)
    X = (p0[0] + t[:, None] * u[0] + o[None, :] * n[0]).astype(np.float32)
    Y = (p0[1] + t[:, None] * u[1] + o[None, :] * n[1]).astype(np.float32)
    prof = cv2.remap(gray.astype(np.float32), X, Y, cv2.INTER_LINEAR).mean(1)
    win = int(round(pitch_px / step))
    k = np.ones(2 * win + 1)
    pad = np.pad(prof, win, mode="edge")
    lmax = np.array([pad[i:i + 2 * win + 1].max() for i in range(len(prof))])
    lmin = np.array([pad[i:i + 2 * win + 1].min() for i in range(len(prof))])
    del k
    dark = (lmax - prof) / np.maximum(lmax - lmin, 1e-9)
    half = max(1, int(round(pitch_px / 4 / step)))
    out = []
    i = half
    while i < len(prof) - half:
        seg = prof[i - half:i + half + 1]
        if prof[i] == seg.min() and dark[i] > 0.35 and lmax[i] - lmin[i] > 6:
            wgt = np.clip(dark[i - half:i + half + 1] - 0.5 * dark[i], 0, None)
            out.append(float((t[i - half:i + half + 1] * wgt).sum() / wgt.sum()))
            i += 2 * half
        else:
            i += 1
    ts = np.array(out)
    return np.stack([p0[0] + ts * u[0], p0[1] + ts * u[1]], 1), ts


def line_from_ticks(pts: np.ndarray, ts: np.ndarray, lens: dict, f: float, pitch_mm: float = 0.5) -> dict:
    """3D line from equally spaced ticks: lambda_k m_k = P0 + s_k u, |u| = 1 (homogeneous least squares)."""
    gaps = np.diff(ts)
    loc = np.median(gaps)
    # Index ticks by accumulated gaps (a missed tick shows as a gap near 2 pitches; perspective changes the pitch
    # slowly, so the local pitch is the median of the neighbouring gaps).
    idx = [0]
    for i, g in enumerate(gaps):
        lo, hi = max(0, i - 3), min(len(gaps), i + 4)
        loc = np.median(gaps[lo:hi])
        idx.append(idx[-1] + max(1, int(round(g / loc))))
    s = np.array(idx, float) * pitch_mm
    m = rays(pts, lens, f)
    n = len(m)
    A = np.zeros((3 * n, n + 6))
    for k in range(n):
        A[3 * k:3 * k + 3, k] = m[k]
        A[3 * k:3 * k + 3, n:n + 3] = -np.eye(3)
        A[3 * k:3 * k + 3, n + 3:] = -s[k] * np.eye(3)
    _, _, vt = np.linalg.svd(A)
    x = vt[-1]
    u = x[n + 3:]
    x = x / np.linalg.norm(u)
    if np.median(x[:n]) < 0:  # the null vector's sign is arbitrary: depths are positive
        x = -x
    lam, P0, u = x[:n], x[n:n + 3], x[n + 3:]
    pts3 = lam[:, None] * m
    resid = np.linalg.norm(pts3 - (P0 + s[:, None] * u), axis=1)
    return {"n": int(n), "span_mm": float(s[-1] - s[0]), "u": u.tolist(), "P0_mm": P0.tolist(),
            "depth_mm": lam.tolist(), "s_mm": s.tolist(), "angle_to_image_plane_deg": float(math.degrees(
                math.asin(abs(u[2])))), "rms_residual_mm": float(np.sqrt(np.mean(resid ** 2)))}


def line_from_depth(pts: np.ndarray, z_mm: np.ndarray, lens: dict, f: float) -> dict:
    """3D points at the depth-from-focus distance along the same pixels; line fit by PCA."""
    ok = np.isfinite(z_mm)
    P = rays(pts[ok], lens, f) * z_mm[ok, None]
    c = P.mean(0)
    _, _, vt = np.linalg.svd(P - c)
    u = vt[0] if vt[0][0] > 0 else -vt[0]
    return {"n": int(ok.sum()), "u": u.tolist(), "angle_to_image_plane_deg": float(math.degrees(math.asin(abs(u[2]))))}


def line_from_card_plane(pts: np.ndarray, r: dict, lens: dict, f: float, poly: str, shape: tuple) -> dict:
    """The card as depth from focus sees it: a 3D plane fitted (PCA, clipped at 3 robust SD) to the valid cells
    inside the card outline, then the ruler's pixels intersected with it; the line through those points."""
    res, z, X, Y = r["_res"], r["_z"], r["_X"], r["_Y"]
    m = np.zeros(shape, np.uint8)
    cv2.fillPoly(m, [np.array([float(v) for v in poly.split(",")]).reshape(-1, 2).round().astype(np.int32)], 1)
    xi = np.clip(np.round(X).astype(int), 0, shape[1] - 1)
    yi = np.clip(np.round(Y).astype(int), 0, shape[0] - 1)
    sel = res.valid & np.isfinite(z) & (m[yi, xi] > 0)
    P = rays(np.column_stack([X[sel], Y[sel]]).astype(float), lens, f) * z[sel, None]
    keep = np.ones(len(P), bool)
    for _ in range(5):
        c = P[keep].mean(0)
        nrm = np.linalg.svd(P[keep] - c)[2][2]
        d = (P - c) @ nrm
        s = robust_std(d[keep])
        keep = np.abs(d) <= 3 * s
    rm = rays(pts, lens, f)
    lam = (c @ nrm) / (rm @ nrm)
    Q = rm * lam[:, None]
    q0 = Q.mean(0)
    u = np.linalg.svd(Q - q0)[2][0]
    u = u if u[1] > 0 else -u
    return {"n": int(len(pts)), "cells": int(sel.sum()), "cells_kept": int(keep.sum()), "plane_normal": nrm.tolist(),
            "plane_rms_mm": float(np.sqrt(np.mean(d[keep] ** 2))), "u": u.tolist(),
            "angle_to_image_plane_deg": float(math.degrees(math.asin(abs(u[2])))), "depth_mm": lam.tolist()}


def colour_height(h_mm: np.ndarray, lim: float) -> np.ndarray:
    a = np.nan_to_num(np.clip((h_mm + lim) / (2 * lim), 0, 1), nan=0.0)
    img = cv2.applyColorMap((a * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
    img[~np.isfinite(h_mm)] = 0
    return img


def analyse(stack: Path, out: Path, tag: str) -> dict:
    paths, fd, meta = load_stack(stack)
    ref = len(fd) // 2
    scale_m, shift_m, ccs = register_chain(paths, ref)
    scale_t = D.breathing_scale(fd, F_M, ref)
    dof = dof_d(float(np.median(fd)))
    p = D.DffParams(fit_half=D.window_half(fd, dof))
    res = D.run_native((luma(q) for q in paths), fd, scale=scale_m, shift=[tuple(s) for s in shift_m], params=p)
    h, w = res.aif.shape
    z, sz = depth_mm(res)
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / f"depth_d_{tag}.npy", res.depth_d)
    np.save(out / f"sigma_d_{tag}.npy", res.sigma_d)
    np.save(out / f"flags_{tag}.npy", res.flags)
    cv2.imwrite(str(out / f"aif_{tag}.png"), res.aif)  # full resolution, lossless
    X, Y = cell_grid(res, w, h)
    pl = fit_plane(X.astype(float), Y.astype(float), z, res.valid)
    hmap = pl(X, Y) - z  # height toward the camera above the best plane, mm
    cv2.imwrite(str(out / f"height_{tag}.png"), colour_height(hmap, 3.0))
    cv2.imwrite(str(out / f"depth_{tag}.png"), colour_height(z - np.nanmedian(z), 15.0))
    tiles = tile_focus_check(res.aif, [luma(q) for q in paths], tiles=4)
    return {"tag": tag, "stack": meta, "slices_used": len(fd), "focus_d": fd.tolist(), "ref_slice": ref,
            "dof_d": dof, "params": p.__dict__, "scale_measured": scale_m.tolist(), "scale_thin_lens": scale_t.tolist(),
            "shift_px": shift_m.tolist(), "ecc": ccs, "grid": [res.depth_d.shape[1], res.depth_d.shape[0]],
            "reported_fraction": float(res.valid.mean()), "noise_floor": res.noise_floor,
            "flags_count": {str(k): int((res.flags == k).sum()) for k in np.unique(res.flags)},
            "depth_mm_median": float(np.nanmedian(z)), "sigma_mm_median": float(np.nanmedian(sz)),
            "plane": {"coef": pl.coef.tolist(), "rms_mm": pl.rms, "n": pl.n},
            "g_height_3": tiles, "_z": z, "_sz": sz, "_res": res, "_X": X, "_Y": Y}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("stack", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--second", type=Path)
    ap.add_argument("--ruler", type=str, help="x0,y0,x1,y1 of the card's 0-50 mm ruler ticks in the image")
    ap.add_argument("--ruler-pitch-mm", type=float, default=0.5, help="tick spacing of that ruler, mm")
    ap.add_argument("--ruler-pitch-px", type=float, default=13.0, help="approximate tick spacing in the image")
    ap.add_argument("--card-poly", type=str, help="x0,y0,x1,y1,... outline of the card (inside its edges); with "
                    "--ruler, depth from focus enters CARD-1 as a 3D plane fitted to the valid cells inside it")
    ap.add_argument("--twin", action="store_true", help="the stack is rendered: label every result as twin")
    a = ap.parse_args()
    repo = Path(__file__).resolve().parents[2]
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True).stdout.strip()
    r1 = analyse(a.stack, a.out, "s1")
    results = {"source": "twin" if a.twin else "phone", "commit": commit,
               "device": "holoscope.topo.synth" if a.twin else "SM-N950F camera 0", "s1": r1}
    if a.twin:
        results["sim3d_twin"] = True
    if a.second:
        r2 = analyse(a.second, a.out, "s2")
        results["s2"] = r2
        both = r1["_res"].valid & r2["_res"].valid
        dz = r2["_z"] - r1["_z"]
        dz_c = dz - np.nanmedian(dz[both])  # a common offset is a focus-distance repeatability, reported apart
        norm = dz / np.sqrt(r1["_sz"] ** 2 + r2["_sz"] ** 2)
        results["G-TOPO-DFF-1"] = {
            "cells_both": int(both.sum()), "median_offset_mm": float(np.nanmedian(dz[both])),
            "rms_diff_mm": float(np.sqrt(np.nanmean(dz[both] ** 2))),
            "rms_diff_after_offset_mm": float(np.sqrt(np.nanmean(dz_c[both] ** 2))),
            "normalised_robust_std": robust_std(norm[both]), "threshold_rms_mm": 0.1 * r1["dof_d"] * (
                r1["depth_mm_median"] ** 2) / 1000.0}
    if a.ruler:
        x0, y0, x1, y1 = (float(v) for v in a.ruler.split(","))
        gray = cv2.imread(str(a.out / "aif_s1.png"), cv2.IMREAD_GRAYSCALE)
        pts, ts = ruler_ticks(gray, (x0, y0), (x1, y1), pitch_px=a.ruler_pitch_px)
        fd = np.array(r1["focus_d"])
        dref = fd[r1["ref_slice"]]
        v = lambda d: 1.0 / (1.0 / F_M - d)  # noqa: E731
        f_ref = LENS["f"] * v(dref) / v(LENS["focus_d"])  # the lens fit's f carried to the reference slice's focus
        geo = line_from_ticks(pts, ts, LENS, f_ref, pitch_mm=a.ruler_pitch_mm)
        res, z = r1["_res"], r1["_z"]
        gx = np.clip(np.round((pts[:, 0] - res.stride // 2) / res.stride).astype(int), 0, z.shape[1] - 1)
        gy = np.clip(np.round((pts[:, 1] - res.stride // 2) / res.stride).astype(int), 0, z.shape[0] - 1)
        zt = z[gy, gx]
        if a.card_poly:
            dff_line = line_from_card_plane(pts, r1, LENS, f_ref, a.card_poly, gray.shape)
            zt = np.array(dff_line.pop("depth_mm"))
        else:
            dff_line = line_from_depth(pts, zt, LENS, f_ref)
        ang = math.degrees(math.acos(min(1.0, abs(float(np.dot(geo["u"], dff_line["u"]))))))
        dz = zt - np.array(geo["depth_mm"])
        results["G-TOPO-CARD-1"] = {
            "component": "along the card's 0-50 mm ruler only (the perpendicular component has no printed truth "
                         "spanning 40 mm on this card)",
            "f_px_used": f_ref, "ticks": int(len(pts)), "geometry": {k: v for k, v in geo.items()
                                                                       if k not in ("depth_mm", "s_mm")},
            "depth_from_focus": dff_line, "angle_between_lines_deg": ang,
            "angle_to_image_plane_diff_deg": dff_line["angle_to_image_plane_deg"] - geo["angle_to_image_plane_deg"],
            "threshold_deg": 1.5, "pass_component": bool(ang <= 1.5),
            "absolute_depth_offset_mm_median": float(np.nanmedian(dz)),
            "absolute_depth_ratio_median": float(np.nanmedian(zt / np.array(geo["depth_mm"])))}
        np.savetxt(a.out / "ruler_ticks_s1.csv", np.column_stack([pts, geo["s_mm"], geo["depth_mm"], zt]),
                   delimiter=",", header="x_px,y_px,s_mm,depth_geometry_mm,depth_dff_mm", comments="", fmt="%.4f")
    for k in ("s1", "s2"):
        if k in results:
            for key in [q for q in results[k] if q.startswith("_")]:
                del results[k][key]
    (a.out / "results.json").write_text(json.dumps(results, indent=1, default=float))
    print(json.dumps({k: v for k, v in results.items() if k not in ("s1", "s2")}, indent=1, default=float))
    for k in ("s1", "s2"):
        if k in results:
            r = results[k]
            print(k, "slices", r["slices_used"], "reported", round(r["reported_fraction"], 3), "plane rms",
                  round(r["plane"]["rms_mm"], 3), "G-HEIGHT-3", r["g_height_3"]["pass"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
