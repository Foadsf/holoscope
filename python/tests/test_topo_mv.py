"""Multi-view at micro scale (G-TOPO-TWIN-2, twin only): the core's ported plane sweep with exact poses, the ported
pose stage end to end on a rendered handheld burst, and a negative control (a wrong baseline must fail the gate)."""
import os
import warnings

import numpy as np
import pytest

from holoscope.topo import mv

try:
    from holoscope import native

    native.lib()
    HAVE_NATIVE = True
except Exception:  # noqa: BLE001
    HAVE_NATIVE = False

needs_native = pytest.mark.skipif(not HAVE_NATIVE and os.environ.get("HOLOSCOPE_REQUIRE_NATIVE") != "1",
                                  reason="native library not built")


def test_look_at_is_a_rotation():
    R = mv.look_at(np.array([0.01, 0.003, 0.1]), np.zeros(3))
    assert np.allclose(R @ R.T, np.eye(3)) and np.isclose(np.linalg.det(R), 1.0)
    assert np.allclose(R[:, 2], -np.array([0.01, 0.003, 0.1]) / np.linalg.norm([0.01, 0.003, 0.1]))


@needs_native
def test_exact_poses_recover_both_steps():
    r = mv.twin_mv(seed=0, rot_noise_deg=0.0, pos_noise_m=0.0)
    assert r["source"] == "twin"
    for s in r["steps"]:
        assert s["evaluable"] and s["pass"], s


@needs_native
def test_negative_control_wrong_baseline_fails():
    """Poses scaled by 0.8 (a 20 % baseline error) must fail the 0.5 mm step."""
    orig = mv.mv_depth

    def scaled(views, ref, srcs, *a, **k):
        c = views[ref].C
        return orig([mv.View(v.image, v.K, v.R, c + 0.8 * (v.C - c)) for v in views], ref, srcs, *a, **k)

    mv.mv_depth = scaled
    try:
        r = mv.twin_mv(seed=0, rot_noise_deg=0.0, pos_noise_m=0.0)
    finally:
        mv.mv_depth = orig
    assert not r["pass"]


@needs_native
def test_g_topo_twin_2_burst_end_to_end():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = mv.twin_mv_burst(seed=1)
    assert r["pose"]["rms_px"] < 0.2 and r["pose"]["tracks"] > 100
    assert r["pass"], r["steps"]
