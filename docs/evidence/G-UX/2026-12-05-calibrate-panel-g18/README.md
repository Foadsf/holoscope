# G-UX-18 (calibrating the scale from Measure mode), 2026-12-05, test phone on its stand

The gate in `docs/gates/UX.md` was committed before run 1. It was amended twice, each time before the new part's first run, and the earlier parts never changed:
- "Clear of the screen" was added after run 1, whose screenshots showed the panel under the top readouts.
- "Steady image" was added after run 3, whose image area moved on every "Add drag".

Capture: `android/ci/ux_audit.py <run> --g18`. Judge: `python -m holoscope.gates.ux <run> --g18 --out <run>/result.json`. Every `result.json` here was re-judged with the final judge, from the original PNGs.

Each run's console (`runN-console.txt`) records the installed APK's SHA-256, the battery temperature, and `accelerometer_rotation` 1 / `user_rotation` 0 before and after. The display APK (main 44e0aae) was reinstalled at the end of each run.

**Dry runs only.** Every check, through the panel or by intent, used `dry_run`, and "Save" was never tapped. The stored calibration (`shared_prefs/calibration.xml`, 634 B) had SHA-256 cc40538069e8b858… before and after every run. That prefix is also the one the scale lead recorded for its G-SCALE-4 dry runs.

Segments and focus: the scale lead's accepted G-SCALE-4 dry runs (#55, `docs/evidence/G-SCALE-4/2026-12-05-dry-runs/`). Start (0.402204, 0.423657), ends at the 35, 40 and 45 mm marks, manual focus 8.62 D.
- The capture first sends those segments by intent as a reference dry run.
- It then moves the Measure end points onto them by swipes. It uses the buffer-to-screen mapping that the overlay logs when the panel opens and again whenever the image area changes (`measure geo …`). From run 4 on, it reads the latest mapping before each move.
- The positions the app held are logged after each drag (`measure a=… b=…` in `logcat_app.txt`).

| Run (build, APK SHA-256 prefix) | Entry | Accepted | Refused | Size hint | Nothing saved | Scale card | Labels | Clear of screen | Steady image |
|---|---|---|---|---|---|---|---|---|---|
| run1-control-13d10a1, #55's head (00a9b55b) | **FAIL**: no "Calibrate scale" | FAIL | FAIL | FAIL | PASS | FAIL | FAIL | FAIL | FAIL |
| run1-fix-9324985 (06e0ae66) | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **FAIL** (control) | PASS |
| run2-fix-9a98b21 (41e803e4) | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **FAIL** | PASS |
| run3-fix-7c194e2 (141ac647) | PASS | not measured | PASS | PASS | PASS | PASS | PASS | PASS | **FAIL** (control) |
| run4-fix-8e1be00 (bdebd944) | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |

The commit names are those the APKs were built from, before the branch was rebased onto main c3325a5. The rebase left the branch's own changes line for line the same; the only commit main adds under them since 8e1be00's base is #56, which changes camera-loss handling and not the panel.

What each run showed:
- **Run 1.** The panel lay in the image area, under the top readouts. Its title, the length control and part of the status were covered, and the scale readout's pill lay over "−5". In the hint-long, check-ok and check-refused dumps, the panel box overlaps the top readouts (scale, focus, exposure and the measurement status), the steadiness indicator and the pin control. That is how the run 1 fix fails the amended part; the panel and hint-short dumps were clear.
- **Run 2.** The panel was docked in place of the mode strip and shutter row. That dock is taller than the strip and row, so it reached up into the image area. The panel box [60, 2105, 1380, 2707] overlaps the gesture layer ("Drag up or down to focus") and the scale bar in every panel dump.
- **Run 3.** The image area gave way to the dock. The panel's height then changed as the help line was hidden and a line was added per drag, and the image area moved with it: the gesture layer's bottom was at 2045 px in the panel dump, then 2192, 2143 and 2094 px after the three drags.
  - The capture, which still used the mapping logged at the panel's opening, placed the 40 and 45 mm ends short (370, 374 and 453 px). The calibration refused them at 12.30 % spread, so the accepted check is not measured.
- **Run 4.** The how-to and the last outcome share one text of three lines, and the status is two lines (this drag's px, then the lengths so far). So the panel keeps its height, and the gesture layer stays at [0, 0, 1440, 2094] in all 13 dumps with the panel open.

Run 4, from `result.json` and `g18.json`:
- **Entry.** "Calibrate scale" is in Measure mode and not in Live mode. The panel has the length control ("Length 10 mm", with ±1 and ±5 mm), "Add drag", "Check", "Save" and "Cancel". Both handles are clear of the panel.
- **Accepted check.** The drags were 370, 430 and 491 px, and the panel read "Check passed: plane distance 107.92 mm at 8.62 D; the drags agree within 0.42 %". The report has `in_app` accepted, dry_run true, saved false, drags 3, and height_mm 107.92.
  - The intent reference at the same ends gave 108.11 mm with a 0.30 % spread, matching the lead's 108.02–108.08 mm. The 0.17 % between them is the handles' placement by swipe, within about a pixel.
- **Refused check.** With 42 mm entered for the 40 mm mark, the panel read "Not calibrated: the drags disagree by 5.11 % (at most 1.0 %): check the lengths entered". That is exactly the report's `in_app.reason`.
- **Size hint.** At 186 px "Add drag" was disabled; at 370 px it was enabled. The threshold is the calibration's own `InAppCalibration.MIN_SEGMENT_PX`, read through the app, not a copy.
- **Scale card.** The how-to text says to use Measure mode and "Calibrate scale". It no longer says that calibration runs from a computer.
- **Labels.** G-UX-1, -3 and -7 pass in all five panel dumps (open, short drag, long drag, accepted, refused).
- **Clear of the screen.** The panel box [60, 2105, 1380, 2707–2756] overlaps no other node of the app in any panel dump.
- **Steady image.** Covered in the run 4 entry above.

Seen but outside this gate: in Measure mode the top readouts overlap one another. "116 mm · 8.62 D", "30.0 ms · ISO 160" and the measurement status line lie in one row. #55's own build shows the same in the control's `measure` screenshot, so the panel did not cause it. The G-UX overlap check counts only interactive nodes, so no gate catches it yet.

Not covered here:
- Saving, which waits for Foad's go-ahead; it is the lead's `inAppCalibrate(…, dryRun=false)`.
- The panel at pins 90/180/270 (it does not turn with the labels yet).
- A person placing the points by hand.

The folders keep JPEGs at 0.4 scale and the PNGs' SHA-256, as in earlier G-UX evidence. The labels contrast needs the original PNGs to re-judge.
