# Surface coverage: before and after on the same scene

Two after runs on 2026-12-05 at 13:14 and 13:16, back to back in one phone hold (`run.txt`), with nothing moved or touched. The phone, bench and scene are the same as in the before runs (`../2026-12-05-phone/`, 12:30 and 12:49). The target and predictions in `PLAN.md` were committed and pushed (ea19d04) before this run.

## Result: target met, all five predictions hold

| | before 473b263 | before bdbaa24 | after run 1 | after run 2 |
|---|---|---|---|---|
| measured coverage (`valid_fraction`) | 5.1 % | 9.7 % | **17.7 %** | **17.0 %** |
| shown coverage (measured + filled) | 5.1 % | 9.7 % | 21.4 % | 20.3 % |
| patch share (P5) | 0.27 | 0.31 | 0.91 | 0.92 |
| stack | 2.04–5.04 D, 25 slices | 2.09–5.09 D, 25 slices | 0.78–5.51 D, 39 slices | 0.97–5.23 D, 35 slices |
| tiles with a search peak | not recorded | not recorded | 16 of 16 | 16 of 16 |
| capture | not in report | 39 s | 69 s | 62 s |
| colour limits (2–98 %) | −148 to +104 mm | −146 to +96 mm | −304 to +256 mm | −252 to +226 mm |

- **P1, target ≥ 15 % measured in each run:** PASS, 17.7 % and 17.0 %. My point estimate was 20 %; both runs came in under it.
- **P2, fill adds ≥ 2 points:** PASS, +3.7 and +3.3 points.
- **P3, ≥ 4 tiles with a peak, span 3–5 D in 25–41 slices:** PASS. All 16 tiles had a peak, the span was 4.7 and 4.3 D, and the stacks had 39 and 35 slices.
- **P4, capture ≤ 90 s:** PASS, 69 s and 62 s.
- **P5, patches rather than points:** PASS. This is the share of measured cells with at least 4 measured cells among their 8 neighbours (`look.py` on the saved `.bin`). It rose from 0.27–0.31 to 0.91–0.92. Part of this rise follows from the method itself: a 49-px focus box makes neighbouring 4-px cells share most of their pixels.

## The map's look

`compare_run1.png` and `compare_run2.png` put the before and after result screens side by side. Before, the map was speckle spread over the whole frame. After, the printed target (its frame, letter and ring), the ruler on the left and a straight edge on the right appear as contiguous regions. The paper target, which is flat, comes out as one colour. The interior of the white paper and the plain desk have no depth.

`after-run1/` holds the full screen sequence: mode, running, result, a dragged region (Ra ≈ 5.7 mm over 13,824 cells), the gallery, the height map and the all-in-focus image. `6_gallery_open` was byte-identical to `3_result`, so it was dropped. `after-run2/` keeps the result screen, the height map and the report.

## What limits coverage now

The after reports count cells per flag. In run 1, of 762,048 cells, 529,219 (69 %) are LOW_CONTRAST, 70,378 BAD_FIT and 47,674 EDGE_PEAK. In run 2 the counts are 543,976, 53,330 and 60,630. The before reports did not record flags.

The remaining gap is the scene's texture: white paper and plain desk give no focus peak. The range and fit, which these changes addressed, are no longer the main loss.

## The coverage line (run 20261205-212609)

The map's coverage line now gives the measured and filled shares apart. One run at 21:26 (`line-run/`) shows "Coverage: 63.8 % measured, 6.5 % filled", which matches the report's 486,557 valid cells and 49,156 filled cells out of 762,048 (P6 PASS, P7 PASS). Coverage is far higher than at 13:14 because LOW_CONTRAST fell from 529,219 cells to 61,671. The room's light at 21:26 was not recorded, so the cause of the rise is not measured. It is not counted toward the coverage result above.

## Not verified, and not claimed

- **The heights are not validated.** The repeatability gates still FAIL, and the app still says so on every map. The colour limits widened to about ±250–300 mm because the wider stack reaches the scene's far background (tile peaks down to 1.8 D, about 0.55 m). Those far cells and some isolated points at the top of the map set the 2–98 % limits.
- **Phone repeatability was not measured.** Two runs give two coverage numbers, but this change did not compute a cell-by-cell depth difference between the two runs. The 0.66 → 0.08 D repeatability gain is from the training pair, not the phone.
- **The "Sparse" line is still shown** because coverage stays under 20 %. Its wording ("read this map as scattered points") fits the after maps less well than it fitted the before maps.
