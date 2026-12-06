# Sharpened Photo: result of the held-out check (2026-12-06)

**Verdict: P3 FAILS.** On the held-out bottom edge, the sharpened photo's MTF50 is 1.17 × the plain merge's; the prediction was ≥ 1.3 ×. P2, P4, P5 and P6 pass, and P1 holds. The filter was not changed after the held-out edge was read.

`PROCEDURE.md` fixed how the blur is measured, and `PREDICTION.md` fixed what passes. Both were committed before this run, together with `evaluate.py` and the app build (head f1dac3a). `run1/result.json` holds `evaluate.py`'s output unchanged.

## The runs

- **Calibration, 20261206-120025:** one lock hold with the display build at main 1d832fb, Photo → RAW → shutter. Its right edge gave σ = 2.7199 px at 8.268 D, with an erf fit rms of 0.029 and MTF50 0.0652 cy/px. That is `android/app/src/main/assets/psf.json`.
- **Phone run sharp1, 12:25–12:27:** one lock hold with this branch's build, using real UI taps only (`run1/run_log.txt`).
  - Sharpened shot: **20261206-122611**, at focus 8.658 D.
  - Plain shot: **20261206-122650**, with Sharpen off, at focus 8.686 D.
  - The battery was 37.0 °C at the start and 37.5 °C at the end. Rotation was 1/0 before and after, and the display APK was reinstalled.
- **Geometry:** the dark square was found at the same spot in all four images and in the calibration capture: box 360,1616–1232,2400, against 368 at calibration, which is one 8 px locator cell. The gravity recordings at the start and end are on file, but they were not decoded for this report.

## Verdicts

| # | Prediction | Measured | Verdict |
|---|---|---|---|
| P1 | With nothing tapped, the format row reads RAW and Sharpen is on | "Save as RAW, on"; "Sharpen, on" (selected) | holds (`run1/screen_sheet_default.png`) |
| P2 | The sharpened shot is ok and its PSF entry is within 0.5 D | status ok, applied; the entry at 8.268 D is 0.39 D from 8.658 D | PASS |
| P3 | Held-out MTF50 ≥ 1.3 × plain | 0.02836 vs 0.02429 cy/px = **1.167 ×**; phase sweeps 46 and 49 px | **FAIL** |
| P4 | Overshoot and undershoot ≤ 10 % | 1.7 % and 1.9 % | PASS |
| P5 | `sharpen_ms` ≤ 3000 and added time ≤ 3000 ms | 1994 ms; 3857 − 1967 = 1890 ms | PASS |
| P6 | The DNG's MTF50 is within ±15 % of the plain DNG's | 1.019 | PASS |

On the bottom edge, the fitted Gaussian σ is 5.94 px for the sharpened photo and 6.73 px for the plain one.

## Why P3 missed (inference, measured after the verdict, not a pass)

The procedure assumes a radially symmetric PSF. The plain photo of this same run contradicts that. Its right edge, a near-vertical edge, has σ = 2.64 px and MTF50 0.0655 cy/px, which matches the calibration. Its bottom edge, a near-horizontal edge, has σ = 6.73 px and MTF50 0.0243 cy/px. The blur along y is about 2.5 × the blur along x, at the same place and the same focus.

A filter designed for σ = 2.72 px deblurs the right edge 2.06 × (0.1347 vs 0.0655 cy/px). It can only partly correct a 6.7 px blur. The right-edge number was read after the verdict, on the edge orientation that was trained on, so it is not evidence that the design passes.

Possible causes, not separated:
- astigmatism;
- a tilt of the card or bench toward one axis (the live view's level reads 15.8° in `run1/screen_sheet_default.png`);
- residual motion along one axis during the 8-frame burst.

The focus difference (8.66 or 8.69 D, against 8.27 D at calibration) is within the 0.5 D lookup tolerance. It would affect both edges.

## The picture

`run1/crop_1to1.png` shows the card text above the square at 1:1, with the plain merge on the left and the sharpened photo on the right.

## Deviations from the brief

- **Calibration hold:** the PSF was measured in its own lock hold before this run, not in the same hold.
- **Noise:** the filter's noise power comes from the flat top of the merge's own radial spectrum. That measures the noise of the image being sharpened, but it is not the noise model's file.
- **Revision 3 of the locator** was made on the calibration capture before any held-out reading. It was committed in f1dac3a at 12:24:42, before the run started at 12:25:27.
  - Each row's edge is its sub-pixel 50 % crossing on rows smoothed over 9 × 5 px, then a straight-line fit. A derivative centroid had been pulled off the edge by the square's printed mesh: the right edge read −0.02° and was invalid.
  - Where a row crosses the middle more than once, the crossing with the largest local contrast is taken.
  - The smoothing is used for locating only; the ESF uses the strip as it is.

## Not measured

- How the blur varies across the field: the PSF comes from the square near the centre only.
- Other focus distances: there is one entry, at 8.268 D, and a shot further than 0.5 D from it is saved unsharpened.
- Whether the two axes blur differently at other places or on other benches.

## Files

`run1/` holds:
- both shots' reports;
- `result.json`, `run_log.txt` and `crop_1to1.png`;
- three screenshots at half size: the settings sheet before any tap, after the sharpened shot, and after the plain shot.

The photos (17 MB each) and the DNGs (24 MB each) are not committed.
