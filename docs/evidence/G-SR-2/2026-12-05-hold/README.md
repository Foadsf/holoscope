# G-SR-2 hold on the test phone, 2026-12-05 (held-out bench)

One hold of 2 min 16 s on the SM-N950F, rear camera 0, on its stand. The app was built from `sr/multiframe` at 918e4d6 (APK SHA-256 16A935F7…). Battery 29.2 °C, CPU at 1248 / 741 MHz; rotation 1/0 before and after (`run_log.txt`). The procedure and predictions are in [docs/gates/SR.md](../../../gates/SR.md), committed before the hold (b0ab056, dc7a3f9).

## Check (a): motion source on the stand (exploratory, not counted)

Each burst is 16 frames at 1 ms, ISO 800, torch on, DNGs written. The DNGs are not committed; the reports and `motion_sra1.json` hold every number below.

| Run | Vibrator | Spread of the shifts (raw px) | Label |
|---|---|---|---|
| `sra0` | off | 0.18 | gain (0.94) |
| `sra1` | on | **0.20** | gain (0.98) |
| `sra2` | off | (geometry check) | no_gain |

- **The source does not exist** under the committed rule. `sra1`'s spread is 0.20 px, against ≥ 0.25 px. The sharpness ratio (0.96 against ≥ 0.8) passes.
- **Geometry: not moved.** The reference frames of `sra0` and `sra2` differ by 0.25 px, against a 1.0 px limit.
- **Observation, not a change to anything.** The still run `sra0` drifted steadily, by about 0.4 px over its 16 frames (`shifts_px`), and the phase test labelled it `gain`. This drift began after the torch came on. `sra2`, taken later, did not drift.
- **(b) not run.** The OIS toggle was not tried this round (finish brief).

## Shutter run `srs1`: the app, from the shutter

uiautomator tapped the Super-res tab, then the shutter. There was no vibrator, and the phone was untouched.

| Prediction | Result |
|---|---|
| report with action `super_res`, status `ok` | **met** (`report_srs1_20261205-215111.json`) |
| verdict `no_gain` | **met** (gain fraction 0.00) |
| no `sr_` PNG saved | **met** (no new `sr_` file in the app's folder) |
| shutter to done ≤ 30 s | **met** (11.0 s: burst 1.4 s, merge 10.5 s, 8 frames of 1600 × 1200) |
| the screen says the frames did not move enough | **not measured.** The screenshot was corrupted by the shell's redirect, and the UI dump's text match caught the tab label instead. |

- **Deviation.** The run held 1 ms, ISO 800 and the torch, left over from the preceding `super_res` intents, not the auto exposure the prediction assumed.
- **Not measured this round.** G-SR-2 (b) MTF, and the gain path on the phone (saving, the gallery's switch). No stand-side motion source exists.
