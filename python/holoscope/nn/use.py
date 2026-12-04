"""G-NN-USE-1: learned output is never a measurement input unless that model passed the measurement gate itself.

Measurement tools call require_measurable(image, gate) on their input. Plain arrays (classical pipeline) pass.
A pipeline.Learned output passes only if docs/evidence/<gate>/*/result.json holds a passing result whose
nn_model_sha256 is that model's.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_EVIDENCE = Path(__file__).resolve().parents[3] / "docs" / "evidence"


class LearnedOutputNotMeasurable(ValueError):
    pass


def require_measurable(image: object, gate: str, evidence_root: str | Path | None = None) -> None:
    if not getattr(image, "learned", False):
        return
    sha = getattr(image, "nn_model_sha256", "")
    root = Path(evidence_root) if evidence_root else DEFAULT_EVIDENCE
    for f in sorted((root / gate).glob("*/result.json")):
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if r.get("pass") is True and sha and r.get("nn_model_sha256") == sha:
            return
    raise LearnedOutputNotMeasurable(
        f"{getattr(image, 'nn_model', 'a learned model')} has no passing {gate} evidence; its output cannot be "
        f"measured (G-NN-USE-1)")
