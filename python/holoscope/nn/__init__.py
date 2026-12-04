"""Learned image enhancement: deterministic integer CNN inference (numpy twin of the core engine), model files,
classical baselines and gate tools. Gates: docs/gates/NN.md. Learned output is never a measurement input unless the
model passed that measurement gate itself (G-NN-USE-1)."""
from . import engine, hsnn  # noqa: F401
