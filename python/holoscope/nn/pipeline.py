"""The learned-enhancement pipelines: classical baseline first, then the integer model on its output.

denoise(): RGGB burst -> merge_raw -> [merged, predicted sigma] -> denoiser -> denoised mosaic.
super_resolve(): RGGB burst -> kr_sr (2x RGB) -> refinement model -> refined 2x RGB.
Both return the baseline and the learned output in DN, so every gate compares them on the same data. The model runs
in the core (C ABI) when the library is available, else in the bit-identical numpy twin. Learned outputs carry the
model's sha256 (G-NN-USE-1): a measurement must not take them unless that model passed its gate.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import baselines, engine, hsnn, simraw

IN_SCALE_DN = 16.0  # int16 = DN * 16 (training/train.py)


@dataclass
class Learned:
    image: np.ndarray       # DN
    nn_model: str
    nn_model_sha256: str
    learned: bool = True    # never a measurement input unless the model passed that measurement gate


MODELS_DIR = Path(__file__).with_name("models")


def _is_shipped(path: Path) -> bool:
    """True when `path` is one of the shipped models: its (unresolved) parent is MODELS_DIR. Comparing resolved
    parents gets both directions wrong: a shipped model reached through a symlink out of the directory escapes,
    and an unrelated file symlinked into it is caught. abspath() normalises `.`/`..` without resolving symlinks."""
    return Path(os.path.abspath(path)).parent == MODELS_DIR


class ProvenanceError(ValueError):
    """A model file disagrees with its provenance record (G-NN-PROV-1)."""


class Model:
    """An HSNN model file. A file in MODELS_DIR (a shipped model) must have its provenance record next to it, and a
    record present anywhere must carry the file's sha256; otherwise loading fails (G-NN-PROV-1)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        self.sha256 = hashlib.sha256(self.data).hexdigest()
        rec_path = self.path.with_suffix(".json")
        self.provenance: dict | None = None
        if rec_path.exists():
            self.provenance = json.loads(rec_path.read_text(encoding="utf-8"))
            if not isinstance(self.provenance, dict):
                raise ProvenanceError(f"{self.path.name}: its provenance record is not a JSON object")
            if self.provenance.get("sha256") != self.sha256:
                raise ProvenanceError(f"{self.path.name}: sha256 {self.sha256} does not match its provenance record")
        elif _is_shipped(self.path):
            raise ProvenanceError(f"{self.path.name}: shipped model without a provenance record")
        self.model = hsnn.parse(self.data)
        self._native = None
        try:
            from . import native_nn
            self._native = native_nn.NativeModel(self.data)
        except Exception:  # noqa: BLE001
            self._native = None

    @property
    def backend(self) -> str:
        return "native core" if self._native else "numpy twin"

    def run_dn(self, x_dn: np.ndarray) -> np.ndarray:
        xi = np.clip(np.round(x_dn * IN_SCALE_DN), -32768, 32767).astype(np.int16)
        y = self._native.run(xi) if self._native else engine.run(self.model, xi)
        return y.astype(np.float64) / IN_SCALE_DN


def denoise(model: Model, frames: np.ndarray, noise: simraw.Noise, shifts: np.ndarray | None = None
            ) -> tuple[np.ndarray, Learned]:
    merged, neff = baselines.merge_raw(frames, noise, shifts)
    sig = baselines.merged_sigma(merged, neff, noise)
    x = np.concatenate([simraw.pack(merged), simraw.pack(sig)])
    y = simraw.unpack(model.run_dn(x))
    return merged, Learned(y, model.path.name, model.sha256)


def super_resolve(model: Model, frames: np.ndarray, shifts: np.ndarray | None = None
                  ) -> tuple[np.ndarray, Learned]:
    base = baselines.kr_sr(frames, shifts)
    return base, Learned(model.run_dn(base), model.path.name, model.sha256)
