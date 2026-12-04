# G-TOPO-DFF-1, second round of checks: results

The checks and criteria were fixed in `PLAN2.md` and committed (8e36299), together with G-TOPO-DFF-1b, before anything was computed. Analysed with `python/tools/topo_dff_cause.py --round2` (`cause2.json`). The DFF-1 FAIL stays on record. The single-peak cells' common offset of −0.028 D, opposite in sign to the breathing offset, is still unexplained and was not fitted away.

| Check | Criterion met? | Finding |
|---|---|---|
| 1. Direct registration of every slice to the reference | **No (null)** | Single-peak RMS 0.690 mm, the same as with the chained registration (0.690 mm); the limit is 0.49 mm |
| 2. Empirical σ, cross-validated | **Yes, both models** | Test-half normalised SD 0.93 and 1.08 (model A), 0.94 and 1.07 (model B); band 0.5 to 2.0 |

## 1. Direct registration

Every slice registered straight to the reference, with no fallback to the chain. The lowest ECC correlation was 0.998 (a) and 0.998 (b).

- **The transforms barely move.** Direct and chained translations differ by 0.052 px RMS (at most 0.165 px) in stack a, and 0.048 px RMS (at most 0.076 px) in stack b. Their scales differ by 1.6e-4 RMS.
- **Depth does not change.** With the direct transforms the single-peak cells (4826, 42 % of the 11 480 valid in both stacks) give RMS Δz 0.690 mm, median |Δz| 0.471 mm, no jumps over 0.5 D, and normalised SD 3.79. Over all valid cells the RMS is 9.07 mm, with 21 % jumps.
- **Control.** The same code with the chained transforms reproduces the first round's depth maps exactly (identical arrays) and its single-peak RMS (0.690 mm). The null is not an artefact of a rebuilt library.
- **Reading.** The chain already followed each slice's lateral motion to within about 0.05 px. The slice-to-slice landing jitter seen in round 1 is therefore not a registration error that blurs cells. Whatever it is, it acts through focus, not through misregistration.

## 2. Empirical σ

The data are the first-round depths over single-peak cells, split by a checkerboard of 32 × 32-cell blocks. Each model is fitted on one half and tested on the other.

| Model | Fold 1: fitted / test SD | Fold 2: fitted / test SD | Test SD over all valid cells (multi-peak included) | Over all single-peak cells |
|---|---|---|---|---|
| A: σ = k · σ_fit | k = 3.96 / **0.93** | k = 3.68 / **1.08** | 1.47 and 1.69 | **k = 3.80** |
| B: constant σ_d | s = 0.0285 D / **0.94** | s = 0.0268 D / **1.07** | 1.76 and 1.98 | s = 0.0277 D (σ_d = 0.0196 D per stack) |

- **Both models calibrate on cells they were not fitted on.** The pipeline's curve-fit σ is too small by a factor of about 3.8 on single-peak curves, and the factor is stable across the two halves (3.7–4.0).
- **The robust SD over all valid cells hides the jumps.** It is 1.5–2.0, but it reflects the multi-peak cells' central spread, not their jumps. So the multi-peak cells still need the AMBIGUOUS handling of G-TOPO-DFF-1b.
- **Frozen for G-TOPO-DFF-1b (c):** model A with **k = 3.80**, fitted on all single-peak cells of this pair. It is fixed before the fresh pair is taken.

## G-TOPO-DFF-1b on this pair (information only; the clause is scored on the fresh pair)

| Clause | This pair |
|---|---|
| (a) coverage ≥ 30 % | 42 % |
| (b) RMS ≤ 0.49 mm | 0.69 mm (would fail) |
| (c) normalised SD with k = 3.80 in 0.5–2.0 | ≈ 1.0 (circular here: k was fitted on these cells) |

Part (b) is the open problem: the single-peak cells disagree by 0.028 D robust SD (0.69 mm RMS). Neither registration (check 1), illumination, nor geometry (round 1) explains it. What remains is the lens landing, both the 0.018 D offset between stacks and the 0.023 D RMS per-slice differences, together with focus-measure noise. A fresh pair will show whether 0.69 mm repeats.
