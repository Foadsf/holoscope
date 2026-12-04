"""G-SCALE-2 judge: thin-lens scale curve from >= 3 calibration settings, held-out test, truth-uncertainty rule."""
from __future__ import annotations

import pytest

from holoscope.gates.scale2 import judge


def thin_lens(D: float) -> float:
    """mm per px of an object at 1000 / D mm, f = 3396 px: (1000 / D) / f."""
    return 1000.0 / D / 3396.0


def pts(cal, test, u=0.0005, err=0.0):
    return ([{"focus_d": D, "mm_per_px": thin_lens(D), "mm_per_px_u_rel_k2": u, "role": "calibrate"} for D in cal]
            + [{"focus_d": D, "mm_per_px": thin_lens(D) * (1 + err), "mm_per_px_u_rel_k2": u, "role": "test"}
               for D in test])


def test_true_curve_passes_held_out_setting():
    r = judge(pts([7.0, 8.0, 9.0], [8.5]))
    assert r["verdict"] == "PASS" and r["tests"][0]["rel_error"] == pytest.approx(0.0, abs=1e-9)


def test_wrong_truth_fails():
    # negative control: the held-out truth 1.5 % off its true scale
    r = judge(pts([7.0, 8.0, 9.0], [8.5], err=0.015))
    assert r["verdict"] == "FAIL" and r["tests"][0]["rel_error"] == pytest.approx(-0.015 / 1.015, rel=1e-6)


def test_too_few_settings_or_no_held_out_is_unmeasured():
    assert judge(pts([7.0, 8.0], [8.5]))["verdict"] == "UNMEASURED"
    assert judge(pts([7.0, 8.0, 9.0], [8.0]))["verdict"] == "UNMEASURED"  # a test at a calibration setting


def test_truth_uncertainty_rule_and_card_scale():
    assert judge(pts([7.0, 8.0, 9.0], [8.5], u=0.004))["verdict"] == "UNMEASURED"
    assert judge(pts([7.0, 8.0, 9.0], [8.5]), card_abs=0.0036)["verdict"] == "UNMEASURED"
    assert judge(pts([7.0, 8.0, 9.0], [8.5]), card_abs=0.0036, card_abs_cancels=True)["verdict"] == "PASS"
