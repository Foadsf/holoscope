# A held exposure over the burst cap: run 1 (2026-12-05 21:35), NOT MEASURED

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
