# G-SCALE-1: plane from the image, hold-out by feature (calibration card turned 90°)

**Earlier bench.** This run's geometry ended when the phone was moved at about 01:28 on 2026-12-05. Its pose, plane distance and fits describe this geometry only. They are not combined with captures from any later bench ([gates/SCALE2_PLAN.md](../../../gates/SCALE2_PLAN.md), "One geometry per data set").

The phone sits on its stand at 16.1° from vertical and 8.5 D manual focus. The calibration card lies as it is, turned 90° from the earlier bench, so its 0–50 mm and 0–2 in rulers now run along the image y axis. Nothing was flattened or moved for this run.

## Protocol

1. Photo P at 8.5 D (`report_posP.json`).
2. Host fit of the plane pose from the image (`python -m holoscope.calib photo_posP.png truth_card_pose.json --pose`, `fit_posP.json`). It is fitted on the **fit** rulers only: the mm ruler (0.5 mm ticks, image y) and the grid's left edge ruler (1 mm, image y), 850 px apart. Free parameters: k1, k2, the tilt of the plane normal from gravity (tx, ty) and the plane distance H. f stays at its prior of 3396.36 px, because one view of the card does not determine it.
3. The lens, the image normal with the gravity photo P recorded, and H at 8.5 D stored through the `calibrate` intent (`report_posC.json`).
4. A separate validation photo V at 8.5 D, measured with the plane model the app recorded in it (`report_posV.json`; `scale_source` `image_calibration`, `plane_from` `image`, `pose_moved_deg` 0.07).
5. The judge on the **validate** rulers only (`gate_scale_posV.json`): the inch ruler (0.05 in, image y) and the grid's numbered edge ruler (1 mm, image x). Interval endpoints are tick positions from line fits over ±3 mm of ticks. Each interval carries its truth uncertainty (k = 2) from the scatter of those fits, and intervals above a third of the tolerance are not evaluated.

## Plane from the image against gravity

| | value |
|---|---|
| image normal vs accelerometer gravity | **1.64°** (tx 1.67° ± 0.05°, ty 0.31° ± 0.09°) |
| H along the image normal | 107.525 ± 0.074 mm |
| k1, k2 | −0.0293 ± 0.0046, 0.077 ± 0.019 |
| fit RMS | 0.27 px (mm ruler 0.19 px, grid left ruler 0.48 px; 3 ticks dropped at 4 sigma) |

## Result on photo V

`gate_scale_posV.json` is the judgement with the card's absolute scale uncertainty in every interval's budget: 0.36 % at k = 2 (`card_abs_uncertainty`, docs/GATES.md "Absolute scale is the scanner's"). That is above a third of 0.5 %, so **every interval is unmeasured** and **G-SCALE-1 is FAIL**, blocked by `axis_without_truth`. The table gives the errors measured before that term was added (the first judgement of this run). They are what the phone did against the card's nominal scale, but none of them is a gate result.

| Rulers | Axis | Intervals ≥ 300 px | Max error | RMS | Mean | Without the absolute term | With it (the verdict) |
|---|---|---|---|---|---|---|---|
| inch ruler (held out) | y | 525 | 0.282 % | 0.088 % | +0.058 % | all 525 within 0.5 % | UNMEASURED |
| grid numbered ruler (held out) | x | 85 | — | — | — | none evaluable | UNMEASURED |
| mm ruler + grid left ruler (fit, not the verdict) | y | 3358 | 0.205 % | 0.057 % | +0.028 % | in-fit | UNMEASURED |

The x axis has no evaluable truth on this bench even without the absolute term. The grid's numbered ruler is the only x tick ruler on the card that the phone resolves (the reticle's 0.1 mm ticks are not). It sits beside the grid's dark edge, and its ticks scatter by 58 µm about local line fits. Even its full 24 mm span then carries 0.57 % (k = 2: two endpoints at 49 µm each), above the 0.167 % (a third of 0.5 %) a truth may carry.

Without the absolute term, the worst y interval is +0.28 % on 10.16 mm (305 px), with an endpoint-only truth uncertainty of 0.05 %.

## Scale-free results (the `relative` block)

The absolute scale cancels in ratios between the card's own features. Each line is the held-out ruler's fitted pitch on the plane divided by the fit ruler's, against their nominal ratio. The uncertainty (k = 2) comes from the two pitch fits only.

| Bench | Ruler against | Deviation from nominal |
|---|---|---|
| 2 (photo V, app model) | inch / mm ruler (25.4 mm per inch) | +0.031 % ± 0.019 % |
| 2 | inch / grid left ruler | +0.85 % ± 0.53 % |
| 2 | grid numbered / mm ruler | −1.38 % ± 0.62 % |
| 2 | grid numbered / grid left ruler | −0.57 % ± 0.82 % |
| 1 (rc2C, offline) | inch / mm ruler | +0.138 % ± 0.039 % |
| 1 | inch / grid numbered ruler | +0.08 % ± 0.12 % |
| 1 | grid left / mm ruler | +0.43 % ± 0.22 % |
| 1 | grid left / grid numbered ruler | +0.37 % ± 0.25 % |

The two benches' inch-to-mm figures, +0.031 % and +0.138 %, disagree by more than their uncertainties. So those uncertainties miss a systematic: one plane is fitted to a card that is not flat, and the rulers sit on different parts of it. The print's inch and mm rulers agree with 25.4 mm per inch to within about 0.14 % on both benches; the joint card-shape fit is the next step to tighten that. The grid's ratios carry its faint edge rulers' scatter and lie across the two image axes, where the pose matters most.

## Tick scatter per ruler (µm, about ±3 mm local line fits)

| ruler | ticks | scatter |
|---|---|---|
| mm ruler | 101 | 3.8 |
| inch ruler | 40 | 2.5 |
| grid left ruler | 26 | 48.8 |
| grid numbered ruler | 25 | 58.1 |

The printed long rulers locate to a few µm. The grid's edge rulers are faint dashes beside the dark grid and do not.

## Bench 1 (before the card was turned), offline only

`bench1-offline/` holds the same analysis on the earlier bench's photo (rc2C, card upright, build 925960b). It is **offline**: the model was fitted on the host and applied with `--model`, not recorded by the app, so it does not count.

| | value |
|---|---|
| image normal vs gravity | 0.50° |
| fit rulers | mm ruler (x) and grid numbered ruler (x) |
| inch ruler, held out (x) | max 0.33 %, mean +0.13 % (without the absolute term; with it, UNMEASURED) |
| grid left ruler, held out (y) | +0.43 % on 25 mm, UNMEASURED even without it (tick scatter 37 µm; full-span uncertainty 0.35 %, k = 2) |

## What this says about the card

The scan's 2.000 in measures 598.91 px against 600.00 at 300 dpi. That is a 0.18 % difference in absolute scale between print and scanner, and the scan cannot say which carries it. So the card's absolute scale is known only to 0.36 % (k = 2), and G-SCALE-1 on the card alone is unmeasured. Its internal consistency is better: the inch-to-mm ratio holds to about 0.14 % (above). docs/GATES.md records both. The earlier evidence directory `2026-12-04-card-x-axis/` repeats the old "within 0.02 %" wording; it is left as recorded.

## Notes

- Phone sharing. Every worker installs its own build of the same package. This run's photos P and V were taken on this branch's build (their reports carry `plane_from`); another worker's build was installed 19 s after V. The stored calibration survives such installs.
- Gravity standard deviation during photo V was 0.08 / 0.20 / 0.33 m/s² (bench vibration); `pose_moved_deg` was 0.07°.
- A `calibrate` length run between P and C (not committed) used the earlier bench's segment coordinates and stored a wrong H; step 3 replaced it.
