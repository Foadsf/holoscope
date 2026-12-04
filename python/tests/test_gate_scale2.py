"""G-SCALE-2 judge: thin-lens scale curve from >= 3 calibration settings, held-out test, truth-uncertainty rule."""
from __future__ import annotations

import pytest

from holoscope.gates.scale2 import judge


def thin_lens(D: float) -> float:
    """mm per px of an object at 1000 / D mm, f = 3396 px: (1000 / D) / f."""
    return 1000.0 / D / 3396.0


def pts(cal, test, u=0.0005, err=0.0, cal_scale=1.0, test_scale=1.0, art="card-A", test_art=None):
    """Truth as a card would give it: a card printed ``scale`` times too large reads as ``1 / scale`` times the true
    mm per px, because its marked millimetres are longer than real ones."""
    return ([{"focus_d": D, "mm_per_px": thin_lens(D) / cal_scale, "mm_per_px_u_rel_k2": u, "role": "calibrate",
              "artefact": art} for D in cal]
            + [{"focus_d": D, "mm_per_px": thin_lens(D) * (1 + err) / test_scale, "mm_per_px_u_rel_k2": u,
                "role": "test", "artefact": test_art or art} for D in test])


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
    r = judge(pts([7.0, 8.0, 9.0], [8.5]), card_abs=0.0036, card_abs_cancels=True)
    assert r["verdict"] == "PASS" and r["tests"][0]["absolute_bound_k2"] == 0.0036 and "relative" in r["scope"]


def test_global_card_scale_cancels_only_when_it_is_on_both_sides():
    # +2 % on the card's scale for every truth point: the relative prediction error is unchanged
    base = judge(pts([7.0, 8.0, 9.0], [8.5]), card_abs=0.0036, card_abs_cancels=True)
    both = judge(pts([7.0, 8.0, 9.0], [8.5], cal_scale=1.02, test_scale=1.02), card_abs=0.0036,
                 card_abs_cancels=True)
    assert both["verdict"] == base["verdict"] == "PASS"
    assert both["tests"][0]["rel_error"] == pytest.approx(base["tests"][0]["rel_error"], abs=1e-12)
    # negative controls: the same +2 % on one side only does not cancel and fails
    for one in (dict(test_scale=1.02), dict(cal_scale=1.02)):
        r = judge(pts([7.0, 8.0, 9.0], [8.5], **one), card_abs=0.0036, card_abs_cancels=True)
        assert r["verdict"] == "FAIL" and abs(r["tests"][0]["rel_error"]) == pytest.approx(0.02, rel=0.02)


def test_cancelling_is_refused_across_artefacts_and_local_errors_stay():
    with pytest.raises(ValueError, match="one named artefact"):
        judge(pts([7.0, 8.0, 9.0], [8.5], test_art="card-B"), card_abs=0.0036, card_abs_cancels=True)
    with pytest.raises(ValueError):
        judge(pts([7.0, 8.0, 9.0], [8.5], art=""), card_abs=0.0036, card_abs_cancels=True)
    # two artefacts without the flag are allowed: the absolute term then stays in the budget
    assert judge(pts([7.0, 8.0, 9.0], [8.5], test_art="card-B"), card_abs=0.0015)["verdict"] == "PASS"
    # the card's local print error is not cancelled by the flag
    r = judge(pts([7.0, 8.0, 9.0], [8.5]), card_abs=0.0036, card_abs_cancels=True, card_rel=0.004)
    assert r["verdict"] == "UNMEASURED"
