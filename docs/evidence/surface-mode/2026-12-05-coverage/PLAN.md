# Surface coverage: target and predictions (committed before the phone run)

Surface mode found a depth in 5.1 % and 9.7 % of cells on the current bench scene (runs 473b263 and bdbaa24, `../2026-12-05-phone/`). This change raises coverage on the same scene without moving anything. The phone, the bench and the scene stay as they are; nothing about them is changed for the run.

## What changed

- **Range from the scene.** The focus search now scores a 4 × 4 grid of tiles at each of its 21 steps. Each tile's peak says where that part of the scene is sharp. The stack spans the nearest to the farthest tile peak plus 1 D on each side, at least 3 D and at most 5 D (centred on the median tile peak when wider), in 0.125 D steps. Before, it was a fixed ±1.5 D around the search's single peak in 25 slices.
- **Depth-from-focus geometry for Surface only.** Focus box radius 24 px (was 6), centroid over ±8 slices (was 4, from the depth of field), fit threshold 1/2 (was 1/3). Stack mode keeps the defaults.
- **Hole fill, shown as filled.** A cell without a depth that has at least 8 measured cells in its 5 × 5 neighbourhood gets their median weighted by 1/σ². Filled cells are drawn dimmed, named on the map, kept out of the colour limits and of Ra/Rq, and counted apart (`filled_cells`, `shown_fraction`). They are not measurements.
- **Not done: the torch.** The scene is lit as it is; switching the torch on would change the scene's light between the before and after runs, so a coverage change could not be told apart from a lighting change.

## How the parameters were chosen

On training data only: the old bench's pair tdffc/tdffd, every 2nd slice (0.12 D, 26 slices, as the app takes them), thin-lens breathing scale. Grid: stride {4, 8, 16} × box radius {6, 12, 24} × half-window {4, 6, 8} × threshold {1/3, 1/2}; results in `sweep_tdffc_tdffd.json`. At the app's old settings each stack had 7 % valid cells, 2 % valid in both, and an RMS depth difference of 0.66 D over the cells valid in both. At the chosen settings: 23 %, 18 % and 0.08 D. Stride made no difference to these numbers, so it stays 4. The best values sit at the edge of the sweep; it was not extended. No post-move data was used to choose anything.

## Target

Measured coverage (`surface.valid_fraction` in the report) of at least **15 %** in each after run. Below 15 % in either run is a FAIL and is reported as one.

## Predictions

- **P1 (the target):** measured coverage at least 15 % in each run; my point estimate is 20 % (the training gain of about 3× on the before runs' mean of 7.4 %).
- **P2:** the fill adds at least 2 points: `shown_fraction` ≥ `valid_fraction` + 0.02.
- **P3:** at least 4 of the 16 tiles have a search peak, and the stack spans 3 to 5 D in 25 to 41 slices.
- **P4:** capture (search excluded) takes at most 90 s (before: 39 s for 25 slices).
- **P5 (look):** the map reads as patches rather than scattered points. Measured as the share of measured cells with at least 4 measured cells among their 8 neighbours, from the saved `.bin`; predicted higher than in the before runs.

## Addendum: the coverage line (committed before its phone run)

The result screen's sparse line now gives the measured and filled shares apart, as "Sparse: X % measured, Y % filled (...)". Predictions for one run on the same scene:

- **P6:** X equals the report's `valid_fraction` × 100 and Y its `filled_cells` / cells × 100, both to one decimal.
- **P7:** X ≥ 15 (the target above) and Y ≥ 2.

## Run

Two after runs back to back in one phone hold, nothing touched between them, with the same screenshots as before (mode, running, result, region, gallery, gallery open). Both runs are judged against the target. The before and after maps and numbers go side by side in `README.md`.
