"""Issue #103: edge cases in shake, topo.rough, gates.live, gates.sr, flash, calib and rawnative."""
import inspect
import math
import warnings

import numpy as np
import pytest

from holoscope import calib, rawnative, shake
from holoscope.gates import live
from holoscope.topo import rough


def test_gyro_csv_with_one_sample(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("t_ns,wx,wy,wz\n1000,0.1,0.2,0.3\n")
    g = shake.Gyro.read_csv(p)
    assert g.t.tolist() == [1000] and g.w.shape == (1, 3)


def test_path_window_starting_on_the_first_sample():
    t = np.arange(101, dtype=np.int64) * 2_000_000
    w = np.zeros((101, 3))
    w[:, 0] = 0.1
    b = shake.path(shake.Gyro(t, w), 0, 10_000_000, 3000, 90)  # ShakeModelTest has the same case
    assert b is not None and b.extent_px == pytest.approx(3.0, abs=1e-3)


def test_estimate_offset_ignores_a_band_with_no_sharpness(monkeypatch):
    """A band whose sharpness is 0 in every frame gave 0/0 in the loss, and the NaN made every offset's r NaN."""
    rng = np.random.default_rng(0)
    n, bands = 12, 8
    S = rng.uniform(1, 2, (n, bands))
    S[:, 3] = 0.0
    monkeypatch.setattr(shake, "band_sharpness", lambda im, b: im)
    t = np.arange(0, 2_000_000_000, 2_000_000, dtype=np.int64)
    w = np.zeros((len(t), 3))
    w[:, 0] = 0.05 * np.sin(t * 2e-8)
    ft = [shake.FrameTiming(t_ns=100_000_000 + k * 100_000_000, exposure_ns=10_000_000, skew_ns=20_000_000,
                            rows_full=3000, row0=0, rows=3000) for k in range(n)]
    r = shake.estimate_offset(list(S), ft, shake.Gyro(t, w), 3000.0)
    assert "error" not in r and math.isfinite(r["r"])


def test_spearman_ties_and_constants():
    assert math.isnan(rough.spearman(np.ones(4), np.array([1.0, 2.0, 3.0, 4.0])))
    assert rough.spearman(np.array([1.0, 2.0, 2.0, 3.0]), np.array([1.0, 2.0, 2.0, 3.0])) == pytest.approx(1.0)


def test_lobe_width_of_a_flat_curve_is_nan_without_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        peak, width = rough.lobe_width(np.linspace(0, 10, 10), np.ones(10))
    assert math.isnan(width)


def _rows(n=5, step=33_000_000, present_step=33_000_000):
    return [{"sensor_ns": 1_000_000 + k * step, "draw_ns": 2_000_000 + k * step, "swap_ns": 3_000_000 + k * step,
             "present_ns": 4_000_000 + k * present_step, "composition_ns": 0} for k in range(n)]


def test_live_judge_with_repeated_timestamps_fails_instead_of_raising():
    for rows in (_rows(present_step=0), _rows(step=0, present_step=0)):
        res = live.judge(rows)
        assert res["G-LIVE-1"]["verdict"] == "FAIL"


def test_live_judge_unchanged_on_normal_rows():
    res = live.judge(_rows(n=10))
    assert res["stream_fps"] == pytest.approx(1000 / 33)


def test_geometry_shift_reads_the_white_level():
    src = inspect.getsource(__import__("holoscope.gates.sr", fromlist=["x"]).geometry_shift)
    assert "1023" not in src.replace("1023 on a 10-bit", "")


def test_axis_difference_wraps_at_90_degrees():
    assert calib._axis_diff_deg(-89.5, 89.5) == pytest.approx(1.0)
    assert calib._axis_diff_deg(10.0, 13.0) == pytest.approx(3.0)
    assert calib._axis_diff_deg(0.0, 90.0) == pytest.approx(90.0)


def test_burst_ptc_raises_on_a_bad_index():
    try:
        b = rawnative.Burst(16, 16, 1023)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"native library: {e}")
    try:
        with pytest.raises(RuntimeError):
            b.ptc(99, 99, 8)
    finally:
        b.close()


def test_ambient_residual_refuses_an_led_only_image_with_no_led(monkeypatch):
    """flash.ambient_residual divided each image's unlit mean by its own lit mean: a misfired frame with a slightly
    negative lit mean gave a negative residual, which passed G-LED-2."""
    from holoscope import flash
    from holoscope.gates import led
    good = np.zeros((40, 40))
    good[10:30, 10:30] = 100.0
    fos = {1: good, 3: np.full((40, 40), -1.0)}
    monkeypatch.setattr(flash, "images", lambda cap: [np.zeros((40, 40))] * 5)
    monkeypatch.setattr(flash, "requested_mask", lambda cap: np.array([0, 1, 0, 1, 0], bool))
    monkeypatch.setattr(flash, "flash_pairs", lambda req: [(1, 0, 2), (3, 2, 4)])
    monkeypatch.setattr(flash, "central_roi", lambda shape, roi: (slice(None), slice(None)))
    monkeypatch.setattr(flash, "flash_only", lambda cap, imgs, i, a, b: fos[i])
    r = led.g_led_2(None)
    assert r["pass"] is False and "error" in r
