# G-UX-14 (the Measure readout follows the engine without a touch), 2026-12-04, test phone on its stand

The gate in `docs/gates/UX.md` was committed (94ea461) before any run. It was amended twice, as the gate text records; the thresholds never changed:

- before the first run, the zoom step changed from a double tap to the sheet's slider (2c2b9e6);
- after run 2, the zoom is read from the slider row's value text, and a failed dump counts as not captured (3a5d712).

Capture: `android/ci/ux_audit.py <run> --g14 --light`. The room was dark, so the app's torch lit the bench. Judge: `python -m holoscope.gates.ux <run> --g14`.

The builds are #28's head (8bc9de7), the measure engine, merged with this branch:

- **fix**: this branch's overlay;
- **control**: the same code with the 250 ms refresh and the re-query on becoming visible removed (`run2-control/control.diff`). The control has the same "Length" label, so the judge finds its readout the same way.

| Run | Untouched (3 s after the Measure tap) | Follows zoom |
|---|---|---|
| run2-control | **FAIL**: "no scale yet: focus distance unknown" | **FAIL**: Z 1.0× to 3.2×, readout still "no scale yet" in both dumps |
| run2-fix | **PASS**: ≈ 27.002 mm | not measured: the sheet dump after the zoom change failed |
| run3-fix | **PASS**: ≈ 27.345 mm | **not measured**: L1 27.345 mm, L2 8.640 mm (L1/L2 3.165), but the sheet dump that reads Z2 failed 10 times |

The control shows what hs-builder reported. The readout is set once, when the engine is attached before the first frame, and it does not change until a handle is dragged.

## Why the zoom part is not measured

- With the sheet open at 3.2× zoom, the focus slider's value and the Measure readout both change several times a second.
  - Continuous autofocus is hunting under the torch.
  - The thin-lens length follows the focus distance.
- uiautomator then never finds an idle window to dump in. The dump with the sheet closed succeeded, and it shows L2.
- The control's run read Z2 = 3.2× for the same swipe. With that value, (L1/L2)/(Z2/Z1) = 0.99. That number comes from another run, so it is not used as the gate's measurement.

## Run 1

Run 1 is not committed: its folders were deleted before run 2 by mistake. As judged at the time:

- The control build lacked the "Length" label, so the judge did not find its readout. That control did not isolate the refresh, which is why run 2's control was rebuilt with the label.
- The fix showed ≈ 27.321 mm untouched (PASS).
- Its readout then changed in its last digits on nearly every 250 ms refresh, and uiautomator could not dump. After run 1 the readout changes only past 0.5 % (`MeasureOverlay.STEADY`, `MeasureSteadyTest`).

## Settings

Every run started and ended at `accelerometer_rotation` 1 and `user_rotation` 0, and the display APK (main 5cb56bf) was reinstalled before the lock was released.

## Run 4 (2026-12-05): the zoom part measured

The gate was amended before this run, on the instrument only (08334b7). Since #28's tiers, the engine gives a length only at a calibrated focus, so the capture now sets the calibrated 8.5 D by hand with the Focus slider, which turns autofocus off, in place of a focus search. Capture: `ux_audit.py <run> --g14 --light --focus-d 8.5`.

- **Build:** main cf04e75, the installed display build. Its SHA-256 was checked on the device before the run, and nothing was installed.
- **Phone:** in a temporary position, Foad having moved it at about 01:28. Battery 36 °C, 100 %. The bench rule held, 1/0 before and after. CPU was 774 % idle out of 800 % at the start, before the app was in front. Afterwards, with the app in Live, a sample showed holoscope 117 %, surfaceflinger 41 %, the camera provider 34 % and sensors 24 %; systemui was not in the top 11, so it used under 7 %.
- **Focus:** set to 8.50 D in three taps on the slider, reading 5.00, then 8.97, then 8.50 D from the focus readout (`focus_set.json`). The calibration's match is ±0.02 D.

| Part | Result |
|---|---|
| Untouched | **PASS**: "27.722 mm". A calibrated length, so no "≈". |
| Follows zoom | **PASS**: Z 1.0× to 3.2×; L1 27.722 mm, L2 8.765 mm; L1/L2 = 3.163, (L1/L2)/(Z2/Z1) = 0.988 |

No accuracy is claimed. At 8.5 D the scene in this position is not in focus. The test shows only that the readout follows the engine and the zoom.

The capture's restore put zoom, light, peaking and zebra back. It missed autofocus, because the chip is labelled "Focus mode: manual" and the restore looked for "MF". The capture now restores autofocus itself under `--focus-d`, and a separate locked step put autofocus back on this phone ("Focus mode: auto") and returned the app to Live, with 1/0 kept.
