# Training data and licences

Gate G-NN-PROV-1 ([docs/gates/NN.md](../docs/gates/NN.md)) requires every dataset used to train a shipped model to be listed here with its source and licence. A dataset whose licence does not allow use in an Apache-2.0 project is not used.

| Dataset | Source | Licence | Used by |
|---|---|---|---|
| simraw procedural scenes: dead-leaves textures, card-like line widths (0.01–0.50 mm), reticle ticks, gratings (2–80 lp/mm), slanted edges, rendered through the camera-0 optics model with Poisson-Gaussian noise and sub-pixel burst motion | generated at training time by [`python/holoscope/nn/simraw.py`](../python/holoscope/nn/simraw.py) from fixed seeds | Apache-2.0 (this repository's code; no external data) | `hs_denoise_v1`, `hs_sr_v1` |

No public image dataset is used so far. One added later gets a row here only after its licence has been checked on its source page.

The noise model is a placeholder range (shot gain 0.05–2.0 DN per electron, read variance 0.5–30 DN²) until hs-capture's calibrated model for camera 0 lands; the models take the predicted noise as an input, so the calibrated model is used at inference without retraining.
