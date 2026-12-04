"""DNG: Python and C++ writers give identical bytes; LibRaw (rawpy) reads back CFA, levels, neutral and orientation."""
from __future__ import annotations

import ctypes as C
import os

import numpy as np
import pytest

from holoscope.dngio import DngMeta, dng_bytes, raw_merge, write_dng


def meta() -> DngMeta:
    return DngMeta(cfa=1, white_level=1023, black_level=[64.0, 64.5, 63.75, 64.0], as_shot_neutral=[0.52, 1.0, 0.61],
                   color_matrix1=[0.81, -0.21, -0.07, -0.42, 1.24, 0.19, -0.05, 0.13, 0.55],
                   color_matrix2=[1.10, -0.46, 0.02, -0.39, 1.21, 0.21, -0.03, 0.17, 0.71],
                   forward_matrix1=[0.62, 0.21, 0.13, 0.25, 0.78, -0.03, 0.04, -0.15, 0.94], has_forward=True,
                   illuminant1=21, illuminant2=17, orientation=6, exposure_s=0.02, f_number=1.7,
                   focal_length_mm=4.3, iso=160, make="samsung", model="SM-N950F", software="holoscope test",
                   description='{"schema":"holoscope.image/1"}')


def raw(h: int = 48, w: int = 64) -> np.ndarray:
    y, x = np.mgrid[0:h, 0:w]
    return ((x * 13 + y * 7) % 960 + 64).astype(np.uint16)


def native_lib():
    try:
        from holoscope import native
        return native.lib()
    except Exception as e:  # noqa: BLE001
        if os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") == "1":
            raise
        pytest.skip(f"native library unavailable: {e}")


def test_python_and_cpp_write_identical_bytes(tmp_path):
    lib = native_lib()
    m, r = meta(), raw()
    padded = np.zeros((r.shape[0], r.shape[1] + 8), np.uint16)  # padded rows, as Android RAW images may have
    padded[:, :r.shape[1]] = r
    nums = (C.c_double * 71)(*m.nums())
    lib.hsp_write_dng.argtypes = [C.c_char_p, C.c_void_p, C.c_int, C.c_int, C.c_int64, C.POINTER(C.c_double),
                                  C.c_char_p]
    out = tmp_path / "c.dng"
    rc = lib.hsp_write_dng(str(out).encode(), padded.ctypes.data, r.shape[1], r.shape[0], padded.strides[0], nums,
                           m.strs())
    assert rc == 0
    assert out.read_bytes() == dng_bytes(r, m)
    m2 = meta()
    m2.black_level = [64.0, 64.5, 63.75, 64.001]
    assert dng_bytes(r, m2) != out.read_bytes()  # negative control: a different input is seen


def test_merge_matches_cpp():
    lib = native_lib()
    rng = np.random.default_rng(1)
    fr = [rng.integers(0, 1024, (40, 56), dtype=np.uint16) for _ in range(7)]
    ptrs = (C.c_void_p * 7)(*[f.ctypes.data for f in fr])
    strides = (C.c_int64 * 7)(*[f.strides[0] for f in fr])
    out = np.zeros((40, 56), np.uint16)
    lib.hsp_raw_merge.argtypes = [C.POINTER(C.c_void_p), C.POINTER(C.c_int64), C.c_int, C.c_int, C.c_int, C.c_int,
                                  C.c_void_p]
    assert lib.hsp_raw_merge(ptrs, strides, 7, 56, 40, 4, out.ctypes.data) == 0
    assert (out == raw_merge(fr, 4)).all()


def test_libraw_reads_the_tags(tmp_path):
    rawpy = pytest.importorskip("rawpy")
    m, r = meta(), raw(96, 128)
    p = tmp_path / "t.dng"
    write_dng(p, r, m)
    with rawpy.imread(str(p)) as im:
        assert im.raw_image_visible.shape == r.shape
        assert (im.raw_image_visible == r).all()
        assert im.raw_pattern.tolist() == [[1, 0], [2, 3]]  # GRBG; rawpy numbers the second green 3
        assert im.white_level == 1023
        assert np.allclose(im.black_level_per_channel, [64, 64, 64, 64], atol=1)
        wb = np.array(im.camera_whitebalance[:3])
        assert np.allclose(wb / wb[1], [1 / 0.52, 1.0, 1 / 0.61], rtol=1e-3)
        assert im.sizes.flip in (5, 6)  # Orientation 6 (rotate 90 clockwise)
