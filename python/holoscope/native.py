"""ctypes binding of the C++ core's C ABI (core/include/holoscope/c_api.h).

The library is looked up in $HOLOSCOPE_LIB, next to this package, then in ../build/core (a source checkout).
"""
from __future__ import annotations

import ctypes as C
import os
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

ABI_VERSION = 1
_NAMES = {"win32": ["holoscope.dll", "libholoscope.dll"]}.get(sys.platform, ["libholoscope.so"])


class NativeUnavailable(RuntimeError):
    pass


def _candidates() -> list[Path]:
    out = []
    if os.environ.get("HOLOSCOPE_LIB"):
        out.append(Path(os.environ["HOLOSCOPE_LIB"]))
    here = Path(__file__).resolve().parent
    root = here.parent.parent
    for d in (here, root / "build" / "core", root / "build" / "core" / "Release"):
        out += [d / n for n in _NAMES]
    return out


@lru_cache(maxsize=1)
def lib() -> C.CDLL:
    errors = []
    for p in _candidates():
        if p.is_file():
            try:
                L = C.CDLL(str(p))
                break
            except OSError as e:
                errors.append(f"{p}: {e}")
    else:
        raise NativeUnavailable("holoscope native library not found (build core/ or set HOLOSCOPE_LIB). "
                                + "; ".join(errors))
    if L.hsp_abi_version() != ABI_VERSION:
        raise NativeUnavailable(f"ABI mismatch: library {L.hsp_abi_version()}, expected {ABI_VERSION}")
    vp, i, d, u64, cp = C.c_void_p, C.c_int, C.c_double, C.c_uint64, C.c_char_p
    sigs = {
        "hsp_set_threads": (None, [i]),
        "hsp_capture_open": (vp, [cp, cp, cp, cp, u64, cp]),
        "hsp_capture_write_frame": (i, [vp, cp, vp, vp, u64]),
        "hsp_capture_write_sensor": (i, [vp, vp, u64]),
        "hsp_capture_close": (i, [vp, cp, u64]),
        "hsp_modified_laplacian": (i, [vp, i, i, i, vp]),
        "hsp_focus_score": (d, [vp, i, i, i, i, i, i, i]),
        "hsp_nv21_to_rgb": (i, [vp, i, vp, i, i, i, vp]),
        "hsp_write_png": (i, [cp, vp, i, i, i, i, d, cp, i]),
        "hsp_png_compressed": (i, []),
    }
    for name, (res, args) in sigs.items():
        fn = getattr(L, name)
        fn.restype, fn.argtypes = res, args
    return L


def set_threads(n: int) -> None:
    lib().hsp_set_threads(n)


class NativeCaptureWriter:
    """The core's CaptureWriter through the C ABI (the code the app runs)."""

    def __init__(self, path: str | Path, library: str, device_json: str, session_json: str, create_time_ns: int,
                 run_id: str):
        self._h = lib().hsp_capture_open(str(path).encode(), library.encode(), device_json.encode(),
                                         session_json.encode(), create_time_ns, run_id.encode())
        if not self._h:
            raise OSError(f"hsp_capture_open failed for {path}")

    def write_frame(self, camera_id: str, header128: bytes, pixels: bytes, publish_time_ns: int) -> None:
        payload = int.from_bytes(header128[116:120], "little")  # the core reads this many bytes from pixels
        if len(header128) != 128 or len(pixels) < payload:
            raise ValueError(f"{len(pixels)} pixel bytes for a payload of {payload}")
        if lib().hsp_capture_write_frame(self._h, camera_id.encode(), header128, pixels, publish_time_ns) != 0:
            raise OSError("hsp_capture_write_frame failed")

    def write_sensor(self, event40: bytes, publish_time_ns: int) -> None:
        if lib().hsp_capture_write_sensor(self._h, event40, publish_time_ns) != 0:
            raise OSError("hsp_capture_write_sensor failed")

    def close(self, stats_json: str, time_ns: int) -> None:
        rc = lib().hsp_capture_close(self._h, stats_json.encode(), time_ns)
        self._h = None
        if rc != 0:
            raise OSError("hsp_capture_close failed")


def modified_laplacian(img: np.ndarray) -> np.ndarray:
    a = np.ascontiguousarray(img, dtype=np.uint8)
    if a.ndim != 2:
        raise ValueError(f"modified_laplacian needs a 2-D image, got shape {a.shape}")
    h, w = a.shape
    out = np.empty((h, w), dtype=np.int32)
    if lib().hsp_modified_laplacian(a.ctypes.data, w, h, w, out.ctypes.data) != 0:
        raise ValueError("hsp_modified_laplacian failed")
    return out


def nv21_to_rgb(nv21: bytes, w: int, h: int) -> np.ndarray:
    if w <= 0 or h <= 0:
        raise ValueError(f"nv21_to_rgb needs a positive size, got {w}x{h}")
    need = w * h + 2 * ((w + 1) // 2) * ((h + 1) // 2)  # luma plus the interleaved chroma plane
    if len(nv21) < need:
        raise ValueError(f"{len(nv21)} NV21 bytes for a {w}x{h} frame (needs {need})")
    buf = np.frombuffer(nv21, dtype=np.uint8)
    cw = 2 * ((w + 1) // 2)
    out = np.empty((h, w, 3), dtype=np.uint8)
    if lib().hsp_nv21_to_rgb(buf.ctypes.data, w, buf[w * h:].ctypes.data, cw, w, h, out.ctypes.data) != 0:
        raise ValueError("hsp_nv21_to_rgb failed")
    return out


def write_png(path: str | Path, img: np.ndarray, pixels_per_metre: float = 0.0,
              text: dict[str, str] | None = None, level: int = 1) -> None:
    a = np.ascontiguousarray(img)
    if a.dtype not in (np.uint8, np.uint16):
        raise ValueError("uint8 or uint16 only")
    if a.ndim not in (2, 3):
        raise ValueError(f"write_png needs a 2-D or 3-D image, got shape {a.shape}")
    ch = 1 if a.ndim == 2 else a.shape[2]
    if ch not in (1, 3, 4):
        raise ValueError(f"write_png needs 1, 3 or 4 channels, got {ch}")
    blob = b"".join(k.encode() + b"\0" + v.encode() + b"\0" for k, v in (text or {}).items()) + b"\0"
    rc = lib().hsp_write_png(str(path).encode(), a.ctypes.data, a.shape[1], a.shape[0], ch, a.dtype.itemsize * 8,
                             pixels_per_metre, blob, level)
    if rc != 0:
        raise OSError(f"hsp_write_png failed ({rc})")