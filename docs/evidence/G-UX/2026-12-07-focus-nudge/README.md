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

## Results, run 1 (SM-N950F, API 33, locked, portrait), in `run1-a-b2d4477-b-01bef6d/`

- **Focus slider, A and B:** the track node is `[318,…][1122,…]`, 804 px wide. A tap at x = 559 gave 2.73 D and one at x = 881 gave 7.27 D: 0.0141 D per px. The calibrated window of 0.04 D is therefore **2.8 px** (0.9 dp) of the track. Prediction met (≤ 5 px).
- **Chips, B:** "+ 0.01 D" and "− 0.01 D" are each 251 × 144 px (84 × 48 dp). Prediction met.
- **Nudges, B:** not measured. After each nudge tap the readout pattern found nothing (NaN), all four within 6 s. The cause is not known. Either the screen reads returned no nodes (the uiautomator dump failing, as it did when the script hung moments later), or the readout changed to its "… mm · x.xx D" form, which the pattern did not match. The second is less likely: at 7.27 D the readout was still in the "Focus x.xx D" form. The log lines that would show the requested values were not saved, because the script then hung (below). A later read of the phone's log no longer held them.
- **The hold overran.** After the nudges the script hung in a screen read and was stopped by hand at 10 min 24 s, 24 s past the 10-minute limit. The phone was then restored by hand: app stopped, no new files, display build reinstalled with a matching SHA, rotation 1/0, lock removed. The battery was at 28.7 °C.

## Prediction for run 2 (committed before it)

Run 2 is B only, with the instrument fixed: the readout pattern accepts both forms, each UI dump is bounded at 10 s, and the run stops itself before 9 minutes. It repeats the B steps of run 1: slider taps at 30 % and 70 %, then "+ 0.01 D" three times and "− 0.01 D" once. The predictions are run 1's: the readout steps by exactly +0.01, +0.01, +0.01, −0.01 D, the log shows the same requested values, and there is no crash.

## Results, run 2 (B only, 9 min 41 s, battery 28.3–30.4 °C), in `run2-b-01bef6d/`

- **Slider and chips:** the same as run 1 (2.8 px for 0.04 D; chips 251 × 144 px).
- **Nudges:** not measured again. Every screen read after the first nudge tap returned 0 nodes, within 1–2 s each; before that tap the reads had worked. The script then stalled again and was stopped by hand at 9 min 41 s.
- **What else was seen:** `MainActivity` still had the focus, so the app had not crashed or left. The phone's log held no `focus nudge` line, so it is not known whether the taps reached the app. The phone was restored by hand as in run 1.
- **Next step:** whatever happens after a nudge tap is not known. The next step is a bounded diagnostic hold, not a third measurement run: one tap, then the raw uiautomator output, the log, the top activity and one screenshot, each read under a time limit.

## Diagnostic hold (B, 50 s), in `diag-b-01bef6d/`

Every adb call was bounded. One "+ 0.01 D" tap was made with the sheet open, at the focus the app started with.
- The log shows `focus nudge +1: 0.032 -> 0.042 D`: the tap reached the app and stepped the requested focus by exactly 0.010 D.
- The screen read after the tap returned all 85 nodes, as before the tap.
- So runs 1 and 2 failed in the instrument, not the app. Both started their nudges at 7.27 D, and from there every screen read returned no nodes.
- One explanation, not tested: near the calibrated settings a scale becomes known, the scale bar redraws every frame, and uiautomator cannot get an idle screen. In #125 part 2 no scale was known up to 2.28 D.

## Prediction for run 3 (committed before it)

B only, with every adb call bounded. The run starts the nudges from the slider tap at 30 % (2.73 D in runs 1 and 2), where screen reads worked, instead of 70 %. It makes the same four taps (+, +, +, −).
- The log shows requested steps of exactly +0.010, +0.010, +0.010, −0.010 D.
- The top readout steps by +0.01, +0.01, +0.01, −0.01 D.
- No crash.
