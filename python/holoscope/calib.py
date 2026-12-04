"""Ruler-based calibration of the plane model (holoscope.measure), the reference the app's calibration follows.

``ruler_ticks`` finds the tick centres of a ruler with sub-pixel precision: it samples a band along the ruler,
averages it across the ticks' length and locates each dark tick. ``fit_camera`` then fits the focal length and the
radial distortion, with gravity fixed from the accelerometer, so that on the gravity-normal plane every ruler is
straight with evenly spaced ticks. Each ruler may lie at its own height, because only shape is used. A truth length
on the plane then fixes the plane distance (``calibrate_height``), and every other length follows.

``fit_pose`` takes the plane from the image instead (docs/GATES.md: gravity is a prior and a cross-check): rulers on
one card at their true pitches fix the plane's tilt from gravity, its distance and the distortion; the focal length
stays at its prior. Its angle to gravity is reported.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .measure import PlaneModel


def bilinear(img: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = img.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0
    a = img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx
    b = img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx
    return a * (1 - fy) + b * fy


def luma(img: np.ndarray) -> np.ndarray:
    a = np.asarray(img, dtype=np.float64)
    return a if a.ndim == 2 else a[..., :3] @ np.array([0.299, 0.587, 0.114])


def sample_band(gray: np.ndarray, p0, p1, half_width: float, step: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Profile along p0 -> p1 averaged over +-half_width across it; returns (t in px from p0, profile)."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    L = float(np.linalg.norm(p1 - p0))
    u = (p1 - p0) / L
    n = np.array([-u[1], u[0]])
    t = np.arange(0.0, L, step)
    o = np.arange(-half_width, half_width + 1e-9, 1.0)
    X = p0[0] + t[:, None] * u[0] + o[None, :] * n[0]
    Y = p0[1] + t[:, None] * u[1] + o[None, :] * n[1]
    return t, bilinear(gray, X, Y).mean(1)


def find_minima(t: np.ndarray, prof: np.ndarray, pitch_px: float, min_depth: float = 0.25) -> np.ndarray:
    """Sub-pixel centres of dark ticks: local minima at least ``min_depth`` of the local contrast deep, refined by
    the darkness centroid over +-pitch/4. ``pitch_px`` is the approximate tick spacing."""
    step = t[1] - t[0]
    win = max(int(round(pitch_px / step)), 3)
    k = np.ones(win) / win
    pad = np.pad(prof, win, mode="edge")
    local_max = np.array([pad[i:i + 2 * win + 1].max() for i in range(len(prof))])
    local_min = np.array([pad[i:i + 2 * win + 1].min() for i in range(len(prof))])
    contrast = np.maximum(local_max - local_min, 1e-9)
    dark = (local_max - prof) / contrast
    del k
    half = max(int(round(pitch_px / 4 / step)), 1)
    out = []
    i = half
    while i < len(prof) - half:
        seg = prof[i - half:i + half + 1]
        if prof[i] == seg.min() and dark[i] >= min_depth and (local_max[i] - local_min[i]) > 4.0:
            w = dark[i - half:i + half + 1]
            w = np.clip(w - 0.5 * dark[i], 0, None)
            if w.sum() > 0:
                out.append(float((t[i - half:i + half + 1] * w).sum() / w.sum()))
            i += half
        i += 1
    return np.array(out)


@dataclass
class Ruler:
    """Tick centres of one ruler: image points (N x 2) and their ruler positions (N) in ruler units."""
    points: np.ndarray
    index: np.ndarray
    pitch_mm: float
    name: str = ""
    meta: dict = field(default_factory=dict)


def ruler_ticks(gray: np.ndarray, p0, p1, half_width: float, pitch_px: float, pitch_mm: float,
                name: str = "", min_depth: float = 0.25, max_gap: float = 0.35) -> Ruler:
    """Ticks along p0 -> p1 numbered by their spacing: a gap of k pitches advances the index by k. Ticks whose spacing
    is not within ``max_gap`` of a whole number of pitches are dropped as clutter (numbers, smudges)."""
    p0 = np.asarray(p0, float)
    u = (np.asarray(p1, float) - p0) / np.linalg.norm(np.asarray(p1, float) - p0)
    t, prof = sample_band(gray, p0, p1, half_width)
    c = find_minima(t, prof, pitch_px, min_depth)
    if len(c) < 3:
        raise ValueError(f"{name}: fewer than 3 ticks")
    # number the ticks with a running pitch (perspective makes the spacing drift along the ruler)
    d = np.diff(c)
    ok = (d > 0.6 * pitch_px) & (d < 1.4 * pitch_px)
    pitch = float(np.median(d[ok][:5])) if ok.any() else pitch_px
    idx = [0]
    keep = [0]
    for j in range(1, len(c)):
        q = (c[j] - c[keep[-1]]) / pitch
        n = round(q)
        if n >= 1 and abs(q - n) <= max_gap:
            idx.append(idx[-1] + n)
            keep.append(j)
            pitch = 0.8 * pitch + 0.2 * (c[j] - c[keep[-2]]) / n
    c = c[keep]
    s = np.array(idx, dtype=float)
    # Re-number against a 1-D projective model x = (a s + b) / (q s + 1), what a pinhole makes of evenly spaced ticks,
    # so one doubtful gap cannot shift every later index; ticks far from a whole index are dropped.
    for _ in range(4):
        A = np.stack([s, np.ones_like(s), -s * c], 1)
        (ka, kb, kq), *_ = np.linalg.lstsq(A, c, rcond=None)
        s_hat = (c - kb) / (ka - kq * c)
        s_new = np.round(s_hat)
        ok = np.abs(s_hat - s_new) <= max_gap
        if len(np.unique(s_new[ok])) != ok.sum():  # two ticks on one index: keep the closer
            order = np.argsort(np.abs(s_hat - s_new))
            seen = set()
            ok = np.zeros(len(c), bool)
            for k in order:
                if abs(s_hat[k] - s_new[k]) <= max_gap and s_new[k] not in seen:
                    seen.add(s_new[k])
                    ok[k] = True
        c, s = c[ok], s_new[ok] - s_new[ok].min()
    pts = p0 + c[:, None] * u
    return Ruler(pts, s, pitch_mm, name, {"pitch_px": pitch, "n": len(c)})


def ruler_residuals(model: PlaneModel, ruler: Ruler) -> np.ndarray:
    """Plane residuals (mm at the model's height) of a ruler's ticks from a straight, evenly spaced line."""
    q = model.to_plane(ruler.points)
    A = np.stack([np.ones_like(ruler.index), ruler.index], 1)
    coef, *_ = np.linalg.lstsq(A, q, rcond=None)
    return q - A @ coef


def ruler_pitch(model: PlaneModel, ruler: Ruler) -> float:
    """Fitted tick spacing on the plane, mm at the model's height."""
    q = model.to_plane(ruler.points)
    A = np.stack([np.ones_like(ruler.index), ruler.index], 1)
    coef, *_ = np.linalg.lstsq(A, q, rcond=None)
    return float(np.hypot(*coef[1]))


def levmar(resid, x0: np.ndarray, iters: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """Levenberg-Marquardt on ``resid(x)`` with a numeric Jacobian; returns (x, Jacobian at x)."""
    x = np.asarray(x0, dtype=np.float64).copy()
    lam = 1e-3
    r0 = resid(x)

    def jac(x: np.ndarray, r0: np.ndarray) -> np.ndarray:
        J = np.empty((len(r0), len(x)))
        for j in range(len(x)):
            h = 1e-6 * max(1.0, abs(x[j]))
            xe = x.copy()
            xe[j] += h
            J[:, j] = (resid(xe) - r0) / h
        return J

    for _ in range(iters):
        J = jac(x, r0)
        A = J.T @ J
        g = J.T @ r0
        dx = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g)
        r1 = resid(x + dx)
        if r1 @ r1 < r0 @ r0:
            x, r0, lam = x + dx, r1, lam * 0.3
            if np.abs(dx).max() < 1e-10 * max(1.0, np.abs(x).max()):
                break
        else:
            lam *= 10.0
            if lam > 1e12:
                break
    return x, jac(x, r0)


def fit_camera(rulers: list[Ruler], model: PlaneModel, free: tuple[str, ...] = ("f", "k1", "k2"),
               reject_sigma: float = 4.0) -> tuple[PlaneModel, dict]:
    """Fit the named parameters (f, k1, k2) so every ruler is straight and evenly spaced on the plane, gravity fixed.
    Residuals are scaled to pixels at the principal distance. Ticks off by more than ``reject_sigma`` RMS are dropped
    once (clutter the detector accepted). Levenberg-Marquardt with a numeric Jacobian."""
    def resid(m: PlaneModel, rs: list[Ruler]) -> np.ndarray:
        # each ruler at its own height: normalise residuals by its own pitch, in px of the principal distance
        out = []
        for r in rs:
            mm = replace(m, height_mm=1.0)
            out.append((ruler_residuals(mm, r) * m.f).ravel())
        return np.concatenate(out)

    def with_x(x: np.ndarray) -> PlaneModel:
        return replace(model, **{k: float(v) for k, v in zip(free, x)})

    def solve(rs: list[Ruler]) -> np.ndarray:
        x0 = np.array([getattr(model, k) for k in free], dtype=np.float64)
        return levmar(lambda x: resid(with_x(x), rs), x0)[0]

    rs = list(rulers)
    rms_before = float(np.sqrt(np.mean(resid(model, rs) ** 2)))
    x = solve(rs) if free else np.array([])
    dropped = 0
    if reject_sigma and free:
        m = with_x(x)
        rms = float(np.sqrt(np.mean(resid(m, rs) ** 2)))
        kept = []
        for r in rs:
            e = np.hypot(*(ruler_residuals(replace(m, height_mm=1.0), r) * m.f).T)
            ok = e <= reject_sigma * rms
            dropped += int((~ok).sum())
            kept.append(Ruler(r.points[ok], r.index[ok], r.pitch_mm, r.name, r.meta))
        rs = kept
        x = solve(rs)
    m = with_x(x)
    return m, {"rms_before_px": rms_before, "rms_after_px": float(np.sqrt(np.mean(resid(m, rs) ** 2))),
               "n_points": int(sum(len(r.points) for r in rs)), "dropped": dropped, "free": list(free),
               "rulers": {r.name: {"n": len(r.points), "height_mm_if_calibrated": None} for r in rs}}


def rotate_down(down, tx: float, ty: float) -> list[float]:
    """``down`` turned by the rotation vector (tx, ty, 0) rad: tx about the camera x axis, ty about its y axis."""
    d = np.asarray(down, dtype=np.float64)
    d = d / np.sqrt(d @ d)
    th = math.hypot(tx, ty)
    if th == 0.0:
        return [float(v) for v in d]
    k = np.array([tx, ty, 0.0]) / th
    r = d * math.cos(th) + np.cross(k, d) * math.sin(th) + k * (k @ d) * (1.0 - math.cos(th))
    return [float(v) for v in r]


def angle_deg(a, b) -> float:
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    c = (a @ b) / math.sqrt((a @ a) * (b @ b))
    return math.degrees(math.acos(max(-1.0, min(1.0, float(c)))))


def known_pitch_residuals(model: PlaneModel, ruler: Ruler) -> np.ndarray:
    """Plane residuals (mm) of a ruler's ticks from a straight line with the ruler's true pitch: q_k - o - s_k u with
    |u| = 1 and s_k the tick's true position; o and u are the closed-form best fit (u along sum s_c q_c)."""
    q = model.to_plane(ruler.points)
    s = ruler.index * ruler.pitch_mm
    sc, qc = s - s.mean(), q - q.mean(0)
    b = sc @ qc
    return qc - sc[:, None] * (b / math.hypot(*b))


# f is left out: one view of a nearly fronto-parallel card does not determine it (on the test bench its 1-sigma came
# out larger than f itself), so it stays at its prior (fit_camera, or the lens stored on the phone).
POSE_FREE = ("k1", "k2", "tx", "ty", "height_mm")


def fit_pose(rulers: list[Ruler], model: PlaneModel, free: tuple[str, ...] = POSE_FREE,
             reject_sigma: float = 4.0) -> tuple[PlaneModel, dict]:
    """Camera and plane pose from the image: the named parameters (f, k1, k2, height_mm and the tilt tx, ty of the
    plane normal from the model's gravity ``down``) so that every ruler's ticks, on the plane, lie on a straight line
    at their true pitch. All rulers are taken on one plane (one card). Residuals are in px at the principal distance
    (mm x f / height). Ticks off by more than ``reject_sigma`` RMS are dropped once. The info holds each parameter's
    1-sigma from the fit, the RMS per ruler and the angle between the fitted normal and gravity."""
    down0 = list(model.down)

    def with_x(x: np.ndarray) -> PlaneModel:
        p = dict(zip(free, (float(v) for v in x)))
        tx, ty = p.pop("tx", 0.0), p.pop("ty", 0.0)
        return replace(model, down=rotate_down(down0, tx, ty), **p)

    def resid_of(m: PlaneModel, rs: list[Ruler]) -> np.ndarray:
        return np.concatenate([(known_pitch_residuals(m, r) * (m.f / m.height_mm)).ravel() for r in rs])

    x0 = np.array([0.0 if k in ("tx", "ty") else getattr(model, k) for k in free], dtype=np.float64)
    rs = list(rulers)
    rms_before = float(np.sqrt(np.mean(resid_of(model, rs) ** 2)))
    x, J = levmar(lambda x: resid_of(with_x(x), rs), x0)
    dropped = 0
    if reject_sigma:
        m = with_x(x)
        rms = float(np.sqrt(np.mean(resid_of(m, rs) ** 2)))
        kept = []
        for r in rs:
            e = np.hypot(*(known_pitch_residuals(m, r) * (m.f / m.height_mm)).T)
            ok = e <= reject_sigma * rms
            dropped += int((~ok).sum())
            kept.append(Ruler(r.points[ok], r.index[ok], r.pitch_mm, r.name, r.meta))
        rs = kept
        x, J = levmar(lambda x: resid_of(with_x(x), rs), x)
    m = with_x(x)
    r = resid_of(m, rs)
    dof = max(len(r) - len(x), 1)
    s2 = float(r @ r) / dof
    try:
        sd = np.sqrt(np.diag(np.linalg.inv(J.T @ J)) * s2)
    except np.linalg.LinAlgError:
        sd = np.full(len(x), math.nan)
    per = {q.name: {"n": len(q.points), "rms_px": float(np.sqrt(np.mean(
        (known_pitch_residuals(m, q) * (m.f / m.height_mm)) ** 2)))} for q in rs}
    info = {"free": list(free), "rms_before_px": rms_before, "rms_after_px": float(np.sqrt(np.mean(r ** 2))),
            "n_points": int(sum(len(q.points) for q in rs)), "dropped": dropped, "rulers": per,
            "params": {k: float(v) for k, v in zip(free, x)}, "sigma": {k: float(v) for k, v in zip(free, sd)},
            "gravity_down": [float(v) for v in down0], "image_down": list(m.down),
            "normal_vs_gravity_deg": angle_deg(m.down, down0)}
    return m, info


def calibrate_height(model: PlaneModel, p0, p1, length_mm: float) -> PlaneModel:
    """The plane distance that makes the image segment p0-p1 measure ``length_mm``."""
    unit = replace(model, height_mm=1.0).distance(p0, p1)
    return replace(model, height_mm=length_mm / unit)


def main(argv: list[str] | None = None) -> int:
    """Fit f, k1, k2 from the rulers in a photo (gravity from its metadata), or with --pose the plane pose, height and
    distortion from the image, and print the calibrate intent extras."""
    import argparse
    import json
    from pathlib import Path

    from .pngio import read_png

    ap = argparse.ArgumentParser(description="fit the camera's focal length and distortion from rulers in a photo")
    ap.add_argument("photo", type=Path)
    ap.add_argument("truth", type=Path, help="rulers, as for holoscope.gates.scale")
    ap.add_argument("--free", help="parameters to fit (default f,k1,k2; with --pose k1,k2,tx,ty,height_mm)")
    ap.add_argument("--pose", action="store_true",
                    help="fit the plane pose from the image (fit_pose) on the rulers whose role is 'fit' (all if none)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    img, _, text = read_png(a.photo)
    meta = json.loads(text["holoscope"])
    pm = meta["plane_model"]
    model = PlaneModel.from_dict(pm)
    if "gravity_down" in meta and meta["gravity_down"]:
        model = replace(model, down=list(meta["gravity_down"]))  # start from gravity, not a stored image normal
    gray = luma(img)
    truth = json.loads(a.truth.read_text(encoding="utf-8"))
    specs = truth["rulers"]
    if a.pose and any(s.get("role") == "fit" for s in specs):
        specs = [s for s in specs if s.get("role") == "fit"]
    rulers = [ruler_ticks(gray, s["p0"], s["p1"], s["half_width"], s["pitch_px"], s["pitch_mm"], s.get("name", ""),
                          min_depth=s.get("min_depth", 0.25)) for s in specs]
    lens = (f"--ef f_px {{f:.2f}} --ei width {img.shape[1]} --ef k1 {{k1:.6f}} --ef k2 {{k2:.6f}}")
    if a.pose:
        free = tuple(x for x in a.free.split(",") if x) if a.free else POSE_FREE
        fitted, info = fit_pose(rulers, model, free)
        n, g = fitted.down, model.down
        extras = (lens.format(f=fitted.f, k1=fitted.k1, k2=fitted.k2)
                  + f" --ef nx {n[0]:.8f} --ef ny {n[1]:.8f} --ef nz {n[2]:.8f} --ef gx {g[0]:.8f}"
                  f" --ef gy {g[1]:.8f} --ef gz {g[2]:.8f} --ef height_mm {fitted.height_mm:.4f}"
                  f" --ef focus_d {meta['focus_diopters']}")
    else:
        free = tuple(x for x in (a.free or "f,k1,k2").split(",") if x)
        fitted, info = fit_camera(rulers, model, free)
        extras = lens.format(f=fitted.f, k1=fitted.k1, k2=fitted.k2)
    res = {"photo": a.photo.name, "rulers": [r.name for r in rulers], "start": model.to_dict(),
           "fitted": fitted.to_dict(), "fit": info, "intent_extras": extras}
    out = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(out + "\n", encoding="utf-8", newline="\n")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

