"""Classical multi-frame super-resolution (core raw_sr.hpp) through the ctypes binding, and the G-SR measurements."""
from __future__ import annotations

import math
import os

import numpy as np
import pytest

from holoscope.gates import sr as S
from holoscope.gates.sfr import esfr

try:
    from holoscope import rawnative
    rawnative.lib()
    HAVE_NATIVE = True
except Exception:  # noqa: BLE001 - any load failure means "no native library here"
    HAVE_NATIVE = False

needs_native = pytest.mark.skipif(not HAVE_NATIVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                  reason="holoscope native library not built")


def small_sim(seed: int) -> S.Sim:
    return S.Sim(w=320, h=256, seed=seed, oversample=2)


@needs_native
def test_moving_burst_gains_and_registers() -> None:
    sim = small_sim(3)
    motions = [S.Motion(), S.Motion(1.3, -0.7), S.Motion(-0.6, 1.4), S.Motion(2.2, 0.3), S.Motion(-1.8, -2.4),
               S.Motion(0.5, 2.1)]
    frames = sim.burst(S.edge_scene(sim.w, sim.h), motions, S.Texture(sim.w, sim.h, seed=3))
    sr, base, st = S.run_sr(sim, frames, S.NOISE_CAM0)
    assert sr.shape == (2 * sim.h, 2 * sim.w, 3) and base.shape == sr.shape
    assert st["verdict"] == "gain"
    assert S.registration_error(st, motions, sim) < 0.1
    assert all(f["mean_weight"] > 0.8 for f in st["frames"])


@needs_native
def test_still_burst_is_labelled_no_gain() -> None:
    sim = small_sim(4)
    frames = sim.burst(S.edge_scene(sim.w, sim.h), [S.Motion()] * 6, S.Texture(sim.w, sim.h, seed=4))
    _, _, st = S.run_sr(sim, frames, S.NOISE_CAM0)
    assert st["verdict"] == "no_gain"


@needs_native
def test_png_render(tmp_path) -> None:
    sim = small_sim(5)
    frames = sim.burst(S.edge_scene(sim.w, sim.h), [S.Motion(), S.Motion(0.5, 0.5)], S.Texture(sim.w, sim.h, seed=5))
    with rawnative.Burst(sim.w, sim.h, sim.white) as b:
        for f in frames:
            b.add(f, (sim.black,) * 4, sim.exposure_s, sim.iso)
        b.super_res([0, 1], 0, sim.cfa, None)
        g = b.super_res_png(str(tmp_path / "sr.png"), str(tmp_path / "one.png"), (2.0, 1.0, 1.5),
                            (1, 0, 0, 0, 1, 0, 0, 0, 1), text='{"mode": "super_res"}')
    assert g > 0
    for n in ("sr.png", "one.png"):
        data = (tmp_path / n).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and b"super_res" in data


def test_esfr_shared_line_matches_own_fit() -> None:
    """A line passed in reproduces the image's own result; esfr without it is unchanged."""
    sim = S.Sim(w=128, h=128, oversample=4, noise=(0.0, 0.0, 0.0))
    v = S.edge_scene(sim.w, sim.h, angle_deg=5.0)
    ys, xs = np.mgrid[0:128, 0:128].astype(float)
    img = v(xs, ys, 0.6)[1]
    own = esfr(img)
    again = esfr(img, line=own["line"])
    assert math.isclose(own["mtf50"], again["mtf50"], rel_tol=1e-12)


def test_dominant_frequency_finds_bars() -> None:
    """Bars of a known frequency on a 2x grid are found at that frequency in cycles per raw pixel."""
    h = w = 256
    ys, xs = np.mgrid[0:h, 0:w].astype(float)
    f_raw = 0.3125  # cycles per raw pixel = 0.15625 per output pixel
    g = 0.5 + 0.3 * np.cos(2 * math.pi * (f_raw / 2) * xs)
    img = np.stack([g, g, g], axis=-1)
    r = S.dominant_frequency(img, (0, h, 0, w))
    assert abs(r["f_cy_raw_px"] - f_raw) < 0.01 and r["peak_ratio"] > 10
