# G-UX-12 (portrait layout, turning labels, thumbnails), 2026-12-04, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run1, and its text and thresholds did not change across the four runs. The capture (`android/ci/ux_audit.py --p12`) and the app changed between runs, as listed below, and every run is reported as measured. Judge: `python -m holoscope.gates.ux <run> --p12 --world photo_posP.png fit_posP_rerun.json`, plus `--extra-turn 90` for the negative control. `fit_posP_rerun.json` is in `../2026-12-04-orientation-g11/`; the photo is the scale work's and is not committed.

Each run covers 11 states. Nine are G-UX-11's: pin 0/90/180/270° with the lock on and off, and the lock at `user_rotation` 3. Two are Auto: lock at 0, and lock off.

| Part | run1 | run2-dark | run3-torch | run4-torch-no-overlays | Control (+90°) |
|---|---|---|---|---|---|
| Layout: window 0°, shutter centre at 0.895 of the height in every state, G-UX-1/-2/-7 | PASS | PASS | PASS | PASS | — |
| Turn: logged turn = pin or gravity, µm/px readout turned | PASS | PASS | PASS | PASS | — |
| Thumbnail, zero turn best | FAIL in the 90/180/270 pins: the button turned with the labels | FAIL: room went dark | PASS, 0.90–0.91 | PASS, 0.93 | FAIL |
| Gallery grid | PASS, 0.99 (after the first-cell fix) | FAIL: dark | PASS, 0.89 | PASS, 0.99 | FAIL |
| Full-screen view | not captured | FAIL: dark | FAIL: best 0°, NCC 0.50 | **FAIL: best 0°, NCC 0.65** (next 0.18) | FAIL |
| Full-screen against the grid's rendering of the same photo (orientation only; written after run4, before its first evaluation) | not captured | not judged (dark) | PASS: 0° 0.78, others ≤ 0.29 | **PASS: 0° 0.77, others ≤ 0.27** | FAIL |
| Preview: G-UX-11 world part | PASS, 0.98, 1.64° | FAIL from pin270-lockoff on (dark) | FAIL: φ 90° everywhere, NCC 0.60 | **FAIL: φ 90° everywhere, 1.6°, NCC 0.45** | FAIL, 21.4° |

Layout negative control: the same judge applied to run3 of G-UX-11, whose layout rotates, fails layout in 7 of its 11 states. Its unrotated thumbnail also matches best at 90° (0.81).

## Changes between runs

- **After run1:**
  - The gallery button no longer turns with the labels. It shows the photo as the live view does, a window, which is what the gate asks for.
  - The gallery's newest cell is missing from the accessibility dump on this phone (GridView), so the capture taps it and the judge places it from the other cells.
- **After run2:**
  - The not-yet mode tabs are as wide as their one-line label. Run2 showed "Super-res" cut to "Super-re".
  - The room went dark during run2 (ISO 1250, 60 ms, black frame), so the capture can light the bench with the app's own torch (`--light`).
- **After run3:**
  - Under the torch, focus peaking and zebra paint over the wood and the blade, so the capture switches both off for the run.
  - The capture also focuses before the bench photo; run3's photo was blurred.

## What is and is not shown

- Shown on the phone:
  - The layout no longer moves. The shutter centre is at 0.895 of the height, mid-width, in every state.
  - Labels and readouts turn with the pin and gravity (`umpx_wh` swaps from 310×85 to 85×310 at 90/270°).
  - The gallery button and the grid show photos the way the live view shows the scene, and a further 90° turn fails every image check.
- Not closed tonight:
  - The preview and full-screen comparisons are below the gate's NCC 0.70 under torch light, though each picks the right orientation by a wide margin.
  - The preview reference is a daylight photo (15:36), and the full-screen photo differs from the live frame in exposure and sharpness.
  - Both stay FAIL as measured. A daylight rerun with the same capture is the next step.
  - The live preview code is the same as in G-UX-11 run3, which passed the world part in daylight.
- Standard portrait audit (`std/`, run4): G-UX-1, -2, -6 and -7 PASS. All seven modes are on screen and are selected by one tap, including the five not-yet ones.
  - G-UX-3 on-screen contrast fails on the transient mode hint. It hides 4 s after the tap, before the screenshot that follows the dump.
  - G-UX-4's geometry part fails only because the landscape half was not captured; that clause is superseded.
- Settings: run2 and run4 found the phone at `accelerometer_rotation` 0, `user_rotation` 3, set by another session. Every run ended at 1 and 0, the coordinator's bench setting, and the display APK was reinstalled before the lock was released.
