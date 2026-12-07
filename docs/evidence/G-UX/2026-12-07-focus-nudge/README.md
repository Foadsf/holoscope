# Focus nudges: a calibrated setting can be set by taps (issue #126, part 1)

Claim: on the Focus slider, a calibrated focus's window is about 1 px wide, too narrow for a thumb.

From the source: a scale is CALIBRATED only within `FOCUS_MATCH_D` = 0.02 D of a calibrated focus setting (G-SCALE-0), so the window is 0.04 D wide. The Focus slider maps 1000 steps onto 0 to the lens's minimum focus distance (10 D on SM-N950F, as its Surface runs show), so that window is 4–5 steps of 1000. The focus drag on the image has no finer step. This lens reports the focus exactly as requested: the Stack report of the cancel-capture run lists the same values requested and reported. So the top readout ("Focus x.xx D") shows the setting.

Fix:
- **Two nudge buttons** under the Focus slider in the settings sheet: "− 0.01 D" and "+ 0.01 D", each a 48 dp chip. Each tap steps the focus by `FocusNudge.STEP_D` = 0.01 D, half the window, from the focus in use; when AF was on, that is the lens's reported focus. A nudge sets the focus by hand, as the slider does.
- **A log line** per tap: `focus nudge ±1: a -> b D`.
- **The test.** `FocusNudgeTest` checks the step, the lens range, and that nudges reach the window of any setting. Its first commit kept today's behaviour (no step) and failed 3 of 3.

The other claims of #126, judged from the source:
- **The sheet covers the image, and taps outside it do not close it:** a design choice, not measured.
- **AF/AE are "never badged":** true, but the chips already show their state in text: "AF"/"MF", "AE"/"ME".
- **The slider's 84 dp label boxes:** taste. The text passes G-UX-3, and the slider is ≥ 48 dp high.

## Predictions (committed before the CI run of the fix and before the phone run)

| Check | Main (A: display build b2d4477) | Fix (B) |
|---|---|---|
| CI, first commit (the test alone) | `FocusNudgeTest`: 3 of 3 fail | — |
| CI, all jobs | — | pass |
| Phone, sheet open: taps on the Focus slider at 30 % and 70 % of its width, top readout after each | the window of 0.04 D spans at most 5 px of the track | the same (the slider is unchanged) |
| Phone, after the 70 % tap: "+ 0.01 D" three times, then "− 0.01 D" once, readout after each | — | the readout steps by exactly +0.01, +0.01, +0.01, −0.01 D; the log shows the same requested values |
| Phone, the two chips | — | both at least 48 × 48 dp |
| Phone, logcat | — | no crash |
