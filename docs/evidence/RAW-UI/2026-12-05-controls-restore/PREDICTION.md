# A UI shot hands the camera back: prediction (written 2026-12-05, before the run)

**The bug** (found in the flicker run, `runs` notes in this folder's README once written): a RAW burst holds its first frame's manual settings ahead of the shutter (`CameraController.holdForBurst`: AE and AF off, that frame's exposure, ISO, focus and torch), and nothing put them back. Headless runs never showed it, because every intent resets the controls. From the UI, an HDR shot left the live view at the −4 EV frame's setting, and the next RAW or HDR shot held that exposure as if it were the auto exposure. In the flicker run, a UI HDR shot taken after the headless bracket was based on 1.25 ms and bracketed 0.08 to 1.25 ms (`HDR_report_20261205-131221.json`).

**The fix:** a shot from the shutter (`preview` set) snapshots the user's controls at the start and restores them before RAW mode ends, and the report gets `params.controls_restored = true`. Headless runs are unchanged.

**The run** (real UI with uiautomator taps only, on the fix's build): Photo tab, HDR, shutter; read the live-view readout; HDR shutter again; then RAW shutter.

**Predicted, per shot:**

1. **The report has `controls_restored: true`.**
2. **The live view goes back to auto exposure:** the readout taken 3 s after each shot's report is not the −4 EV frame's setting. Concretely, its exposure is not within 1 % of the shot's −4 EV frame exposure, or its ISO differs from that frame's.
3. **The next shot holds auto exposure, not the leftover:** the second HDR shot's `params.exposure_us` is at least half the first shot's (auto exposure may drift, but the bug gives one sixteenth), and so is the RAW shot's.

The pre-fix build showed the opposite of 2 and 3 in the flicker run (readout 1.3 ms / ISO 125 after the bracket; the next HDR held 1250 µs). If any of 1–3 fails, the fix is reported as failing with its numbers.
