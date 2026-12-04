"""Twin renderer for the light methods (G-TOPO-TWIN-4): the bench as it is, lit by rear sources at known positions.

Nothing is flush: a card of some thickness lies on the table, bowed; a rigid blade slab stands off the card by a gap
that rises along its long edge (a tilt). Paper has fibre-scale albedo texture and micro-slopes; printed marks are dark,
a few µm proud (geometry ignored: their shadows are far below a pixel) and glossier than paper. The camera is static,
tilted like the phone on its stand; every source sits near the lens. Rendering is analytic ray casting with an exact
shadow test toward each source (segments against the card and blade slabs), supersampled, linear (RAW-like) with
shot and read noise. Truth: the visible surface's height, label and step at depth edges, never seen by the
estimators, which get only images, the source positions and the intrinsics.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


def look_at(C: np.ndarray, target: np.ndarray, up: np.ndarray = np.array([0.0, 1.0, 0.0])) -> np.ndarray:
    """R_wc: columns are the camera's x (right), y (down), z (forward) axes in world coordinates."""
    z = target - C
    z = z / np.linalg.norm(z)
    x = np.cross(z, up)
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    return np.stack([x, y, z], 1)


@dataclass
class Slab:
    """A part over a rectangle: top h + gx·dx + gy·dy + kx·dx² + ky·dy² about the rectangle's centre, solid down to
    top - thick (thick=None: down to the table)."""
    x0: float
    x1: float
    y0: float
    y1: float
    h: float
    gx: float = 0.0
    gy: float = 0.0
    kx: float = 0.0
    ky: float = 0.0
    thick: float | None = None
    material: str = "paper"

    def top(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        dx, dy = x - (self.x0 + self.x1) / 2, y - (self.y0 + self.y1) / 2
        return self.h + self.gx * dx + self.gy * dy + self.kx * dx ** 2 + self.ky * dy ** 2

    def grad(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        dx, dy = x - (self.x0 + self.x1) / 2, y - (self.y0 + self.y1) / 2
        return self.gx + 2 * self.kx * dx, self.gy + 2 * self.ky * dy

    def inside(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return (x >= self.x0) & (x < self.x1) & (y >= self.y0) & (y < self.y1)

    def bottom(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return np.zeros_like(x) if self.thick is None else self.top(x, y) - self.thick


@dataclass
class Bench:
    slabs: list[Slab]
    tex: np.ndarray  # albedo texture on a world grid, values 0..1
    pitch: float
    origin: np.ndarray
    slope_tex: np.ndarray  # paper micro-slopes (two channels, radians) on the same grid
    ink_level: float = 0.35

    def visible(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(index of the top slab at (x, y), -1 for the table; its height)."""
        z = np.zeros_like(x)
        lab = np.full(np.shape(x), -1)
        for i, s in enumerate(self.slabs):
            t = s.top(x, y)
            up = s.inside(x, y) & (t > z)
            z = np.where(up, t, z)
            lab = np.where(up, i, lab)
        return lab, z

    def _grid(self, a: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        gx = np.clip((x - self.origin[0]) / self.pitch, 0, a.shape[1] - 1.001)
        gy = np.clip((y - self.origin[1]) / self.pitch, 0, a.shape[0] - 1.001)
        i, j = np.floor(gy).astype(int), np.floor(gx).astype(int)
        fy, fx = gy - i, gx - j
        return (a[i, j] * (1 - fx) + a[i, j + 1] * fx) * (1 - fy) + (a[i + 1, j] * (1 - fx) + a[i + 1, j + 1] * fx) * fy

    def texture(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return self._grid(self.tex, x, y)


def _smooth_noise(rng: np.random.Generator, n: int, sig: float) -> np.ndarray:
    f = np.fft.rfft2(rng.standard_normal((n, n)))
    fy, fx = np.fft.fftfreq(n)[:, None], np.fft.rfftfreq(n)[None, :]
    a = np.fft.irfft2(f * np.exp(-2 * (np.pi * sig) ** 2 * (fx ** 2 + fy ** 2)), s=(n, n))
    return a / a.std()


def make_bench(rng: np.random.Generator, gap_mm: tuple[float, float] = (0.0, 0.3), blade: bool = True,
               blade_mm: float = 0.1, card_mm: float = 0.25, card_sag_mm: float = 0.05, size_m: float = 0.03,
               pitch: float = 10e-6, paper_slope_deg: float = 1.5) -> Bench:
    n = int(size_m / pitch)
    tex = np.zeros((n, n))
    for sig, amp in ((6.0, 0.5), (15.0, 0.3), (40.0, 0.2)):  # 60-400 µm print-like marks
        tex += amp * _smooth_noise(rng, n, sig)
    tex = np.clip(0.5 + tex / (4 * tex.std()), 0, 1)
    slope = np.stack([_smooth_noise(rng, n, 3.0), _smooth_noise(rng, n, 3.0)], -1) * np.radians(paper_slope_deg)
    card = Slab(-0.008, 0.016, -0.009, 0.009, card_mm * 1e-3, kx=-card_sag_mm * 1e-3 / 0.012 ** 2, material="paper")
    slabs = [card]
    if blade:
        x0, x1, y0, y1 = BLADE
        xc, yc = (x0 + x1) / 2, (y0 + y1) / 2
        g0, g1 = gap_mm[0] * 1e-3, gap_mm[1] * 1e-3  # the gap rises along y: along the edge facing away from x
        ctop = float(card.top(np.array(xc), np.array(yc)))
        slabs.append(Slab(x0, x1, y0, y1, ctop + blade_mm * 1e-3 + (g0 + g1) / 2,
                          gx=float(card.grad(np.array(xc), np.array(yc))[0]), gy=(g1 - g0) / (y1 - y0),
                          thick=blade_mm * 1e-3, material="metal"))
    return Bench(slabs, tex, pitch, np.array([-size_m / 2, -size_m / 2]), slope)


BLADE = (-0.002, 0.006, -0.003, 0.003)  # x0, x1, y0, y1 in metres; long edge along x

# Depth inputs for G-TOPO-TWIN-4 method B: error models with parameters from measurements (docs/gates/TOPO.md).
DEPTH_MODELS = {
    # phone depth from focus: cells every 4 px, a 13 x 13 px window mean; sigma 0.051 D per stack (G-TOPO-DFF-1); a
    # different focus peak in 11 % of cells, offset uniform within +-2 D; 6 % of cells reported
    "dff": {"stride": 4, "window_r": 6, "sigma_d": 0.051, "jump_p": 0.11, "jump_d": 2.0, "valid_p": 0.06},
    # multi-view: 16 x 16 px cell medians; noise 0.0068 mm (largest TWIN-2 planarity RMS); 98.5 % reported
    "mv": {"cell": 16, "sigma_m": 6.8e-6, "valid_p": 0.985},
}


def depth_observation(z: np.ndarray, rng: np.random.Generator, kind: str, z0: float = 0.100) -> dict:
    """A depth map as a depth method would report the rendered height z (twin only): {"height", "cx", "cy",
    "valid"} on that method's cell grid, heights in metres (larger is higher). Diopter errors become height errors at
    the working distance z0 (dz = dd * z0^2)."""
    m = DEPTH_MODELS[kind]
    h, w = z.shape
    if kind == "dff":
        from holoscope.topo.light import _box  # the same window sum as the evaluator's smoothing
        cx = np.arange(0, w, m["stride"]) + m["stride"] // 2
        cy = np.arange(0, h, m["stride"]) + m["stride"] // 2
        cx, cy = cx[cx < w], cy[cy < h]
        hc = _box(z, m["window_r"])[np.ix_(cy, cx)]
        noise = rng.normal(0.0, m["sigma_d"], hc.shape)
        jump = rng.random(hc.shape) < m["jump_p"]
        noise = np.where(jump, rng.uniform(-m["jump_d"], m["jump_d"], hc.shape), noise)
        hc = hc + noise * z0 ** 2
    else:
        c = m["cell"]
        gh, gw = h // c, w // c
        hc = np.median(z[:gh * c, :gw * c].reshape(gh, c, gw, c).transpose(0, 2, 1, 3).reshape(gh, gw, -1), -1)
        hc = hc + rng.normal(0.0, m["sigma_m"], hc.shape)
        cx, cy = np.arange(gw) * c + c // 2, np.arange(gh) * c + c // 2
    valid = rng.random(hc.shape) < m["valid_p"]
    return {"height": hc, "cx": cx, "cy": cy, "valid": valid}


@dataclass
class Rig:
    """Static camera and rear sources. Source positions are in the camera frame (x right, y down, z forward), metres;
    the lens centre is the origin. powers are relative radiant intensities."""
    f_px: float = 3071.4
    w: int = 640
    h: int = 480
    z0: float = 0.100
    tilt_deg: float = 16.0
    sources: dict = field(default_factory=lambda: {"flash": np.array([0.008, 0.0, 0.0]),
                                                   "hr_red": np.array([0.014, 0.003, 0.0])})
    powers: dict = field(default_factory=lambda: {"flash": 1.0, "hr_red": 0.6})

    def pose(self) -> tuple[np.ndarray, np.ndarray]:
        t = np.radians(self.tilt_deg)
        C = np.array([0.0, -self.z0 * np.sin(t), self.z0 * np.cos(t)])
        return look_at(C, np.zeros(3)), C

    @property
    def K(self) -> np.ndarray:
        return np.array([self.f_px, self.f_px, (self.w - 1) / 2, (self.h - 1) / 2])


def _hit(bench: Bench, C: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """First intersection of rays C + t d with the visible surface (tops highest first, then the table)."""
    X = np.full(d.shape, np.nan)
    lab = np.full(d.shape[:-1], -2)
    order = sorted(range(len(bench.slabs)), key=lambda i: -bench.slabs[i].h) + [-1]
    for i in order:
        s = bench.slabs[i] if i >= 0 else None
        t = ((s.h if s else 0.0) - C[2]) / d[..., 2]
        if s is not None:
            for _ in range(5):
                x, y = C[0] + t * d[..., 0], C[1] + t * d[..., 1]
                t = (s.top(x, y) - C[2]) / d[..., 2]
        P = C + t[..., None] * d
        vis = bench.visible(P[..., 0], P[..., 1])[0]
        hit = (lab == -2) & (vis == i)
        X[hit] = P[hit]
        lab[hit] = i
    wall = np.full(d.shape, np.nan)
    left = np.nonzero(lab.ravel() == -2)[0]
    if len(left):  # rays that meet a side wall, or pass under the blade through its gap: march, then bisect
        dd = d.reshape(-1, 3)[left]
        zt = max(s.h for s in bench.slabs) + 1e-3
        t0 = (zt - C[2]) / dd[:, 2]
        t1 = -C[2] / dd[:, 2]

        def inside(t: np.ndarray) -> np.ndarray:
            P = C + t[..., None] * dd if t.ndim == 1 else C + t[..., None] * dd[:, None, :]
            idx = np.full(t.shape, -2)
            for i in range(len(bench.slabs) - 1, -1, -1):
                s = bench.slabs[i]
                x, y, z = P[..., 0], P[..., 1], P[..., 2]
                idx = np.where((idx == -2) & s.inside(x, y) & (z <= s.top(x, y)) & (z >= s.bottom(x, y)), i, idx)
            return np.where((idx == -2) & (P[..., 2] <= 0), -1, idx)

        ts = t0[:, None] + (t1 - t0)[:, None] * np.linspace(0, 1, 257)[None, :]
        ins = inside(ts)
        k = np.argmax(ins != -2, axis=1)
        lo, hi = ts[np.arange(len(k)), np.maximum(k - 1, 0)], ts[np.arange(len(k)), k]
        for _ in range(30):
            mid = (lo + hi) / 2
            m = inside(mid) != -2
            hi, lo = np.where(m, mid, hi), np.where(m, lo, mid)
        P = C + hi[:, None] * dd
        li = inside(hi)
        Xf, lf, wf = X.reshape(-1, 3), lab.ravel(), wall.reshape(-1, 3)
        Xf[left], lf[left] = P, li
        for j, (p, i) in enumerate(zip(P, li)):
            if i < 0:
                continue
            s = bench.slabs[i]
            if abs(p[2] - float(s.top(np.array(p[0]), np.array(p[1])))) < 2e-6:
                continue  # entered through the top (under another part): an ordinary top point
            dists = [p[0] - s.x0, s.x1 - p[0], p[1] - s.y0, s.y1 - p[1]]
            wf[left[j]] = [(-1, 0, 0), (1, 0, 0), (0, -1, 0), (0, 1, 0)][int(np.argmin(dists))]
        X, lab, wall = Xf.reshape(X.shape), lf.reshape(lab.shape), wf.reshape(wall.shape)
    return X, lab, wall


def _lit(bench: Bench, X: np.ndarray, L: np.ndarray, n_samp: int = 48) -> np.ndarray:
    """1 where the segment X -> L is free of every slab, else 0. Only the part of the segment below the highest top
    can be blocked; it is sampled densely."""
    zmax = max(s.h for s in bench.slabs) + 1e-3
    out = np.ones(X.shape[0])
    D = L[None, :] - X
    tmax = np.clip((zmax - X[:, 2]) / D[:, 2], 0, 1)
    # only points whose blocking range comes near a slab footprint can be shadowed
    reach = np.abs(D[:, :2]) * tmax[:, None]
    cand = np.zeros(X.shape[0], bool)
    for s in bench.slabs:
        cand |= ((X[:, 0] + reach[:, 0] >= s.x0 - 1e-6) & (X[:, 0] - reach[:, 0] <= s.x1 + 1e-6)
                 & (X[:, 1] + reach[:, 1] >= s.y0 - 1e-6) & (X[:, 1] - reach[:, 1] <= s.y1 + 1e-6))
    idx = np.nonzero(cand)[0]
    for a in range(0, len(idx), 200_000):
        k = idx[a:a + 200_000]
        ts = np.linspace(1e-4, 1.0, n_samp)[None, :] * tmax[k, None]
        P = X[k, None, :] + ts[..., None] * D[k, None, :]
        blocked = np.zeros(len(k), bool)
        for s in bench.slabs:
            x, y, z = P[..., 0], P[..., 1], P[..., 2]
            ins = s.inside(x, y) & (z < s.top(x, y) - 1e-7) & (z > s.bottom(x, y) + 1e-7)
            blocked |= ins.any(1)
        out[k] = np.where(blocked, 0.0, 1.0)
    return out


def render(bench: Bench, rig: Rig, rng: np.random.Generator, ss: int = 3, ambient: float = 0.35,
           ink_gloss: float = 0.25, ink_lobe_deg: float = 12.0, metal_diffuse: float = 0.35,
           metal_gloss: float = 3.0, metal_lobe_deg: float = 4.0, full_well: float = 3000.0,
           read_noise: float = 2.0, n_avg: int = 16) -> dict:
    """Frames 'unlit' (room light only) and one per source (room plus that source), linear DN (12-bit scale), and
    the truth maps. The room is a uniform overcast from above: it fills every source's shadow. Each frame is the mean of
    n_avg exposures (an interleaved burst: lit and unlit alternate), so noise falls as 1/sqrt(n_avg)."""
    R, C = rig.pose()
    fx, fy, cx, cy = rig.K
    W, H = rig.w, rig.h
    Ls = {k: C + R @ p for k, p in rig.sources.items()}
    acc = {k: np.zeros((H, W)) for k in ["unlit", *rig.sources]}
    z_acc = np.zeros((H, W))
    ink_acc = np.zeros((H, W))
    wall_acc = np.zeros((H, W))
    lab_acc = np.zeros((H, W, len(bench.slabs) + 1))
    for sy in range(ss):
        for sx in range(ss):
            # jittered: each sub-sample at a random place in its sub-cell, so a shadow narrower than the sub-sample
            # spacing is still rendered with the right mean coverage
            u = np.arange(W)[None, :] + (sx + rng.random((H, W))) / ss - 0.5
            v = np.arange(H)[:, None] + (sy + rng.random((H, W))) / ss - 0.5
            d = np.stack([(u - cx) / fx, (v - cy) / fy, np.ones_like(u)], -1) @ R.T
            X, lab, wall = _hit(bench, C, d)
            Xf, labf, wf = X.reshape(-1, 3), lab.ravel(), wall.reshape(-1, 3)
            isw = np.isfinite(wf[:, 0])
            # normal: the top's slope plus paper micro-slopes (metal is smooth)
            gx = np.zeros(len(Xf))
            gy = np.zeros(len(Xf))
            for i, s in enumerate(bench.slabs):
                m = labf == i
                a, b = s.grad(Xf[m, 0], Xf[m, 1])
                gx[m], gy[m] = a, b
            paper = np.array([bench.slabs[i].material != "metal" if i >= 0 else True for i in labf])
            gx[paper] += bench._grid(bench.slope_tex[..., 0], Xf[paper, 0], Xf[paper, 1])
            gy[paper] += bench._grid(bench.slope_tex[..., 1], Xf[paper, 0], Xf[paper, 1])
            nrm = np.stack([-gx, -gy, np.ones_like(gx)], 1)
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            nrm[isw] = wf[isw]  # side walls face sideways
            tex = bench.texture(Xf[:, 0], Xf[:, 1])
            ink = paper & (tex < bench.ink_level)
            rho = np.where(paper, np.where(ink, 0.12 + 0.3 * tex, 0.75 + 0.1 * (tex - 0.5)), metal_diffuse)
            V = C[None, :] - Xf
            V /= np.linalg.norm(V, axis=1, keepdims=True)
            room = ambient * (0.75 + 0.25 * nrm[:, 2])
            base = rho * room + np.where(ink, ink_gloss * 0.2 * ambient, 0.0)
            acc["unlit"] += base.reshape(H, W)
            for k, L in Ls.items():
                Dl = L[None, :] - Xf
                r = np.linalg.norm(Dl, axis=1)
                l = Dl / r[:, None]
                cosi = np.clip((nrm * l).sum(1), 0, None)
                irr = rig.powers[k] * (rig.z0 / r) ** 2 * _lit(bench, Xf, L)
                hv = l + V
                hv /= np.linalg.norm(hv, axis=1, keepdims=True)
                th = np.arccos(np.clip((nrm * hv).sum(1), -1, 1))
                spec = np.where(ink, ink_gloss * np.exp(-0.5 * (th / np.radians(ink_lobe_deg)) ** 2), 0.0)
                spec = np.where(paper, spec, metal_gloss * np.exp(-0.5 * (th / np.radians(metal_lobe_deg)) ** 2))
                acc[k] += (base + irr * (rho * cosi + spec)).reshape(H, W)
            z_acc += np.nan_to_num(X[..., 2])
            ink_acc += ink.reshape(H, W)
            wall_acc += isw.reshape(H, W)
            for i in range(-1, len(bench.slabs)):
                lab_acc[..., i + 1] += lab == i
    n = ss * ss
    out = {}
    for k, a in acc.items():
        e = np.clip(a / n, 0, None) * full_well * 0.9  # electrons
        e = (rng.poisson(e * n_avg) + rng.normal(0, read_noise * np.sqrt(n_avg), e.shape)) / n_avg
        out[k] = np.clip(np.rint(e * 4095 / full_well), 0, 4095).astype(np.uint16)
    return {"frames": out, "z": z_acc / n, "label": np.argmax(lab_acc, -1) - 1, "ink": ink_acc / n,
            "wall": wall_acc / n, "R": R, "C": C, "K": rig.K,
            "sources_cam": {k: v.copy() for k, v in rig.sources.items()}, "powers": dict(rig.powers)}


def edge_truth(bench: Bench, z: np.ndarray, label: np.ndarray, min_step_m: float = 20e-6) -> dict:
    """Depth edges in the image: neighbouring pixels on different surfaces whose heights differ by at least
    min_step_m. Returns a boolean map (both sides marked) and a signed map: +1 on the higher side."""
    e = np.zeros(z.shape, bool)
    hi = np.zeros(z.shape, int)
    for ax in (0, 1):
        a = np.diff(z, axis=ax)
        dl = np.diff(label, axis=ax) != 0
        m = dl & (np.abs(a) >= min_step_m)
        sl0 = [slice(None)] * 2
        sl1 = [slice(None)] * 2
        sl0[ax] = slice(0, -1)
        sl1[ax] = slice(1, None)
        e[tuple(sl0)] |= m
        e[tuple(sl1)] |= m
        hi[tuple(sl0)] += np.where(m & (a < 0), 1, 0)
        hi[tuple(sl1)] += np.where(m & (a > 0), 1, 0)
    return {"edge": e, "higher": hi > 0}
