"""Shipped models: provenance (G-NN-PROV-1) and the twin/native agreement (G-NN-DET-2) on the real files."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from holoscope.nn import engine, hsnn, pipeline

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = sorted(pipeline.MODELS_DIR.glob("*.hsnn"))


def test_two_models_ship():
    assert [p.name for p in SHIPPED] == ["hs_denoise_v1.hsnn", "hs_sr_v1.hsnn"]


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_provenance_record_is_complete(path):
    m = pipeline.Model(path)  # checks the sha256
    rec = m.provenance
    assert rec is not None and rec["model"] == path.name
    assert len(rec["training_code_commit"]) == 40 and rec["seed"] == 20261204
    datasets = (ROOT / "training" / "DATASETS.md").read_text(encoding="utf-8")
    for d in rec["datasets"]:
        assert d["name"] in datasets and "Apache-2.0" in d["licence"]
    assert path.stem in datasets
    assert (ROOT / "training" / "runs" / "2026-12-04-colab-c3" / "driver.out").exists()


def test_tampered_model_is_refused(tmp_path):
    src = SHIPPED[0]
    dst = tmp_path / src.name
    data = bytearray(src.read_bytes())
    data[-5] ^= 1  # flips a weight byte; also breaks the CRC, but the sha check comes first
    dst.write_bytes(bytes(data))
    shutil.copyfile(src.with_suffix(".json"), dst.with_suffix(".json"))
    with pytest.raises(pipeline.ProvenanceError):
        pipeline.Model(dst)


def test_shipped_model_without_record_is_refused(tmp_path, monkeypatch):
    dst = tmp_path / "x.hsnn"
    shutil.copyfile(SHIPPED[0], dst)
    monkeypatch.setattr(pipeline, "MODELS_DIR", tmp_path)
    with pytest.raises(pipeline.ProvenanceError):
        pipeline.Model(dst)


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_twin_equals_native_on_shipped_model(path):
    m = pipeline.Model(path)
    if m.backend != "native core":
        pytest.skip("native core not built")
    rng = np.random.default_rng(3)
    x = rng.integers(-3000, 12000, (m.model.in_channels, 37, 53), dtype=np.int64).astype(np.int16)
    assert np.array_equal(engine.run(m.model, x), m._native.run(x))


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_shipped_model_metrics_match_file(path):
    rec = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    met = rec["metrics"]
    assert met["sha256"] == rec["sha256"]
    model = hsnn.parse(path.read_bytes())
    assert model.radius() == met["radius"]
