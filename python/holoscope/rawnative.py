"""ctypes binding of the capture engine's C ABI (core/include/holoscope/c_api_capture.h): DNG, burst, noise, merge.

Uses the same library as native.py; kept in its own module so the capture engine does not edit the shared binding.
"""
from __future__ import annotations

import ctypes as C
from functools import lru_cache

import numpy as np

from .dng import DngMeta
from .native import lib as _lib
from .rawmerge import NoiseModel

CAPTURE_ABI = 1
_D9 = C.c_double * 9


class DngMetaC(C.Structure):
    _fields_ = [("width", C.c_int), ("height", C.c_int), ("cfa", C.c_int), ("black", C.c_double * 4),
                ("white", C.c_double), ("color_matrix1", _D9), ("color_matrix2", _D9), ("forward_matrix1", _D9),
                ("forward_matrix2", _D9), ("calibration1", _D9), ("calibration2", _D9), ("illuminant1", C.c_int),
                ("illuminant2", C.c_int), ("has_matrix2", C.c_int), ("has_forward", C.c_int),
                ("as_shot_neutral", C.c_double * 3), ("orientation", C.c_int), ("exposure_s", C.c_double),
                ("fnumber", C.c_double), ("focal_mm", C.c_double), ("iso", C.c_int), ("baseline_exposure", C.c_double),
                ("noise_n", C.c_int), ("noise_profile", C.c_double * 6), ("make", C.c_char_p), ("model", C.c_char_p),
                ("unique_model", C.c_char_p), ("software", C.c_char_p), ("datetime", C.c_char_p),
                ("description", C.c_char_p)]


class NoiseC(C.Structure):
    _fields_ = [("shot_per_iso", C.c_double), ("read_per_iso2", C.c_double), ("read_floor", C.c_double)]


def to_c(m: DngMeta) -> DngMetaC:
    if len(m.black) != 4:
        raise ValueError(f"black needs 4 levels, got {len(m.black)}")
    if len(m.as_shot_neutral) != 3:
        raise ValueError(f"as_shot_neutral needs 3 gains, got {len(m.as_shot_neutral)}")
    for name in ("color_matrix1", "color_matrix2", "forward_matrix1", "forward_matrix2", "calibration1",
                 "calibration2"):
        if len(getattr(m, name)) != 9:
            raise ValueError(f"{name} needs 9 values, got {len(getattr(m, name))}")
    if len(m.noise_profile) not in (0, 6):
        raise ValueError(f"noise_profile needs 0 or 6 values, got {len(m.noise_profile)}")
    c = DngMetaC()
    c.width, c.height, c.cfa = m.width, m.height, m.cfa
    c.black[:] = list(m.black)
    c.white = m.white
    for name in ("color_matrix1", "color_matrix2", "forward_matrix1", "forward_matrix2", "calibration1",
                 "calibration2"):
        getattr(c, name)[:] = list(getattr(m, name))
    c.illuminant1, c.illuminant2 = m.illuminant1, m.illuminant2
    c.has_matrix2, c.has_forward = int(m.has_matrix2), int(m.has_forward)
    c.as_shot_neutral[:] = list(m.as_shot_neutral)
    c.orientation, c.exposure_s, c.fnumber = m.orientation, m.exposure_s, m.fnumber
    c.focal_mm, c.iso = m.focal_mm, m.iso
    c.baseline_exposure = m.baseline_exposure
    c.noise_n = 3 if len(m.noise_profile) == 6 else 0
    if c.noise_n:
        c.noise_profile[:] = list(m.noise_profile)
    for name in ("make", "model", "unique_model", "software", "datetime", "description"):
        setattr(c, name, getattr(m, name).encode("utf-8", "replace"))  # dng.py writes the same bytes
    return c


@lru_cache(maxsize=1)
def lib() -> C.CDLL:
    L = _lib()
    vp, i, d, sz = C.c_void_p, C.c_int, C.c_double, C.c_size_t
    sigs = {
        "hsp_capture_abi": (i, []),
        "hsp_dng_write": (i, [C.c_char_p, vp, i, C.POINTER(DngMetaC)]),
        "hsp_dng_encode": (i, [vp, i, C.POINTER(DngMetaC), vp, sz, C.POINTER(sz)]),
        "hsp_burst_new": (vp, [i, i, i]),
        "hsp_burst_free": (None, [vp]),
        "hsp_burst_add": (i, [vp, vp, i, vp, d, i]),
        "hsp_burst_count": (i, [vp]),
        "hsp_burst_width": (i, [vp]),
        "hsp_burst_height": (i, [vp]),
        "hsp_burst_drop": (i, [vp, i]),
        "hsp_burst_frame_stats": (i, [vp, i, vp]),
        "hsp_burst_frame_dng": (i, [vp, i, C.c_char_p, C.POINTER(DngMetaC)]),
        "hsp_burst_ptc": (i, [vp, i, i, i, vp, vp, i]),
        "hsp_fit_ptc": (i, [vp, vp, i, i, vp]),
        "hsp_fit_noise": (i, [vp, vp, vp, i, C.POINTER(NoiseC)]),
        "hsp_burst_merge": (i, [vp, i, vp, i, i, C.POINTER(NoiseC), i, vp, vp]),
        "hsp_burst_merged": (i, [vp, i, vp]),
        "hsp_burst_merged_dng": (i, [vp, i, C.c_char_p, C.POINTER(DngMetaC), d, d]),
        "hsp_burst_sr": (i, [vp, vp, i, i, i, C.POINTER(NoiseC), vp, vp]),
        "hsp_burst_sr_progress": (i, [vp]),
        "hsp_burst_sr_params": (i, [vp, vp, i]),
        "hsp_burst_sr_get": (i, [vp, vp, vp]),
        "hsp_burst_sr_png": (i, [vp, C.c_char_p, C.c_char_p, vp, vp, d, C.c_char_p, vp]),
    }
    for name, (res, args) in sigs.items():
        fn = getattr(L, name)
        fn.restype, fn.argtypes = res, args
    if L.hsp_capture_abi() != CAPTURE_ABI:
        raise RuntimeError(f"capture ABI mismatch: {L.hsp_capture_abi()} != {CAPTURE_ABI}")
    return L


def _p(a: np.ndarray) -> C.c_void_p:
    return a.ctypes.data_as(C.c_void_p)


def dng_encode(pixels: np.ndarray, m: DngMeta) -> bytes:
    px = np.ascontiguousarray(pixels, dtype=np.uint16)
    mc = to_c(m)
    n = C.c_size_t(0)
    if lib().hsp_dng_encode(_p(px), px.shape[1], C.byref(mc), None, 0, C.byref(n)) != 0:
        raise ValueError("hsp_dng_encode failed")
    buf = np.zeros(n.value, dtype=np.uint8)
    if lib().hsp_dng_encode(_p(px), px.shape[1], C.byref(mc), _p(buf), n.value, C.byref(n)) != 0:
        raise ValueError("hsp_dng_encode failed")
    return buf.tobytes()


class Burst:
    """A native burst: frames are copied in; merges run in the core."""

    def __init__(self, w: int, h: int, white: int):
        self.w, self.h = w, h
        self.h_ = lib().hsp_burst_new(w, h, white)
        if not self.h_:
            raise ValueError("hsp_burst_new failed")

    def close(self) -> None:
        if self.h_:
            lib().hsp_burst_free(self.h_)
            self.h_ = None

    def __enter__(self) -> "Burst":
        return self

    def __exit__(self, *a: object) -> None:
        self.close()

    def add(self, px: np.ndarray, black: tuple[float, ...], exposure_s: float, iso: int) -> int:
        a = np.ascontiguousarray(px, dtype=np.uint16)
        if a.ndim != 2 or a.shape != (self.h, self.w):
            raise ValueError(f"frame must be ({self.h}, {self.w}) uint16, got shape {a.shape}")
        if len(black) != 4:
            raise ValueError(f"black needs 4 levels, got {len(black)}")
        b = np.asarray(black, dtype=np.float32)
        r = lib().hsp_burst_add(self.h_, _p(a), a.shape[1], _p(b), exposure_s, iso)
        if r < 0:
            raise RuntimeError(f"hsp_burst_add {r}")
        return r

    def ptc(self, i: int, j: int, tile: int) -> tuple[np.ndarray, np.ndarray]:
        n = lib().hsp_burst_ptc(self.h_, i, j, tile, None, None, 0)
        if n < 0:
            raise RuntimeError(f"hsp_burst_ptc {n}")
        m, v = np.zeros(n), np.zeros(n)
        lib().hsp_burst_ptc(self.h_, i, j, tile, _p(m), _p(v), n)
        return m, v

    def merge(self, idx: list[int], ref_pos: int, nm: NoiseModel, align: bool = True, slot: int = 0
              ) -> tuple[np.ndarray, dict]:
        ia = np.asarray(idx, dtype=np.int32)
        st = np.zeros(8)
        offs = np.zeros(2 * len(idx), dtype=np.int32)
        nc = NoiseC(nm.shot_per_iso, nm.read_per_iso2, nm.read_floor)
        r = lib().hsp_burst_merge(self.h_, slot, _p(ia), len(idx), ref_pos, C.byref(nc), int(align), _p(st), _p(offs))
        if r != 0:
            raise RuntimeError(f"hsp_burst_merge {r}")
        out = np.zeros((self.h, self.w), dtype=np.float32)
        lib().hsp_burst_merged(self.h_, slot, _p(out))
        return out, {"mean_weight": st[0], "rejected_fraction": st[1], "clipped_out": int(st[2]),
                     "default_noise": bool(st[3]), "tiles": (int(st[4]), int(st[5])), "ms": st[6],
                     "offsets_raw": offs.reshape(-1, 2).tolist()}

    def super_res(self, idx: list[int], ref_pos: int, cfa: int, nm: NoiseModel | None,
                  params: list[float] | None = None) -> tuple[np.ndarray, np.ndarray, dict]:
        """Classical 2x multi-frame super-resolution (core raw_sr.hpp): (result, reference's own 2x upscale, stats);
        both images are (2h, 2w, 3) linear RGB, DN above black in the reference's exposure. params: the first values
        of hsp_burst_sr_params (None: the defaults the app uses)."""
        pv = np.asarray(params or [], dtype=np.float64)
        if lib().hsp_burst_sr_params(self.h_, _p(pv) if pv.size else None, int(pv.size)) != 0:
            raise RuntimeError("hsp_burst_sr_params")
        ia = np.asarray(idx, dtype=np.int32)
        st = np.zeros(16)
        fr = np.zeros(10 * len(idx))
        nc = None if nm is None else C.byref(NoiseC(nm.shot_per_iso, nm.read_per_iso2, nm.read_floor))
        r = lib().hsp_burst_sr(self.h_, _p(ia), len(idx), ref_pos, cfa, nc, _p(st), _p(fr))
        if r != 0:
            raise RuntimeError(f"hsp_burst_sr {r}")
        ow, oh = int(st[4]), int(st[5])
        sr = np.zeros((oh, ow, 3), dtype=np.float32)
        base = np.zeros((oh, ow, 3), dtype=np.float32)
        lib().hsp_burst_sr_get(self.h_, _p(sr), _p(base))
        models = ("identity", "affine", "translation", "global")
        frames = [{"A": f[:6].tolist(), "model": models[int(f[6])], "tiles_used": int(f[7]), "resid_rms_px": f[8],
                   "mean_weight": f[9]} for f in fr.reshape(-1, 10)]
        return sr, base, {"verdict": "gain" if st[0] > 0 else "no_gain", "gain_fraction": st[1],
                          "points": int(st[2]), "hole_fraction": st[3], "sigma_px": (st[11], st[12]),
                          "ms": {"grey": st[6], "register": st[7], "weights": st[8], "gather": st[9],
                                 "total": st[10]},
                          "frames": frames}

    def super_res_png(self, sr_path: str | None, base_path: str | None, wb: tuple[float, float, float],
                      ccm: tuple[float, ...], ppm: float = 0, text: str | None = None) -> float:
        """Writes the last super_res result and its comparison as 8-bit sRGB PNGs; returns the render gain."""
        w3, c9, g = np.asarray(wb, dtype=np.float64), np.asarray(ccm, dtype=np.float64), np.zeros(1)
        r = lib().hsp_burst_sr_png(self.h_, None if sr_path is None else sr_path.encode(),
                                   None if base_path is None else base_path.encode(), _p(w3), _p(c9), ppm,
                                   None if text is None else text.encode(), _p(g))
        if r != 0:
            raise RuntimeError(f"hsp_burst_sr_png {r}")
        return float(g[0])


def fit_ptc(mean: np.ndarray, var: np.ndarray, bins: int) -> dict:
    m, v = np.ascontiguousarray(mean, dtype=np.float64), np.ascontiguousarray(var, dtype=np.float64)
    out = np.zeros(4)
    lib().hsp_fit_ptc(_p(m), _p(v), len(m), bins, _p(out))
    return {"slope": out[0], "intercept": out[1], "bins": int(out[2]), "rms_rel": out[3]}
