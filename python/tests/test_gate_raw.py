"""G-RAW judge on synthetic DNGs written by the twin writer: a correct file passes, a wrong level or matrix fails."""
from __future__ import annotations

import math

import numpy as np
import pytest

from holoscope.dngio import DngMeta, raw_merge, read_tags, write_dng
from holoscope.gates.raw import judge_burst, judge_dng, snr_gain

W, H = 128, 96
CM1 = [0.6748, -0.0889, -0.1123, -0.5039, 1.4063, 0.0674, -0.2197, 0.4951, 0.4834]
CM2 = [1.2461, -0.5176, -0.165, -0.4131, 1.4121, 0.1162, -0.0654, 0.3223, 0.6934]
FM1 = [0.7158, 0.0234, 0.2256, 0.2578, 0.7422, 0.0, 0.0449, -0.5664, 1.3467]
FM2 = [0.6055, 0.0918, 0.2666, 0.1504, 0.8369, 0.0137, -0.0576, -0.9063, 1.7891]


def report(n=3):
    frames = [{"file": f"raw_t_{i:02d}.dng", "interval_ms": None if i == 0 else 33.3, "exposure_ns": 19990000,
               "exposure_ns_requested": 19990000, "iso": 160, "iso_requested": 160, "black_level": [0.0] * 4,
               "as_shot_neutral": [0.622, 1.0, 0.569]} for i in range(n)]
    return {"status": "ok", "frames": frames, "files": {"merged": "rawmerge_t.dng"},
            "raw": {"width": W, "height": H, "cfa": 1, "white_level": 1023, "orientation": 6,
                    "min_frame_duration_ns": 33331760, "color_matrix1": CM1, "color_matrix2": CM2,
                    "forward_matrix1": FM1, "forward_matrix2": FM2, "illuminant1": 21, "illuminant2": 17,
                    "has_forward": True},
            "timings_ms": {"capture_ms": 320.0, "shutter_to_saved_ms": 1350.0}}


def meta(scale=1, **kw):
    m = DngMeta(cfa=1, white_level=1023 * scale, black_level=[0.0] * 4, as_shot_neutral=[0.622, 1.0, 0.569],
                color_matrix1=CM1, color_matrix2=CM2, forward_matrix1=FM1, forward_matrix2=FM2, has_forward=True,
                illuminant1=21, illuminant2=17, orientation=6, exposure_s=0.01999, iso=160, make="m", model="x")
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def test_burst_intervals_and_settings():
    rep = report()
    assert judge_burst(rep)["pass"]
    rep["frames"][2]["interval_ms"] = 66.6  # a skipped sensor slot
    assert not judge_burst(rep)["pass"]
    rep = report()
    rep["frames"][1]["iso"] = 200
    assert judge_burst(rep)["frames_with_other_settings"] == [1]


def test_dng_checks(tmp_path):
    pytest.importorskip("rawpy")
    rep = report()
    r = (np.arange(W * H).reshape(H, W) % 1000).astype(np.uint16)
    write_dng(tmp_path / "a.dng", r, meta())
    assert judge_dng(tmp_path / "a.dng", rep, rep["frames"][0])["pass"]
    write_dng(tmp_path / "m.dng", raw_merge([r, r], 4), meta(16))
    assert judge_dng(tmp_path / "m.dng", rep, None)["pass"]
    write_dng(tmp_path / "b.dng", r, meta(black_level=[64.0] * 4))  # negative control: wrong black level
    assert not judge_dng(tmp_path / "b.dng", rep, rep["frames"][0])["checks"]["black_level"]
    write_dng(tmp_path / "c.dng", r, meta(color_matrix2=CM1))  # negative control: wrong matrix
    assert not judge_dng(tmp_path / "c.dng", rep, rep["frames"][0])["checks"]["color_matrices"]
    # LibRaw renders with the D65 matrix: with the illuminants swapped that is matrix 2, and judging the file as if
    # matrix 1 were D65 must fail (negative control of the LibRaw check)
    write_dng(tmp_path / "d.dng", r, meta(illuminant1=17, illuminant2=21))
    swapped = {**rep, "raw": {**rep["raw"], "illuminant1": 17, "illuminant2": 21}}
    assert judge_dng(tmp_path / "d.dng", swapped, rep["frames"][0])["checks"]["libraw_uses_matrix"]
    assert not judge_dng(tmp_path / "d.dng", rep, rep["frames"][0])["checks"]["libraw_uses_matrix"]


def test_read_tags_round_trip(tmp_path):
    write_dng(tmp_path / "a.dng", np.zeros((4, 6), np.uint16), meta())
    t = read_tags((tmp_path / "a.dng").read_bytes())
    assert t[256] == [6] and t[257] == [4] and t[274] == [6] and t[271] == "m"
    assert np.allclose(t[50721], CM1, atol=6e-5) and np.allclose(t[50728], [0.622, 1.0, 0.569])


def test_snr_gain_matches_sqrt_n():
    rng = np.random.default_rng(3)
    scene = rng.uniform(200, 600, (H, W))
    n = 8

    def burst():
        f = [np.clip(np.round(scene + rng.normal(0, 6, scene.shape)), 0, 1023).astype(np.uint16) for _ in range(n)]
        return f[0], raw_merge(f, 4)
    a0, ma = burst()
    b0, mb = burst()
    g = snr_gain(a0, b0, ma, mb, n, (0, 0, W, H))
    assert abs(g["gain_min"] / math.sqrt(n) - 1) < 0.15 and g["pass"]
    g = snr_gain(a0, b0, a0 * 16, b0 * 16, n, (0, 0, W, H))  # negative control: "merges" that average nothing
    assert abs(g["gain_min"] - 1) < 1e-9 and not g["pass"]
