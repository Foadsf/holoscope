# A held exposure over the burst cap: run 2 PASSES (run 1 not measured)

## Run 2 (2026-12-05 21:44, build 0266874 + b0e68e7's prediction): PASS

The prediction is in `PREDICTION-run2.md`, committed (b0e68e7) before the run. The run (`run2/`) used the real UI with uiautomator taps:

1. Photo tab.
2. Exposure switched to manual, slider at 90 %.
3. The readout before was 70.0 ms, ISO 80, so the precondition holds.
4. An HDR shot, then a RAW shot.

| | HDR (`HDR_report_20261205-214438.json`) | RAW (`RAW_report_20261205-214517.json`) |
|---|---|---|
| status, `exposure_capped` | ok, true | ok, true |
| requested → applied | 70 ms ISO 80 → 30 ms ISO 187 | 70 ms ISO 80 → 30 ms ISO 187 |
| cap (`flicker_hz` 50) | 30 ms | 30 ms |
| EV: 80 × 70 / 30 = 186.7 | 187, `ev_lost_to_iso_clamp` 0 | 187, 0 |
| burst frames | 1.875 / 7.5 / 30 ms, all ISO 187 | 8 × 30 ms, all ISO 187 |
| status line | "HDR (exposure capped, ISO raised): merging 3 frames…" | "RAW (exposure capped, ISO raised): taking 8 frames…" |
| hand-back | restored, readout after 70.0 ms · ISO 80 | restored, readout after 70.0 ms · ISO 80 |

All five predictions hold for both shots, and neither report has a warning. Before the cap, an 80 ms frame in this burst failed with "frame 2 settings not applied" (`../2026-12-05-shutter/README.md`).

The run is on 0266874, which includes run 1's fix: a frame within 1 % of the cap is not capped. This run does not exercise that fix on the phone: its exposure was 133 % over the cap. The fix's unit test uses run 1's numbers.

**A script note:** the log reads the AE toggle's description as "auto" right after the tap, while the readout shows manual control took effect (70.0 ms at ISO 80). The description is read before it updates.

**Phone procedure:**

- **Lock:** held from 21:43:24 to 21:46:02.
- **Battery:** 27.0 °C at the start, 28.6 °C at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.
- **Settings:** the script set the format back to Photo and exposure back to auto before release.

## Run 1 (2026-12-05 21:35): NOT MEASURED

The prediction is in `PREDICTION.md`, committed (9004de3) before the run.

**What happened** (`run1/`, the real UI with uiautomator taps, build 9004de3):

- **The cap was not exercised.** The script's tap meant for the Exposure slider found the AE-mode toggle first ("Exposure mode: auto. Tap to switch"), so auto exposure stayed on. The readout before the shot was 30.0 ms, ISO 320, not over 33.3 ms. By the prediction's precondition, the cap test is **not measured**.
- **The shot itself worked.** Status ok. The −4/−2/0 EV bracket was applied as asked: 1.875, 7.5 and 30 ms at ISO 320 (`report_20261205-213510.json`), and `controls_restored` was true.

**A defect this run found, fixed since:**

- Auto exposure reported 30.006 ms, 6 µs over the 50 Hz cap of 30 ms. The shot then said "exposure capped, ISO raised" (`screen_status_capped.png`), but ISO stayed 320: the trade was 0.0003 EV.
- Anti-flicker rounds a frame up to 1 % over the cap down to the cap anyway. `BurstExposure` now leaves such a frame uncapped, with a unit test from this run's numbers.

**Not matching prediction 5, and not a defect:** the readout 3 s after was 30.0 ms with ISO 250, against ISO 320 before. Auto exposure was on, so the live view chooses its own ISO after the shot.

**For a run that measures the cap:**

- The script now switches AE to manual before it taps the slider.
- That needs a second hold. The finish brief allows one per PR, so the decision is the orchestrator's.

**Phone procedure:**

- **Lock:** held from 21:34:22 to 21:35:51.
- **Battery:** 28.8 °C at the start, 30.0 °C at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.
