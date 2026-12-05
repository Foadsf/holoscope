# G-UX-18 on the moved bench: predictions, written before the run

Written on 2026-12-05 after Foad moved the phone and before any reading on the new bench. The gate is G-UX-18 in `docs/gates/UX.md`, with its "Setup on a moved bench". The procedure is that setup, committed in the same commit as this file: `holoscope.calib.locate_rulers` and `plan_drags`, `holoscope.gates.ux.g18_ruler_problems`, and `android/ci/ux_audit.py --g18`. The results go in `README.md`, compared with these lines unchanged.

Earlier benches are training data. The locator and its limits were set on old-bench photos only:
- the G-SCALE-4 dry runs' photo, whose card ruler the scale lead fitted by hand;
- the earlier calibration, pose and level photos.

A crop of the first is a test fixture (`python/tests/data/ruler_card_gs4p_crop.png`). Nothing positional carries over: no segment, tick end, crop, tap point or focus value from an earlier bench is used.

Build: #58's head after its rebase onto main eb84451, this commit or a later one on the branch. The installed APK's SHA-256 is recorded in the run's console. Dry runs only; "Save" is never tapped. The bench rotation settings are recorded and restored, the battery is below 40 °C at the start, and the phone lock is held.

## Predictions

1. **Locate.** The focus search peaks, and the locator finds at least one ruler that `g18_ruler_problems` passes, with no hand marks.
   - On the old-bench training photos it did so in 6 of the 10 that carry a plane model: gs4p, lvl1, tdffd-25 and posV on the card's 0.5 mm scale (100 ticks each), and rc2C and calB on the steel rule.
   - It found none in the other 4. In posP the shortest drag was 287 px; in mz1t there were no ticks inside the margin; in calA and recalA no ruler was found. So this prediction may well miss.
   - If none passes, every part is NOT MEASURED, with the locator's reasons. Only then are marks used, for one fresh run.
2. **Reference dry run** (the planned drags sent by intent): accepted, with spread at most 1 %, and the plane distance within 20 % of thin lens. These are the engine's own limits.
3. **Every G-UX-18 part passes:** entry, accepted check, refused check, size hint, nothing saved, scale card, labels, clear of the screen and steady image.
4. **Panel vs intent.** The accepted check's plane distance on screen is within 0.5 % of the reference dry run's. Run 4 on the old bench gave 0.17 %; the gap is the handles' placement by swipe.
5. **Refused check.** `in_app.reason` reports a disagreement of at least 3 %. The wrong entry is at least 5 % of L2.
6. **Size hint.** The short drag is at most 200 preview px, with "Add drag" disabled. L1 is at least 300 px, with it enabled.
7. **Nothing saved.** The stored calibration's SHA-256 is the same before and after the run, whatever it is at the start.

Predictions 4 and 5 are mine, not gate parts. A miss on any line is reported as a FAIL with its numbers, and nothing is changed and re-run to make it pass.

## Not claimed

The result holds for this bench and this build. A pass on the old bench and this one says nothing about the space between them or beyond them. Twin results do not stand in for the phone.
