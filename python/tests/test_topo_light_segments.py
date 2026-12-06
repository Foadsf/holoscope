"""TWIN-4 part (3) per segment: the evaluator's segmentation (python/tools/topo_light_eval.py)."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
from topo_light_eval import segments  # noqa: E402

Z0, F, B = 0.100, 3071.4, 0.008


def _scene():
    scope = np.zeros((160, 300), bool)
    scope[50, 10:260] = True  # 250 px: two segments of 125 px
    scope[100, 10:60] = True  # 50 px: shorter than a segment, not scored
    return scope


def test_segments_cut_the_truth_and_score_each_median():
    scope = _scene()
    xs = np.arange(10, 260)
    ys = np.full(len(xs), 51)  # one pixel off the edge, as starts lie
    tru = np.full(len(xs), 0.2e-3)
    est = np.where(xs < 135, 0.21e-3, 0.7e-3)  # the second segment's heights are 0.5 mm off
    xs = np.r_[xs, 20, 30]
    ys = np.r_[ys, 101, 120]  # one start on the short piece, one far from any edge
    est, tru = np.r_[est, 0.2e-3, 0.2e-3], np.r_[tru, 0.2e-3, 0.2e-3]
    r = segments(scope, ys, xs, est, tru, Z0, F, B)
    assert r["n_segments"] == 2 and r["n_pass"] == 1 and not r["pass"]
    a, b = r["segments"]
    assert a["starts"] == 125 and b["starts"] == 125 and r["starts_unassigned"] == 2
    assert a["pass"] and abs(a["diff_mm"] - 0.01) < 1e-9
    assert not b["pass"] and abs(b["diff_mm"] - 0.5) < 1e-9


def test_a_segment_with_too_few_starts_has_no_height_and_fails():
    scope = _scene()
    xs = np.r_[np.arange(10, 135), np.arange(140, 145)]  # 5 starts on the second segment
    ys = np.full(len(xs), 50)
    h = np.full(len(xs), 0.2e-3)
    r = segments(scope, ys, xs, h, h, Z0, F, B)
    a, b = r["segments"]
    assert a["pass"] and b["starts"] == 5 and "height_mm" not in b and not b["pass"] and not r["pass"]


def test_segment_part_fails_with_no_source_scored():
    """Issue #102: all() of no sources was True, so a render where no source had a start passed part (3)."""
    from topo_light_twin4 import segments_pass
    assert segments_pass({}) is False
    assert segments_pass({"flash": {"pass": True}}) is True
    assert segments_pass({"flash": {"pass": True}, "hr_red": {"pass": False}}) is False
