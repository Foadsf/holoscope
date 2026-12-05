# A UI shot hands the camera back: result (2026-12-05)

The prediction is in `PREDICTION.md`, committed with the fix (5745b2d) before the run.

**The run** (`run/`): the real UI with uiautomator taps only, on 5745b2d.

1. Photo tab.
2. HDR, then the shutter.
3. HDR, then the shutter again.
4. RAW, then the shutter.
5. Format set back to Photo.

The script read the live view's exposure readout before each shot and 3 s after its report.

| Shot | Report | `exposure_us` held | First burst frame | `controls_restored` | Readout before | Readout 3 s after |
|---|---|---|---|---|---|---|
| HDR 1 | `hdr1_report_20261205-131923.json`, ok | 20000 (ISO 80) | 1.25 ms (−4 EV) | true | 20.0 ms · ISO 80 | 20.0 ms · ISO 80 |
| HDR 2 | `hdr2_report_20261205-131956.json`, ok | 20000 (ISO 80) | 1.25 ms (−4 EV) | true | 20.0 ms · ISO 80 | 20.0 ms · ISO 80 |
| RAW | `raw3_report_20261205-132032.json`, ok | 20000 (ISO 80) | 20 ms | true | 20.0 ms · ISO 80 | 20.0 ms · ISO 80 |

**Against the prediction, all three hold:**

1. Every report has `controls_restored: true`.
2. After each shot the live view is back at the user's setting (20.0 ms, ISO 80), not at the −4 EV frame's 1.25 ms.
3. The next shot held 20 ms, which is not under half of the shot before. With the bug it would have held 1.25 ms.

**The control is the build before the fix,** in the flicker run (`../flicker/2026-12-05-not-lit/`). After a −4/−2/0 bracket the live view read 1.3 ms · ISO 125 and was black (`screen_after_bracket.jpg`). The UI HDR shot after it held 1250 µs and bracketed 0.08–1.25 ms (`HDR_report_20261205-131221.json`).

**Phone procedure:**

- **Lock:** held from 13:18:42 to 13:21:08.
- **Battery:** 35.7 °C at the start, 36.0 °C at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.

**Not explained here:** in every run today, my builds' auto exposure sat at 20 ms and ISO 80–125, whether the desk was lit, dark or torch-lit. The display build, in the flicker run's dim light, chose 40 ms and ISO 1250. This may be auto exposure not yet converged after the intent reset, or a limit in this branch's AE request. It is unmeasured and reported to the orchestrator. The fix above restores whatever the user had and does not depend on it.
