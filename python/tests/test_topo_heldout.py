"""The held-out bench rules (docs/evidence/G-TOPO-DFF-1/2026-12-05-heldout/PLAN.md) on synthetic numbers."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
from topo_heldout import focus_range, settle_verdict


def test_focus_range_within_width_and_centred():
    rng = np.random.default_rng(1)
    r = focus_range(rng.uniform(8.0, 9.0, 5000))
    assert r["ok"] and not r["centred"]
    assert r["lo"] <= r["p2_d"] - 0.5 + 1e-9 and r["hi"] >= r["p98_d"] + 0.5 - 0.06
    assert r["slices"] == round((r["hi"] - r["lo"]) / 0.06) + 1 <= 51
    w = focus_range(rng.uniform(6.0, 11.0, 5000))
    assert w["centred"] and w["slices"] == 51 and abs(w["hi"] - w["lo"] - 3.0) < 1e-6
    assert w["lo"] <= w["p50_d"] - 1.5 + 1e-9 < w["lo"] + 0.06
    assert not focus_range(np.full(999, 8.0))["ok"]


def test_settle_verdict():
    t = np.arange(30) * 60.0
    assert settle_verdict(t, np.full(30, 0.2), np.full(30, 0.05))["settled"]
    assert not settle_verdict(t, np.r_[np.zeros(29), 0.31], np.zeros(30))["settled"]
    assert not settle_verdict(t, np.zeros(30), np.r_[np.zeros(29), 0.11])["settled"]
    assert not settle_verdict(t[:28], np.zeros(28), np.zeros(28))["settled"]  # 27 min span


def test_light_vs_baseline():
    pytest.importorskip("cv2")
    from topo_dff_cause import light_vs_baseline

    rng = np.random.default_rng(2)

    def stack(shift: float, n: int = 20000):
        c = rng.uniform(0.2, 1.4, n) + shift
        return c, rng.uniform(size=n) < np.clip(c - 0.6, 0, 1)  # share rises with contrast

    base = [stack(0.0), stack(0.0)]
    r = light_vs_baseline(base, [stack(0.2), stack(0.2)])
    assert r["median_contrast_above_baseline_both"] and abs(r["share"] - r["predicted_share"]) < 0.05
    assert r["verdict"] == "link holds"
    c, _ = stack(0.2)
    flat = (c, rng.uniform(size=c.size) < r["baseline_share"])  # contrast up, share unchanged
    assert light_vs_baseline(base, [flat, flat])["verdict"] == "link fails"
