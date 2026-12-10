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


def _axis_diff_deg(a: float, b: float) -> float:
    """Angle between two undirected lines, 0..90 degrees (-89.5 and 89.5 are 1 degree apart)."""
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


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
        if ok.sum() < 3:  # as at the start: a ruler needs 3 ticks (and the model 3 points)
            raise ValueError(f"{name}: fewer than 3 ticks fit the spacing model")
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
    n = math.hypot(*b)
    if n == 0:
        return qc.copy()  # all ticks at one position (or on one point): no direction to project onto
    return qc - sc[:, None] * (b / n)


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
    if not length_mm > 0:
        raise ValueError("length_mm must be positive")
    unit = replace(model, height_mm=1.0).distance(p0, p1)
    if not unit > 0 or not math.isfinite(unit):
        raise ValueError("the segment has zero length on the plane")
    return replace(model, height_mm=length_mm / unit)


# ---------------------------------------------------------------------------------------------------- locating rulers
#
# A ruler's ticks are a 1-D grating: in a small tile its spectrum has one strong peak, at the tick pitch, pointing
# along the ruler. ``locate_rulers`` finds such tiles, groups those that lie on one line with one pitch, refines the
# line's angle and offset to the band where every tick crosses it, keeps the stretch along it where the pattern holds,
# and hands that band to ``ruler_ticks``. Nothing about a particular bench is assumed; the physical pitch (0.5 or 1 mm)
# comes from a prior scale (the focus distance over the focal length), the two being a factor of two apart.

TILE = 128            # half-resolution tile, px
PERIOD_SPAN = (0.6, 1.5)  # tick pitch searched, as a share of each of PITCHES_MM at the prior scale
PITCHES_MM = (0.5, 1.0)
MAX_GROUPS = 8       # strongest tile groups refined
PRIOR_RATIO = (0.8, 1.25)  # a pitch taken as one of PITCHES_MM: its size at the prior scale over that (an inch
#                            ruler's 1/20 in, 1.27 mm, falls outside)
PROMINENCE = 4.0     # a grating peak over the spectrum at 0.7 and 1.35 times its frequency


def _downsample2(g: np.ndarray) -> np.ndarray:
    h, w = (g.shape[0] // 2) * 2, (g.shape[1] // 2) * 2
    return g[:h, :w].reshape(h // 2, 2, w // 2, 2).mean((1, 3))


def periodic_tiles(gray: np.ndarray, mm_per_px: float, min_score: float = 25.0) -> list[dict]:
    """Tiles (half resolution, stride TILE/2) whose spectrum has a single strong grating peak at a pitch near one of
    PITCHES_MM at the prior scale (PERIOD_SPAN). Each has its centre and grating vector in full-resolution px:
    ``axis`` along the ruler, ``period`` the tick pitch."""
    g = _downsample2(gray)
    n = TILE
    win = np.outer(np.hanning(n), np.hanning(n))
    f = np.fft.fftfreq(n)
    fx, fy = np.meshgrid(f, f)
    fr = np.hypot(fx, fy)
    band = np.zeros_like(fr, bool)
    for p in PITCHES_MM:
        per = p / mm_per_px / 2  # half-resolution px
        band |= (fr >= 1 / (PERIOD_SPAN[1] * per)) & (fr <= 1 / max(PERIOD_SPAN[0] * per, 2.5))
    band &= fy >= 0  # half plane: the spectrum is even
    ring = np.minimum(np.round(fr * n).astype(int), n // 2)  # radius bin of every frequency
    bx, by = fx[band], fy[band]
    out = []
    for y in range(0, g.shape[0] - n + 1, n // 2):
        for x in range(0, g.shape[1] - n + 1, n // 2):
            t = g[y:y + n, x:x + n]
            p = np.abs(np.fft.fft2((t - t.mean()) * win)) ** 2
            # whitened by the median power at the same radius, so the 1/f slope of edges and shading does not win
            med = np.array([np.median(p[ring == r]) for r in range(n // 2 + 1)])
            pw = p / np.maximum(med[ring], 1e-12)
            pb = pw[band]
            k = int(np.argmax(pb))
            score = float(pb[k])
            if score < min_score:
                continue
            kx, ky = bx[k], by[k]
            # a grating's peak stands out along its own direction; an edge's streak falls off smoothly
            on, below, above = (float(p[int(round(ky * s * n)) % n, int(round(kx * s * n)) % n])
                                for s in (1.0, 0.7, 1.35))
            if on < PROMINENCE * max(below, above):
                continue
            kr = math.hypot(kx, ky)
            out.append({"centre": (2 * (x + n / 2), 2 * (y + n / 2)), "axis": (kx / kr, ky / kr),
                        "period": 2 / kr, "score": score})
    return out


def _group(tiles: list[dict], max_angle_deg: float = 12.0, max_period_rel: float = 0.2,
           max_offset: float = TILE * 2.0) -> list[list[dict]]:
    """Tiles on one line with one pitch, strongest first; each tile joins the first group it fits."""
    groups: list[list[dict]] = []
    for t in sorted(tiles, key=lambda d: -d["score"]):
        for gr in groups:
            h = gr[0]
            a = np.array(h["axis"])
            cos = abs(float(a @ np.array(t["axis"])))
            nrm = np.array([-a[1], a[0]])
            off = abs(float((np.array(t["centre"]) - np.array(h["centre"])) @ nrm))
            if (cos >= math.cos(math.radians(max_angle_deg)) and abs(t["period"] / h["period"] - 1) <= max_period_rel
                    and off <= max_offset):
                gr.append(t)
                break
        else:
            groups.append([t])
    return groups


def _periodicity(rows: np.ndarray, period: float) -> tuple[np.ndarray, np.ndarray]:
    """Per row: the power within +-15 % of 1/period, and its share of the row's power between 1/4 and 3 times that.
    The power ranks lines (it grows with the ticks a line crosses; the share does not, since bare ruler adds little
    power); the share says whether the pattern is a ruler's at all."""
    r = rows - rows.mean(1, keepdims=True)
    p = np.abs(np.fft.rfft(r * np.hanning(r.shape[1])[None, :], axis=1)) ** 2
    f = np.fft.rfftfreq(r.shape[1])
    on = p[:, (f >= 0.85 / period) & (f <= 1.15 / period)].sum(1)
    tot = p[:, (f >= 0.25 / period) & (f <= 3.0 / period)].sum(1)
    return on, on / np.maximum(tot, 1e-12)


def _strip(gray: np.ndarray, c0: np.ndarray, a: np.ndarray, t: np.ndarray, d: np.ndarray) -> np.ndarray:
    nrm = np.array([-a[1], a[0]])
    X = c0[0] + t[None, :] * a[0] + d[:, None] * nrm[0]
    Y = c0[1] + t[None, :] * a[1] + d[:, None] * nrm[1]
    return bilinear(gray, X, Y)


def _best_line(img: np.ndarray, c0: np.ndarray, base: float, span: float, step: float, t: np.ndarray, d: np.ndarray,
               period: float) -> tuple[float, float, int, np.ndarray]:
    """The angle (within +-span of base) and row of ``d`` with the most power at the pitch: (that row's share, angle,
    row, the rows' smoothed shares). Shares, not power, are returned, so thresholds do not depend on contrast."""
    best = None
    k5 = np.ones(5) / 5
    for ang in np.arange(base - span, base + span + 1e-12, step):
        a = np.array([math.cos(ang), math.sin(ang)])
        power, share = _periodicity(_strip(img, c0, a, t, d), period)
        pw = np.convolve(power, k5, mode="same")
        k = int(np.argmax(pw))
        if best is None or pw[k] > best[0]:
            best = (float(pw[k]), float(ang), k, np.convolve(share, k5, mode="same"))
    assert best is not None
    _, ang, k, sm = best
    return float(sm[k]), ang, k, sm


def _line_span(c0: np.ndarray, a: np.ndarray, w: int, h: int, margin: float) -> np.ndarray:
    """The values of t for which c0 + t a lies in the frame (less ``margin``), in 1 px steps."""
    lo, hi = -1e9, 1e9
    for k, size in ((0, w), (1, h)):
        if abs(a[k]) < 1e-9:
            continue
        t1, t2 = (margin - c0[k]) / a[k], (size - 1 - margin - c0[k]) / a[k]
        lo, hi = max(lo, min(t1, t2)), min(hi, max(t1, t2))
    return np.arange(math.ceil(lo), math.floor(hi), 1.0)


def _group_line(group: list[dict], mm_per_px: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[float]]:
    """A tile group's line (a point, the direction), the stretch along it the tiles cover, and the pitches to try:
    each of PITCHES_MM at the prior scale, and the tiles' own pitch when it is near one of them."""
    tile_period = float(np.median([t["period"] for t in group]))
    tries = [p / mm_per_px for p in PITCHES_MM]
    if any(PRIOR_RATIO[0] <= tile_period * mm_per_px / p <= PRIOR_RATIO[1] for p in PITCHES_MM):
        tries.append(tile_period)
    a0 = np.array(group[0]["axis"], float)
    cs = np.array([t["centre"] for t in group], float)
    c0 = cs.mean(0)
    if np.ptp((cs - c0) @ a0) >= 2 * TILE:  # tiles spread along the ruler: their centres give its direction
        _, _, vt = np.linalg.svd(cs - c0)
        a0 = vt[0] if abs(float(vt[0] @ a0)) > math.cos(math.radians(12)) else a0
    along = (cs - c0) @ a0
    return c0, a0, np.arange(along.min() - TILE, along.max() + TILE, 2.0), tries


def _refine_line(gray: np.ndarray, half: np.ndarray, c0: np.ndarray, a0: np.ndarray, t_near: np.ndarray,
                 tries: list[float], mm_per_px: float) -> dict | None:
    """The line's angle and offset that maximise the tick pattern, the band across it and its extent along it: a
    coarse search at half resolution near ``c0`` over ``t_near``, then a fine one at full resolution along the whole
    line across the frame. Each pitch in ``tries`` is searched; the prior names the best in mm (the nearest of
    PITCHES_MM), and the band's spectrum then gives it exactly."""
    h, w = gray.shape
    a0 = np.asarray(a0, float) / np.linalg.norm(a0)
    if a0[0] < 0 or (a0[0] == 0 and a0[1] < 0):
        a0, t_near = -a0, -t_near[::-1]
    # coarse, half resolution, near c0: +-3 deg, two tile widths across, for each pitch tried
    best = None
    for per in tries:
        b = _best_line(half, c0 / 2 - 0.25, math.atan2(a0[1], a0[0]), math.radians(3.0), math.radians(0.2),
                       t_near / 2, np.arange(-TILE, TILE + 1, 1.0), per / 2)
        if best is None or b[0] > best[0][0]:
            best = (b, per)
    assert best is not None
    (_, ang, k, _), period = best
    pitch_mm = min(PITCHES_MM, key=lambda p: abs(math.log(period * mm_per_px / p)))
    c0 = c0 + 2.0 * (k - TILE) * np.array([-math.sin(ang), math.cos(ang)])
    # fine, full resolution, along the whole line: +-1.5 deg then +-0.1 deg, +-40 px across
    t = _line_span(c0, np.array([math.cos(ang), math.sin(ang)]), w, h, 50.0)
    if len(t) < 16 * period:
        return None
    d = np.arange(-40.0, 41.0, 1.0)
    passes = ((1.5, 0.1), (0.1, 0.02))  # along the whole line, the ruler's own angle crosses the most ticks
    for n_pass, (span, step) in enumerate(passes):
        score, ang, k, sm = _best_line(gray, c0, ang, math.radians(span), math.radians(step), t, d, period)
        if n_pass < len(passes) - 1:  # recentre on the best row; the last pass's rows stay as they are
            c0 = c0 + d[k] * np.array([-math.sin(ang), math.cos(ang)])
            t = _line_span(c0, np.array([math.cos(ang), math.sin(ang)]), w, h, 50.0)
            if len(t) < 16 * period:  # the line has left the frame
                return None
    if score < 0.15:
        return None
    a = np.array([math.cos(ang), math.sin(ang)])
    lo = k
    while lo > 0 and sm[lo - 1] >= 0.7 * score:
        lo -= 1
    hi = k
    while hi < len(sm) - 1 and sm[hi + 1] >= 0.7 * score:
        hi += 1
    dc = 0.5 * (d[lo] + d[hi])
    half_width = float(min(6.0, max(1.0, 0.5 * (d[hi] - d[lo]) - 1.0)))
    t = _line_span(c0 + dc * np.array([-a[1], a[0]]), a, w, h, half_width + 2)
    prof = _strip(gray, c0, a, t, dc + np.arange(-half_width, half_width + 1e-9, 1.0)).mean(0)
    wlen = int(round(8 * period))
    if len(prof) < wlen + 2:
        return None
    # extent: where the profile keeps the pitch, in windows of 8 pitches; the window's own peak sets the pitch there
    x = prof - np.convolve(prof, np.ones(wlen) / wlen, mode="same")
    den = np.sqrt(np.convolve(x * x, np.ones(wlen), mode="same") * wlen)
    loc = np.zeros(len(prof))
    for per in period * np.arange(0.85, 1.151, 0.025):
        ph = np.exp(-2j * np.pi * np.arange(len(prof)) / per)
        loc = np.maximum(loc, np.abs(np.convolve(x * ph, np.ones(wlen), mode="same")) / np.maximum(den, 1e-12)
                         * math.sqrt(2))
    ok = loc >= 0.5
    runs, i = [], 0
    while i < len(ok):
        if ok[i]:
            j = i
            while j + 1 < len(ok) and ok[j + 1]:
                j += 1
            runs.append((i, j))
            i = j + 1
        else:
            i += 1
    if not runs:
        return None
    i, j = max(runs, key=lambda r: r[1] - r[0])
    seg = x[i:j + 1]
    f = np.fft.rfftfreq(len(seg), 1.0)
    pw = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    band = (f >= 0.85 / period) & (f <= 1.15 / period)
    if band.any():
        period = 1.0 / float(f[band][np.argmax(pw[band])])
    nrm = np.array([-a[1], a[0]])
    return {"p0": c0 + t[i] * a + dc * nrm, "p1": c0 + t[j] * a + dc * nrm, "half_width": half_width,
            "pitch_px": period, "pitch_mm": pitch_mm, "angle_deg": math.degrees(ang), "pattern": score}


def prior_mm_per_px(focus_d: float, f_px: float) -> float:
    """A prior scale for picking the ruler's physical pitch: the focus distance (1/D) over the focal length."""
    return 1000.0 / focus_d / f_px


def locate_rulers(gray: np.ndarray, mm_per_px: float, min_ticks: int = 20,
                  marks: tuple | None = None) -> list[dict]:
    """Every ruler found in a photo, the one with the most ticks first. Each has the band (p0, p1, half_width), the
    pitch in px and in mm (the one of PITCHES_MM nearest the prior, in ratio), the ``Ruler`` and its 1-D projective
    fit (``fit``: a, b, q of x = (a s + b) / (q s + 1) along the band from the first tick, and the rms in px).

    With ``marks`` (two image points along the ruler's ticks, marked by hand where no ruler was found) only that line
    is searched, by the same refinement; the marks say where to look and decide nothing else."""
    found = []
    half = _downsample2(gray)
    if marks is not None:  # where to look, nothing more
        p, q = np.asarray(marks[0], float), np.asarray(marks[1], float)
        L = float(np.linalg.norm(q - p))
        lines = [(0.5 * (p + q), (q - p) / L, np.arange(-0.5 * L, 0.5 * L, 2.0),
                  [pm / mm_per_px for pm in PITCHES_MM])]
    else:
        groups = sorted((g for g in _group(periodic_tiles(gray, mm_per_px)) if len(g) >= 3),
                        key=lambda g: -sum(x["score"] for x in g))
        lines = [_group_line(g, mm_per_px) for g in groups[:MAX_GROUPS]]
    for c0, a0, t_near, tries in lines:
        line = _refine_line(gray, half, c0, a0, t_near, tries, mm_per_px)
        if line is None:
            continue
        pitch_mm = line["pitch_mm"]
        est = line["pitch_px"] * mm_per_px
        try:
            r = ruler_ticks(gray, line["p0"], line["p1"], line["half_width"], line["pitch_px"], pitch_mm)
        except ValueError:
            continue
        if len(r.index) < min_ticks:
            continue
        c = np.linalg.norm(r.points - r.points[0], axis=1)
        s = r.index
        A = np.stack([s, np.ones_like(s), -s * c], 1)
        (ka, kb, kq), *_ = np.linalg.lstsq(A, c, rcond=None)
        rms = float(np.sqrt(((c - (ka * s + kb) / (kq * s + 1)) ** 2).mean()))
        found.append({**line, "pitch_ratio_to_prior": est / pitch_mm, "ruler": r,
                      "ticks": int(len(s)), "span_mm": float((s.max() - s.min()) * pitch_mm),
                      "fit": {"a": float(ka), "b": float(kb), "q": float(kq), "rms_px": rms}})
    # one ruler can show as two groups (two tick rows on a steel rule): keep the better of near-duplicates
    found.sort(key=lambda r: (-r["ticks"], r["fit"]["rms_px"]))
    kept: list[dict] = []
    for r in found:
        mid = 0.5 * (np.asarray(r["p0"]) + np.asarray(r["p1"]))
        if any(_axis_diff_deg(r["angle_deg"], k["angle_deg"]) < 3 and np.linalg.norm(
                mid - 0.5 * (np.asarray(k["p0"]) + np.asarray(k["p1"]))) < 300 for k in kept):
            continue
        kept.append(r)
    return kept


def ruler_point(found: dict, mm_from_first: float) -> np.ndarray:
    """The image point ``mm_from_first`` mm along a located ruler from its first tick, from its projective fit."""
    r, f = found["ruler"], found["fit"]
    u = (r.points[-1] - r.points[0]) / np.linalg.norm(r.points[-1] - r.points[0])
    s = mm_from_first / found["pitch_mm"]
    return r.points[0] + (f["a"] * s + f["b"]) / (f["q"] * s + 1) * u


def plan_drags(found: dict, width: int, height: int, preview_width: int, margin: float = 0.05) -> dict:
    """Three drags along a located ruler, by fixed rules (G-UX-18 on a moved bench):

    - Only the ruler's ticks at least ``margin`` of the frame from its edges are used (``usable_span_mm``).
    - All start on the tick 1 mm from the first of them; S is the span left, less 1 mm at the far end.
    - Lengths L3 = floor(0.9 S) mm, L2 = round(8/9 L3), L1 = round(7/9 L3): every end is on a tick.
    - The wrong length for a refused check is L2 + max(2, ceil(0.05 L2)) mm.
    - The short drag for the size hint ends at min(0.5, 200 px / L1's preview px) of the way along L1.

    Ends are normalised over the frame as Measure gives them, u = (x + 0.5) / width, v = (y + 0.5) / height, and each
    drag's length in preview px is at the preview's scale (``preview_width`` px across)."""
    def norm(p: np.ndarray) -> tuple[float, float]:
        return (float((p[0] + 0.5) / width), float((p[1] + 0.5) / height))

    # only the ticks at least ``margin`` of the frame from its edges, so the handles stay clear of the screen's edge
    r = found["ruler"]
    m = margin * np.array([width, height])
    inside = np.all((r.points >= m) & (r.points <= np.array([width, height]) - m), axis=1)
    if not inside.any():
        return {"lengths_mm": [], "usable_span_mm": 0.0}
    s_lo, s_hi = float(r.index[inside].min()), float(r.index[inside].max())
    first_mm = s_lo * found["pitch_mm"]
    s_mm = (s_hi - s_lo) * found["pitch_mm"] - 2.0
    if s_mm <= 0:
        return {"lengths_mm": [], "usable_span_mm": s_mm + 2.0}  # less than ~2 mm of usable ruler: no drag fits
    l3 = int(math.floor(0.9 * s_mm))
    lengths = [int(round(l3 * 7 / 9)), int(round(l3 * 8 / 9)), l3]
    a = ruler_point(found, first_mm + 1.0)
    ends = [ruler_point(found, first_mm + 1.0 + L) for L in lengths]
    px = [float(np.linalg.norm(e - a)) * preview_width / width for e in ends]
    q = min(0.5, 200.0 / px[0]) if px[0] > 0 else 0.5
    return {"start": norm(a), "ends": [norm(e) for e in ends], "lengths_mm": lengths, "preview_px": px,
            "wrong_mm": lengths[1] + max(2, math.ceil(0.05 * lengths[1])), "short_end": norm(a + q * (ends[0] - a)),
            "short_preview_px": q * px[0], "usable_span_mm": s_mm + 2.0}


def locate_main(argv: list[str]) -> int:
    """``locate photo.png --preview-width W [--marks x0,y0,x1,y1] [--out rulers.json]``: the rulers in an app photo (its
    metadata gives the prior scale), each with three drags on it (``plan_drags``). Exit 0, or 3 if none was found."""
    import argparse
    import json
    from pathlib import Path

    from .pngio import read_png

    ap = argparse.ArgumentParser(prog="holoscope.calib locate", description=locate_main.__doc__)
    ap.add_argument("photo", type=Path)
    ap.add_argument("--preview-width", type=int, required=True)
    ap.add_argument("--marks", help="x0,y0,x1,y1: two photo points along a ruler's ticks (where to look)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    m = [float(v) for v in a.marks.split(",")] if a.marks else None
    if m is not None and len(m) != 4:
        raise ValueError("--marks needs x0,y0,x1,y1 (four numbers)")
    img, _, text = read_png(a.photo)
    if "holoscope" not in text:
        raise ValueError("the photo has no holoscope metadata")
    meta = json.loads(text["holoscope"])
    if "focus_diopters" not in meta or "plane_model" not in meta or "f" not in meta["plane_model"]:
        raise ValueError("the photo's metadata lacks focus_diopters or plane_model.f")
    mpp = prior_mm_per_px(meta["focus_diopters"], meta["plane_model"]["f"])
    found = locate_rulers(luma(img), mpp, marks=((m[0], m[1]), (m[2], m[3])) if m else None)
    rulers = [{**{k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in r.items() if k != "ruler"},
               "plan": plan_drags(r, img.shape[1], img.shape[0], a.preview_width)} for r in found]
    res = {"photo": a.photo.name, "size": [int(img.shape[1]), int(img.shape[0])],
           "focus_diopters": meta["focus_diopters"], "prior_mm_per_px": mpp, "rulers": rulers}
    out = json.dumps(res, indent=1, default=float)
    if a.out:
        a.out.write_text(out + "\n", encoding="utf-8", newline="\n")
    print(out)
    return 0 if found else 3


def main(argv: list[str] | None = None) -> int:
    """Fit f, k1, k2 from the rulers in a photo (gravity from its metadata), or with --pose the plane pose, height and
    distortion from the image, and print the calibrate intent extras."""
    import argparse
    import json
    import sys
    from pathlib import Path

    from .pngio import read_png

    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["locate"]:
        return locate_main(args[1:])

    ap = argparse.ArgumentParser(description="fit the camera's focal length and distortion from rulers in a photo")
    ap.add_argument("photo", type=Path)
    ap.add_argument("truth", type=Path, help="rulers, as for holoscope.gates.scale")
    ap.add_argument("--free", help="parameters to fit (default f,k1,k2; with --pose k1,k2,tx,ty,height_mm)")
    ap.add_argument("--pose", action="store_true",
                    help="fit the plane pose from the image (fit_pose) on the rulers whose role is 'fit' (all if none)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(args)
    img, _, text = read_png(a.photo)
    if "holoscope" not in text:
        raise ValueError("the photo has no holoscope metadata")
    meta = json.loads(text["holoscope"])
    if "plane_model" not in meta or "focus_diopters" not in meta:
        raise ValueError("the photo's metadata lacks plane_model or focus_diopters")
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

