"""ctypes binding of the core's NN entry points (hsp_nn_* in core/include/holoscope/c_api.h): the code the phone runs."""
from __future__ import annotations

import ctypes as C
from functools import lru_cache

import numpy as np

from .. import native


@lru_cache(maxsize=1)
def _lib() -> C.CDLL:
    L = native.lib()
    vp, i = C.c_void_p, C.c_int
    sigs = {
        "hsp_nn_load": (vp, [vp, C.c_size_t]),
        "hsp_nn_info": (i, [vp, vp]),
        "hsp_nn_run": (i, [vp, vp, i, i, vp, i, i]),
        "hsp_nn_free": (None, [vp]),
    }
    for name, (res, args) in sigs.items():
        fn = getattr(L, name)
        fn.restype, fn.argtypes = res, args
    return L


class NativeModel:
    """A model loaded by the core (validated: CRC, structure, overflow proof)."""

    def __init__(self, data: bytes):
        buf = C.create_string_buffer(bytes(data), len(data))
        self._h = _lib().hsp_nn_load(buf, len(data))
        if not self._h:
            raise ValueError("the core rejected the model")
        info = np.zeros(4, dtype=np.int64)
        _lib().hsp_nn_info(self._h, info.ctypes.data)
        self.in_channels, self.out_channels, self.radius, self.macs_per_pixel = (int(v) for v in info)

    def run(self, x: np.ndarray, threads: int = 0, tile: int = 0) -> np.ndarray:
        x = np.ascontiguousarray(x, dtype=np.int16)
        if x.ndim != 3 or x.shape[0] != self.in_channels:
            raise ValueError(f"input must be ({self.in_channels}, H, W)")
        _, h, w = x.shape
        out = np.empty((self.out_channels, h, w), dtype=np.int16)
        if _lib().hsp_nn_run(self._h, x.ctypes.data, w, h, out.ctypes.data, threads, tile) != 0:
            raise RuntimeError("hsp_nn_run failed")
        return out

    def close(self) -> None:
        if self._h:
            _lib().hsp_nn_free(self._h)
            self._h = None

    def __del__(self) -> None:
        self.close()
