"""G-NN-USE-1: learned output is refused as a measurement input without that model's own passing gate evidence."""
from __future__ import annotations

import json

import numpy as np
import pytest

from holoscope.nn.pipeline import Learned
from holoscope.nn.use import LearnedOutputNotMeasurable, require_measurable


def test_classical_output_is_measurable(tmp_path):
    require_measurable(np.zeros((4, 4)), "G-MEAS-1", tmp_path)


def test_learned_output_is_refused_without_evidence(tmp_path):
    img = Learned(np.zeros((4, 4)), "hs_sr_v1.hsnn", "ab" * 32)
    with pytest.raises(LearnedOutputNotMeasurable):
        require_measurable(img, "G-MEAS-1", tmp_path)


def test_learned_output_needs_its_own_passing_result(tmp_path):
    img = Learned(np.zeros((4, 4)), "hs_sr_v1.hsnn", "ab" * 32)
    d = tmp_path / "G-MEAS-1" / "2026-12-04-x"
    d.mkdir(parents=True)
    (d / "result.json").write_text(json.dumps({"pass": True, "nn_model_sha256": "cd" * 32}))
    with pytest.raises(LearnedOutputNotMeasurable):  # another model's pass does not count
        require_measurable(img, "G-MEAS-1", tmp_path)
    (d / "result.json").write_text(json.dumps({"pass": False, "nn_model_sha256": "ab" * 32}))
    with pytest.raises(LearnedOutputNotMeasurable):  # a failing result does not count
        require_measurable(img, "G-MEAS-1", tmp_path)
    (d / "result.json").write_text(json.dumps({"pass": True, "nn_model_sha256": "ab" * 32}))
    require_measurable(img, "G-MEAS-1", tmp_path)
