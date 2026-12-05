# UX gates

Gates for the app's user interface: the live screen, its controls and the gallery. They are fixed here before the first evaluated run of the redesigned UI and follow the rules of [GATES.md](../GATES.md): a gate passes only on the test phone with its evidence under `docs/evidence/G-UX/`, a failure is reported with that evidence, and no threshold is changed to make a result pass.

## How they are measured

The judge is `python -m holoscope.gates.ux <run-dir>` ([ux.py](../../python/holoscope/gates/ux.py)). A run directory holds, for each audited state and orientation, the window hierarchy from `adb shell uiautomator dump` (`<state>_<orientation>.xml`), a screenshot from `adb exec-out screencap -p` (`<state>_<orientation>.png`) and `meta.json` with the screen density from `adb shell wm density`. One dp is `px × 160 / density`.

Audited states, each in portrait and in landscape:

- `live`: the app just started, Live mode, settings sheet collapsed.
- `sheet`: the settings sheet expanded.
- `mode-<name>`: each of the seven modes selected (Live, Photo, Stack, Super-res, Stitch, Measure, Surface).

Orientation is set with `adb shell cmd window user-rotation lock <0|1>` (the phone's earlier rotation setting is read first and restored afterwards). An interactive node is a node of package `io.github.foadsf.holoscope` that is clickable, long-clickable, checkable or scrollable, or whose class is `android.widget.SeekBar`.

## Gates

**G-UX-1, touch targets.** In every audited state and orientation, every interactive node is at least 48 dp wide and 48 dp high.

**G-UX-2, modes in two taps.** In the `live` state, in both orientations, each of the seven modes has an interactive node whose content description starts with the mode's name, lying fully on screen, so one tap reaches it; after that tap the dump shows the node `selected="true"`. A mode that is not built yet counts as reached when its tab is selected and the screen says it is not available yet; nothing pretends to run.

**G-UX-3, legible text.** Two parts, both must pass.

- Size: every text size the UI sets comes from the design tokens in `ui/Style.java`, and every token is at least 12 sp. A unit test (`UiStyleTest`) checks the tokens and scans the `ui/` sources and `res/` for any text size set another way.
- Contrast: every declared text/background colour pair in `ui/Style.java` has a WCAG 2.x contrast ratio of at least 4.5 : 1, with translucent backgrounds composited over both pure white and pure black (the live image can be either). The same unit test checks it. On the phone, for every node with non-empty text in every audited screenshot, the ratio of the 95th to the 5th percentile of WCAG relative luminance inside the node's bounds, `(L95 + 0.05) / (L5 + 0.05)`, is at least 4.5.

**G-UX-4, portrait and landscape.** In both orientations, for the `live`, `sheet` and `mode-measure` states: G-UX-1 and G-UX-2 pass; every interactive node lies fully inside the screen; no two interactive nodes overlap unless one contains the other; and the `live` state offers the same set of interactive content descriptions in both orientations. The screenshots of both orientations are committed and show the preview upright (the card's ruler numerals read the right way up); that last check is by eye and the evidence says who looked.

**G-UX-5, live rate does not regress.** On the redesigned build, G-LIVE-1 as judged by `python -m holoscope.gates.live` passes (displayed rate ≥ 0.97 × stream rate, display interval p95 ≤ 1.2 × frame period) in two 60 s `live_bench` runs with peaking on: one with the UI in the `live` state and one with the settings sheet expanded and the shake meter running.

**G-UX-6, thumb reach.** In portrait the shutter is at least 64 dp across, its centre in the lower 25 % of the screen height and in the middle half of its width; in landscape its centre is in the outer 25 % of the screen width on the side away from the mode strip and in the middle half of its height. The settings sheet's handle lies in the lower 40 % of the screen in portrait.

**G-UX-7, labels.** Every interactive node in every audited state has a non-empty content description or text, so TalkBack can announce it.

**G-UX-8, haptics.** A shutter tap and a focus lock (end of a focus search, or locking manual focus) each request haptic feedback. Measured on the phone with `adb shell dumpsys vibrator_manager`, which lists recent vibrations with their package: each action adds one entry for `io.github.foadsf.holoscope` within 2 s of the tap. Where the platform's touch-feedback setting is off the app follows it; the run records that setting.

**G-UX-9, orientation follows the phone, not the system lock.** Added 2026-12-04 before its first evaluated run. The UI must read upright however the phone is placed, whether the system rotation lock is on or off, without restarting the camera session. The test phone stays on its stand and is never moved. All four parts must pass.

- A, real gravity: with the system rotation lock on (`accelerometer_rotation` 0, `user_rotation` 0) and then off (`accelerometer_rotation` 1), the app is started in the `live` state. Its window rotation (the dump's `rotation` attribute) equals the rotation the platform's orientation sensor proposes, as read from `adb shell dumpsys window`. The `live` state passes G-UX-1, -2 and -7 and the G-UX-4 geometry checks. A screenshot of each case is committed.
- B, four rotations: with `cmd window fixed-to-user-rotation enabled` and the user rotation set to 0, 90, 180 and 270° in turn, the platform draws the app as if the phone had been turned that way. In each rotation:
  - G-UX-1, -2 and -7 and the geometry checks pass.
  - Every single-line text node is wider than it is tall, so no text is drawn sideways.
  - The central 60 % of the displayed preview (clear of the readouts and the scale bar), turned back into phone coordinates (the screenshot turned clockwise by the display rotation), matches the same crop at rotation 0 with a normalised cross-correlation of at least 0.90. Of the four quarter turns, that one must match best. Together these show the preview stays upright relative to the world.
  - The field of view implied by the scale bar agrees with rotation 0 within 3 %. It is (bar length in µm ÷ bar length in px) × the displayed image's long side in px, from the line the app logs each time it draws a new bar (tag `holoscope.ui`). The µm/px readout agrees within 3 % as well.
- C, no restart: across all of A and B, the event log shows no new `am_create_activity` for the app and the app logs no new camera `opened` line.
- D, live rate: G-LIVE-1, judged as in G-UX-5, passes in a 60 s `live_bench` in the stand's orientation with the system rotation lock on.

Every system setting changed for this gate is read first and restored afterwards; the run log records both values. Keeping the last orientation while the phone lies flat, and the hysteresis between orientations, are done by the platform's orientation listener, which this gate cannot exercise without moving the phone; they stay unmeasured.

**G-UX-10, orientation from gravity.** Added 2026-12-04, after G-UX-9's first run and before G-UX-10's own first run. G-UX-9 stays as written and is reported as measured. That first run showed that part A's reference does not exist on the test stand: the platform's orientation sensor proposes no rotation (`mProposedRotation=-1`) because the phone is tilted too far towards flat for it. G-UX-10 judges the same property against gravity itself.

- On the test phone in its stand, with the system rotation lock on and then off, the app logs its gravity reading (`orient g=gx,gy,gz`, tag `holoscope.ui`, about once a second). The judge takes the last reading before each dump and computes the in-plane angle `atan2(gx, gy)` and the in-plane fraction `hypot(gx, gy) / |g|`.
  - If the fraction is at least 0.2 and the angle lies within 25° of a quarter turn, the dump's window rotation must equal that quarter turn (0, 90, 180 or 270°, with 90° meaning the phone's right edge is up).
  - If the fraction is below 0.2, the phone is too flat to tell, and the window rotation must equal the rotation the app had before.
  - Between those two cases the gate is undecided and fails.
- The same `live` dumps pass G-UX-1, -2 and -7, the G-UX-4 geometry checks, and G-UX-9's no-sideways-text check. A screenshot of each is committed.
- G-UX-9 parts B, C and D are run again on the same build and must pass.

*G-UX-9 retired 2026-12-04, FAIL as measured, text and thresholds unchanged.* Part A has no reference on the test stand: the platform's orientation sensor proposes nothing at the stand's tilt (`mProposedRotation=-1`). Part B's forced rotation letterboxes an app that requests its own orientation instead of turning it. Evidence: `docs/evidence/G-UX/2026-12-04-orientation-g9/`. *G-UX-10 is kept as a component check of the gravity rule only*: on the stand gravity says portrait while the viewer sits at the phone's long side, which no sensor can see. G-UX-11 judges the user-facing behaviour.

**G-UX-11, orientation: pin, then system lock, then gravity.** Added 2026-12-04 before its first run. The rule is:

1. The in-app pin, if set, always wins.
2. Otherwise, if the system rotation lock is on, the system's `user_rotation` applies, and gravity never overrides it.
3. Otherwise gravity decides, as in G-UX-10, keeping the last orientation while flat.

The phone stays on its stand, where gravity says portrait. Every system setting changed is read first and restored afterwards, and the run log records both values. The pin control is tapped through its content description.

- Pin: the pin is cycled to 0, 90, 180 and 270° with the system lock on, then again with it off. In all eight states the window rotation (the dump's `rotation`) equals the pin, and the control shows its badge (`selected="true"`) with a description naming the angle.
- System lock: with the pin on Auto and the lock on with `user_rotation` 3, and then 1, the window rotation is 270°, and then 90°.
- Gravity: with the pin on Auto and the lock off, the window rotation follows G-UX-10's rule from the logged gravity.
- Persistence: with the pin at 90°, the app is force-stopped and started again; its first dump shows rotation 90° and the badge.
- In every state above, the `live` state passes G-UX-1, -2 and -7 and the G-UX-4 geometry checks, and no single-line text node is taller than it is wide.
- The four pinned states with the lock on also have to pass two comparisons with pin 0:
  - Preview: the central 60 % of the preview, turned clockwise by the window rotation into phone coordinates, correlates with pin 0's at ≥ 0.90, and that quarter turn matches best of the four.
  - Scale: the scale bar's field of view and the µm/px readout agree with pin 0 within 3 %.
- No restart: from the first camera open (the capture waits for it and records its time) through every state except the deliberate restart, the event log has no `am_create_activity` for the app and the app logs no new camera `opened` line.
- Live rate: G-LIVE-1, judged as in G-UX-5, passes in a 60 s `live_bench` with the pin on Auto, the lock on and `user_rotation` 3 (the test bench's setting).
- World, added 2026-12-04 after run2 and before this part's first run. Replaced twice before any run: first the desk-photo layout, then a check of the photo pipeline alone and of the viewer's seat. The live preview must be a window: what appears on the physical screen matches the scene below it in orientation, whatever the viewer's seat and whatever the UI rotation. The pin comparison above only shows that the states agree with each other, so this part judges the displayed image against gravity.
  - Reference photo: a photo of the bench that records gravity (the scale work's capture, PR #4), fitted with `python -m holoscope.calib <photo> <truth> --pose`. That fit gives the card plane's normal in the photo's camera frame from the image's perspective alone. The photo's gravity, in the device frame, is recovered from its recorded camera-frame gravity through the documented transform (docs/MEASURE.md).
  - Registration: in each of the eight pinned states (0, 90, 180 and 270°, lock on and off) and in the bench state (pin on Auto, lock on, `user_rotation` 3), the screenshot is turned into the device's natural frame by the window rotation. The central 60 % of the displayed preview is compared with the photo at the same scale, in all four quarter turns. The best turn must be unique, at NCC ≥ 0.70 with a margin of at least 0.2 over the next. It gives the turn φ from photo pixels to the glass.
  - Window: the plane normal, carried from the photo's pixel axes onto the glass by φ (camera z is the device's −z), must be within 5° of the photo's gravity in device coordinates, sign included, in every state. On the stand gravity is tilted about 16° from the screen normal, so a display 90° off gives about 22–24° and a sign error about 32°. The scale work reported 1.6° between this photo's own normal and gravity before this part was written.
  - Negative control: the same judge, given each screenshot turned a further 90°, must fail the window check.
  - The live gravity logged by the app at each state is reported next to the photo's, so a moved bench shows up. The screenshots are committed.

*Superseded 2026-12-04 by Foad's layout decision ("the phone is in positive pitch portrait mode … the UI should not be in the landscape mode … the capture button should seldom be at the top of the phone"), relayed by the coordinator.* The layout is now fixed to the phone in portrait, and only labels, icons and readouts turn. Three gates test the earlier design, so they are kept as written and as measured, and are no longer evaluated on later builds:

- G-UX-11's pin, system-lock, gravity and persistence parts, which expect the window to rotate. Last measured PASS in run3 of `docs/evidence/G-UX/2026-12-04-orientation-g11/`.
- G-UX-4's landscape clauses.
- G-UX-6's landscape clause.

G-UX-11's world part stays in force. G-UX-12 judges the new design.

**G-UX-12, portrait layout with turning labels.** Added 2026-12-04 before its first run. The states are G-UX-11's nine: the pin at 0, 90, 180 and 270° with the system lock on and then off, and the pin on Auto with the lock on at `user_rotation` 3. There are also two Auto states: lock on at `user_rotation` 0, and lock off. They are captured the same way, on the phone on its stand. Before the states, one photo of the bench is taken through the app (the `photo` intent), so that the gallery button shows its thumbnail. In every state:

- Layout: the window rotation (the dump's `rotation`) is 0. The shutter's centre lies in the lower 25 % of the screen height and in the middle half of its width. G-UX-1, -2 and -7 pass.
- Turn: the app logs the turn it gives labels, icons and readouts (`turn=` in its `orient` line, tag `holoscope.ui`). The turn equals the pin when the pin is set, and gravity's choice under G-UX-10's rule when it is on Auto (0 on the stand). The µm/px readout's node is taller than it is wide when the turn is 90 or 270°, and wider than it is tall when the turn is 0 or 180°.
- Preview: G-UX-11's world part passes.
- Thumbnail: the gallery button's inscribed square (70 % of its diameter) is compared with the central square of the displayed preview spanning 70 % of the image width, in all four quarter turns and at the same scale. The zero turn must correlate best, at NCC ≥ 0.70 with a margin of at least 0.2.

After the states, the gallery and that photo's full-screen view are captured in the same way.

- Gallery grid: the photo's cell, inner 80 %, is compared with the matching central region of the preview, with the same correlation rule.
- Full-screen view: the central square spanning half the screen width is compared with the central square spanning half the preview image width, with the same rule.

- Full-screen view against the grid, added 2026-12-04 after run4 and before its own first evaluation. This check establishes orientation only. The full-screen clause above stays as written and is judged as written. Both views render the same photo file under the same light, so lighting cannot separate them.
  - Compared: the full-screen view's central square, of side S × (screen width ÷ cell width), against the grid cell's central square of side S = 80 % of the cell's shorter side. That is the same part of the photo at the same scale (both fit the photo's width).
  - In all four quarter turns, the zero turn must correlate best, at NCC ≥ 0.70 and with a margin of at least 0.3 over each of 90, 180 and 270°.

Negative controls, both of which must fail:

- the layout check, applied to run3 of G-UX-11 (the build whose layout rotates);
- the thumbnail, gallery, full-screen and full-screen-against-grid checks, with each crop turned a further 90°.

Every system setting changed is read first and restored afterwards, and the run log records both values. The screenshots are committed.

**G-UX-13, every gallery cell in the accessibility tree.** With at least four photos in the app's folder, the capture opens the gallery from Live by its button and takes a uiautomator dump and a screenshot. Then it taps the centre of the first cell node and dumps again. Judged by `python -m holoscope.gates.ux <run> --g13`. All of these must pass:

- **Lattice.** Under the GridView node, the image nodes whose content description ends in `.png` form a complete row-major lattice from the grid's top-left.
  - The columns are the distinct left edges of those nodes, within 2 px, and c is their count.
  - The first node in tree order has the smallest left and the smallest top.
  - Every row but the last has c nodes, in tree order, with no gaps.
- **Tap.** Tapping the first node's centre opens the full-screen view. The second dump has a text node that starts with the first node's content description.
- **Labels.** G-UX-7 passes in the gallery state.

Negative control, which must fail: the same lattice check applied to `gallery.xml` of G-UX-12 run4 (`docs/evidence/G-UX/2026-12-04-portrait-g12/run4-torch-no-overlays/`), from the build merged as 5cb56bf.

**G-UX-14, the Measure readout follows the engine without a touch.** Run on a build that has a measure engine set. The capture starts the app with a focus search, waits until it ends, then taps the Measure tab, and touches no measure handle from then on. The readout is the node whose content description starts with "Length". Judged by `python -m holoscope.gates.ux <run> --g14`. Both parts must pass:

- **Untouched.** The dump 3 s after the Measure tap shows a length: a number followed by µm or mm. The only exception is when the screen's own scale readout says "Scale unknown" in that dump; then the readout must not show a length.
- **Follows zoom.** The capture opens the settings sheet, reads the zoom Z1 from the Zoom slider's description and closes the sheet, then dumps: that readout is L1. It opens the sheet again, drags the Zoom slider to the middle of its track, reads Z2 and closes the sheet. The dump 2 s later shows L2.
  - (L1 / L2) / (Z2 / Z1) must be within 10 % of 1.
  - If Z2 / Z1 < 1.5, the zoom did not change enough to test, and this part is reported as not measured, not as a pass.
  - (Amended before the first run: a double tap through `adb input` cannot be timed reliably, so the capture uses the slider.)
  - (Amended after run 2; the thresholds are unchanged. On API ≥ 30 the slider keeps its value in the state description, which uiautomator does not dump, so Z is read from the value text shown in the slider's row. A failed dump counts as not captured. Run 1 and run 2 are reported as measured.)
- (Amended after run 3, before run 4, instrument only; the parts and thresholds are unchanged.)
  - **Why.** Since G-SCALE-0's tiers, the engine gives a length only when the scale tier is CALIBRATED. Autofocus moves the focus away from the calibrated setting, so after a focus search the readout shows a refusal and the zoom part cannot be measured.
  - **New setup.** In place of the focus search, the capture sets the focus by hand to a calibrated setting with the sheet's Focus slider, which turns autofocus off. It taps the slider and reads the focus back from the screen's focus readout, given to 0.01 D, until it is within the calibration's match (±0.02 D). If that is not reached, the run is reported as not measured.
  - **What is tested.** Only that the readout follows the engine and the zoom. No accuracy is claimed: the scene need not be in focus at that setting.
  - A run queued with the old setup was stopped before it took the phone, so nothing was captured with it.

Negative control, which must fail at least one part: the same capture on the measure engine's own build, without this change.

**G-UX-15, the settings sheet, the scale bar and the level turn with the labels.**

Setup:
- States: pin 0, 90, 180 and 270°, with the layout fixed (G-UX-12).
- The capture lights the bench with the app's torch, runs a focus search, and then sets each pin with the pin button.
- In each state it takes a dump and a screenshot of Live, and then of the open sheet.
- It taps the Peaking toggle by its node's centre, dumps, and taps it again to restore it.
- The app logs the scale bar's pill and the level's text as screen rectangles, with the turn.
- Judged by `python -m holoscope.gates.ux <run> --g15`.

"Upright" below means this: the crop, turned back by each quarter turn and resized to the pin-0 crop, correlates best with the pin-0 crop at zero turn, with NCC ≥ 0.70 and a margin of at least 0.2 over each other turn.

All parts must pass in every state:

- **Scale bar.** The pill lies inside the image area. Its centre is in the viewer's bottom-left quarter of the image area, and its long side runs along the viewer's horizontal. The pill crop is upright.
  - With no scale bar at pin 0, which happens when the scale is unknown, this part is reported as not measured.
- **Level.** The level's centre is in the viewer's top-right quarter of the image area, and its box overlaps neither the readout block nor the pin's node. The level's text crop is upright.
  - When the logged text differs from pin 0's, that state's upright check is not measured.
  - (Amended after run 2; the thresholds are unchanged.) "The logged text" is the text on screen in that state's screenshot:
    - The capture writes "capture begin" and "capture end" markers to the app's log around every screenshot.
    - The text is taken from the last level line before the begin marker.
    - A level line between the two markers means the text changed during the shot, and that state's upright check is not measured.
    - Run 2 took the last level line in the whole log, which the level logged at most once a second. At 180 and 270 that line said 16.0° while pin 0's screenshot showed 16.1°, so the check compared different digits. Runs 1 and 2 are reported as measured.
- **Sheet.** With the sheet open:
  - every SeekBar node is wider than tall at 0 and 180°, and taller than wide at 90 and 270°;
  - every sheet node lies inside the screen, and G-UX-1 and G-UX-7 pass;
  - the "Find focus" node's crop is upright;
  - tapping the Peaking node's centre flips its content description between on and off, and the second tap flips it back.

Negative controls, each of which must fail:

- the sheet's SeekBar check, on main 33f55c5's build at pin 90;
- every position and upright check, judged with the turn taken 90° further than the logged one.

**G-UX-16, a new user is told what the scale means and how to calibrate.**

Background: G-SCALE-0 gives every live frame a tier. CALIBRATED means lengths are measurements. APPROX means a "≈" guide from the lens. UNKNOWN means no scale at all, and it comes with a reason. On its own, the readout shows only "Scale unknown", "≈ … µm/px" or a plain value.

Setup:
- The capture never resets the phone's calibration.
- It reaches the three tiers with the sheet's Focus slider, set and read back as in G-UX-14 (amended before run 4): 8.5 D (calibrated: CALIBRATED), 9.0 D (APPROX) and 0 D (∞: UNKNOWN). If a tier is not reached, that part is reported as not measured.
- "First run" means that the app's onboarding preference has been removed with `run-as`, the app's own data, before the app starts.
- Judged by `python -m holoscope.gates.ux <run> --g16`.

Parts:

- **First run.** The app starts on a first run with autofocus, as every start does. Until autofocus locks, and wherever it locks outside a calibrated focus, the tier is not CALIBRATED. The dump 5 s after Live shows a card. If the readout in that dump shows a calibrated scale, this part is reported as not measured.
  - The card has a line for the current tier, in the words of the table below and matching the readout in the same dump, followed by the tier's reason.
  - It has a "How to calibrate" text, and a "Got it" control.
  - Tapping "Got it" removes the card. After the app is stopped and started again, the card does not show by itself.
- **Each tier.** At each of the three focus settings, tapping the scale readout shows the card. Its tier line must match what the readout shows in the same dump:

  | Readout | Card line starts with |
  |---|---|
  | "Scale unknown" | "No scale" |
  | starts with "≈" | "Approximate scale" |
  | anything else | "Calibrated scale" |

  - At ∞, the line also carries the reason "focus at infinity".
- **Labels and reach.** In every dump with the card, G-UX-1, G-UX-3 and G-UX-7 pass, and the scale readout's node is at least 48 dp high.

Negative control, which must fail: the each-tier part on main 7fee8cb's build, where tapping the readout shows no card.

**G-UX-17, the camera stays open when an intent reaches the running app.** Background: an intent delivered to the running activity (an `am start` with an action, as the bench and the emulator CI send) pauses and resumes it. On main 55ae10c the pause closes the camera and the resume opens it again, which is G-UX-11's no-restart failure. Closing on a real stop, going to the background or the screen going off, must stay.

Setup:

- The phone is on its stand, with the pin on Auto and the bench rotation settings (`accelerometer_rotation` 1, `user_rotation` 0), read before and after.
- The app's log (tags `holoscope` and `holoscope.ui`) and the event log are streamed to files from before the start, as in G-UX-11.
- The app is force-stopped and started. The capture waits for the first camera `opened` line, then 3 s.
- Judged by `python -m holoscope.gates.ux <run> --g17`.

Parts, all must pass:

- **Intents.** Five intents are sent to the running activity, 4 s apart, with distinct `run_id`s: `--es action probe` three times, `--es action live_bench --ei seconds 10` once, then `probe` once more.
  - The event log shows a `wm_new_intent` (or `am_new_intent`) for the app after each send. If fewer than five are seen, this part is not measured.
  - From the first open until 15 s after the last send, the app logs no new camera `opened` line, and the event log has no `am_create_activity` for the app.
  - Each of the five `run_id`s has its report written (the app's "report_<run_id>.json written" line), and no report's status is "failed".
- **Background.** The Home key is sent, then after 5 s the app is brought back with `am start` and no action. The first camera `opened` line after Home must come after the return.
  - If the return logs no `opened` line within 20 s, this part fails.
- **Screen off.** `KEYCODE_SLEEP` is sent, then after 5 s `KEYCODE_WAKEUP`; the app shows over the lock screen. The first camera `opened` line after the sleep must come after the wake-up.
  - If the wake-up logs no `opened` line within 20 s, this part fails.
- **Labels.** The `live` dump after the last part passes G-UX-1, -3 and -7.
- **Camera taken while paused** (added 2026-12-05 after run 1, before this part's first run; the parts above are unchanged). Since the camera now stays open while the app is paused, another app can take it then.
  - Step: after the Intents part, the phone's own camera app (the activity that `android.media.action.STILL_IMAGE_CAMERA` resolves to) is started over the running app. After 5 s, `dumpsys media.camera` is saved. After 5 s more, the app is brought back with `am start` and no action, and 5 s later a `--es action live_bench --ei seconds 5` intent is sent.
  - Measured only if the camera service's event log in the saved `dumpsys media.camera` has an `EVICT` line naming the app's package, stamped after the camera app's start: the camera was taken from the app, not closed by it first. Otherwise this part is reported as not measured, with what that log shows.
  - Passes when, from the camera app's start to the bench report: there is no crash or ANR for the app in the event log (`am_crash`, `am_anr`), the app logs a camera `opened` line after the return, and the bench's report has status "ok" with at least 50 drawn frames (`live.frames`).
  - Not covered by this part: an app that stays visible while it is paused, as in split screen. On the test phone (Android 13) split screen cannot be entered from the shell without changing a system setting.

- **Camera refused** (added 2026-12-05 after run 2, before this part's first run, after the API 21 emulator job of e0ab521 left an action with no report). Every action must still end with a report when the camera fails.
  - Step: after "camera taken while paused", `cmd media.camera set-uid-state io.github.foadsf.holoscope idle` is run, so the camera service refuses the app. Then `photo`, `focus_search` and `live_bench --ei seconds 5` are sent one after another. Each is sent when the previous report is written, or after 75 s. Then `cmd media.camera reset-uid-state io.github.foadsf.holoscope` is run, and 5 s later `live_bench --ei seconds 5` is sent.
  - Measured only if the command is accepted and at least one of the three actions sent while refused does not end "ok" or the app logs a camera error; otherwise this part is reported as not measured.
  - Passes when each of the three actions writes its report within 75 s of its send (either status), the final bench reports "ok" with at least 50 drawn frames within 75 s, and there is no `am_crash` or `am_anr` for the app.
  - The uid state is reset in every case, also when the capture fails.

Negative control: the Intents part, on main 55ae10c's build, must fail. No build at hand fails the "camera taken while paused" part; it is a regression check. For "camera refused", e0ab521's build is run as a control, and its result is reported as measured. It is not required to fail: its API 21 failure came from a dead camera service, which a refused uid may not reproduce.

**G-UX-18, calibrating the scale from Measure mode.** Background: G-SCALE-4 (docs/GATES.md, #55) decides whether drags on a ruler in view, each with its entered length, make a calibration. This gate covers the screen around it. On the phone every check is a dry run; nothing is saved until Foad says so.

Setup:

- The card with its ruler is in view on the stand. The focus is set by hand to the focus of the scale lead's accepted dry runs, and read back as in G-UX-14 run 4.
- The segments are those dry runs' ends, in buffer coordinates; the evidence names the file they came from.
- The capture moves each Measure end point onto a segment's end by a swipe on its handle node. The app logs both end points on every drag end (`measure a=… b=…`), and the judge takes the positions from that log.
- The app's stored calibration (`shared_prefs/calibration.xml`, read with `run-as`) is hashed before and after the run.
- Judged by `python -m holoscope.gates.ux <run> --g18`.

Setup on a moved bench (added 2026-12-05, before the first run after Foad moved the phone; the parts below are unchanged). Earlier benches are training data, and this one is held out. Nothing positional from an earlier bench is used: the focus, the segments, the lengths and the screen points are found again by the steps below, which were committed before any reading on the new bench.

- **Focus.** The capture first takes a photo with the app's focus search (`--es action photo --ez focus_search true`). The report's `focus_search.peak_diopters`, rounded to 0.01 D, is the manual focus, set and read back as in G-UX-14 run 4.
- **Ruler.** That photo goes to `holoscope.calib.locate_rulers`, with the prior scale 1000 / D / f px from the photo's own metadata.
  - The locator finds tiles whose spectrum has one grating peak near 0.5 or 1 mm at the prior scale. It refines each group's line to the band where the ticks cross it, and keeps the stretch along it where the pitch holds. It then numbers the ticks with `ruler_ticks` and its 1-D projective model. The pitch is named 0.5 or 1 mm by the prior, within 0.8–1.25 of it.
  - The ruler used is the first, in the locator's order (most ticks first), that `g18_ruler_problems` passes: at least 30 mm usable at least 5 % of the frame from its edges, fit rms at most 0.1 of the pitch, at least 80 % of the ticks the span implies, and its shortest drag at least 300 preview px.
- **Drags** (`holoscope.calib.plan_drags`).
  - All three start on the tick 1 mm in from the first usable tick. S is the usable span less 2 mm. The lengths are L3 = floor(0.9 S) mm, L2 = round(8/9 L3) and L1 = round(7/9 L3). They take the place of 35, 40 and 45 mm in the parts below, and every end is on a tick.
  - The refused check enters L2 + max(2, ceil(0.05 L2)) mm for the L2 drag, in place of 42 mm.
  - The size hint's short drag ends min(0.5, 200 px / L1's preview px) of the way along L1.
- **No ruler.** If no ruler passes, every part is reported as not measured, with the locator's reasons. Then, and only then, two points along a ruler's ticks may be marked by hand in that run's photo for a fresh run (`--g18-marks`). The marks say where to look and nothing more: the band, the angle, the pitch, the ticks, the fit, the limits and the drags all come from the same steps.
- Nothing here is tuned after a reading on the new bench. A miss is reported as a FAIL with its numbers.

Parts:

- **Entry.** In Measure mode a node described "Calibrate scale" exists; no such node exists in Live mode.
  - Tapping it shows a panel with: the length control (a node whose description gives the length in mm, with controls to lower and raise it), "Add drag", "Check", "Save" and "Cancel".
  - With the panel open, both handles lie in the image area and do not overlap the panel.
- **Accepted check.** Three drags on the segments, entered as 35, 40 and 45 mm, then "Check". The lengths are set with the length control and read back from its description.
  - The panel shows a line starting "Check passed" with a plane distance.
  - The report written for that check has action "calibrate", and an `in_app` block with accepted true, dry_run true, saved false and drags 3.
  - The plane distance on screen equals `in_app.height_mm` to the digits shown.
  - If `in_app` refuses these drags (the bench or the placement may have moved), this part is reported as not measured, with the reason.
- **Refused check.** The same three drags with the 40 mm one entered as 42 mm, then "Check".
  - The panel shows "Not calibrated: " followed by exactly the report's `in_app.reason`.
  - The report has accepted false and saved false.
- **Size hint.** With the end points placed less than 300 preview px apart, the panel shows the drag's px and "Add drag" is not enabled. On a segment of 300 px or more it is enabled. This is a hint only: the engine's refusal decides.
- **Nothing saved.** No report of the run has `in_app.saved` true, and the stored calibration's hash is the same before and after.
- **Scale card.** The G-UX-16 card's how-to text names Measure and "Calibrate scale", and no longer says that calibration runs from a computer.
- **Labels.** G-UX-1, -3 and -7 pass in every dump with the panel open.
- **Clear of the screen** (added 2026-12-05 after run 1, before its first run; the parts above are unchanged). Run 1 passed every part above, but its screenshots show the panel under the screen's top readouts. The title, the length control and part of the status were covered, and the scale readout's pill lay over the "−5 mm" control.
  - In every dump with the panel open, the panel's box overlaps no other visible node of the app, except its own children and the handles' line.
  - The box is the union of the title, the length control, the "Add drag"…"Cancel" controls and the status text.
  - The other nodes include the readouts, the level, the pin control and the scale bar.
- **Steady image** (added 2026-12-05 after run 3, before its first run; the parts above are unchanged). In run 3 the image area gave way to the docked panel and moved again on every "Add drag" as the panel grew. The picture and both handles jumped while a person was placing the next drag.
  - The image area's box is the bounds of the gesture layer ("Drag up or down to focus"). It must be the same as in the "panel" dump in every other dump with the panel open: hint-short, hint-long, and for both checks the start dump, the dump after each "Add drag", and the dump after "Check".

Negative control: the Entry part, on #55's build (13d10a1), must fail. For "Clear of the screen", run 1's fix build (9324985) is the control and must fail. For "Steady image", run 3's build (7c194e2) is the control and must fail.

**G-UX-18b, the calibration panel with the focus as a precondition, and its screen parts apart from the ruler.** Added 2026-12-05 after G-UX-18's first run on the moved bench was NOT MEASURED, because the focus search reported the end of its sweep as a peak. G-UX-18, its parts and its results stay as they are.

Ruler parts: the accepted check and the refused check with a wrong length on the ruler. They are set up as in G-UX-18's "Setup on a moved bench", with one addition. Each counts as measured only when the focus search returns a peak inside its sweep, and its report says so; the search is the lead's fix in #62 (G-SCALE-0 d). Otherwise it is NOT MEASURED.
- The locator takes its focus from that search; nothing else in the setup changes.
- The bench of 2026-12-05 afternoon has been seen for these parts, so they are scored once, on the next bench Foad sets up, after #62 has landed.

Screen parts: these need no ruler and no focus, so any bench serves. Every point is a fixed buffer point, the same on every bench. The drags start at (0.30, 0.50) and end at (0.70, 0.50). The short drag goes from (0.45, 0.50) to (0.55, 0.50).
- **Entry.** As in G-UX-18.
- **Length entry.** The panel opens at 10 mm. Tapping +5, +1, −1, −5, −5, −5 and −5 in turn, the length control's description reads 15, 16, 15, 10, 5, 1 and 1 mm: the length never goes below 1 mm.
- **Size hint.** On the short drag, 0.1 of the frame's width, "Add drag" is not enabled. On the long one, 0.4 of the width (at least 300 preview px on a preview 750 px or more wide), it is enabled.
- **Refusal shows its reason.** Three drags on the long points, entered as 10, 10 and 12 mm, then "Check". The panel shows "Not calibrated: " followed by exactly the report's `in_app.reason`. The report has accepted false, saved false, dry_run true and drags 3.
- **Nothing saved, scale card, labels, clear of the screen and steady image.** As in G-UX-18, over this run's dumps with the panel open. Steady image uses the "panel" dump as its reference.
- **Rotation.** With the panel open and the length set to 16 mm, the pin is set to 90, 180 and 270 degrees, then back to Auto. In each dump:
  - the window rotation is 0, so the portrait layout holds;
  - "clear of the screen" and G-UX-1, -3 and -7 pass;
  - the length control still reads 16 mm.
  - The panel's own text does not turn with the pin; that is a known limitation, not part of this gate.

Negative control: the build of main eb84451, which has no panel. Entry must fail on it.

**G-UX-19, Measure measures in pixels until the scale is calibrated.** Added 2026-12-05 before its first run. Background: the measure engine exists (#28, #36), and G-SCALE-0 lets it give a length only on a CALIBRATED scale. Otherwise the readout showed only the refusal, which reads as if Measure does nothing. A pixel count needs no scale. The "not yet" card is kept for modes whose feature does not exist.

Setup:

- The phone is on its stand, with the pin on Auto and the bench rotation settings (`accelerometer_rotation` 1, `user_rotation` 0), read before and after. Portrait only.
- The capture never changes the phone's calibration. The app is force-stopped and started; it starts with autofocus, as every start does. After 8 s the capture taps the Measure tab and dumps 3 s later (`m1`, with a screenshot).
- It then drags the end point handle (content description "Measure end point") by (+150, +250) view px with `input swipe` over 800 ms, and dumps 2 s later (`m2`).
- The readout is the node whose content description starts with "Length". Its text is split into lines.
- If the readout in `m1` shows a length (a number followed by µm or mm), the scale was calibrated at that focus, and the run is reported as not measured.
- Judged by `python -m holoscope.gates.ux <run> --g19`.

Parts, all must pass:

- **No "not built" card.** In `m1`, the Measure tab's content description does not contain "not yet available", and no node's text contains "not built" or starts with "Measure · Not yet" (the card's title), ignoring case. The tabs of modes that are not built keep their "not yet available".
- **Pixels.** In `m1` and `m2`, the readout's first line is a whole number followed by " px", and no line of the readout has a length in µm or mm.
- **Pixels follow the handles.** The view distance between the two handles' centres (from their bounds) is d1 in `m1` and d2 in `m2`; the readouts give p1 and p2. (p2 / p1) / (d2 / d1) must be within 3 % of 1. The buffer is drawn at one scale on both axes, so pixel counts are proportional to view distances. If d2 / d1 < 1.3, the drag did not move the handle enough, and this part is reported as not measured.
- **Reason and how-to.** In `m1`, the readout's second line is the engine's reason and starts with "no scale", "no measurement" or "measurement library". Its last line starts with "How to calibrate" and names "Calibrate scale". In `m1`, a control labelled "Calibrate scale" (G-UX-18's entry) is on screen, so the line points at something that is there.
- **Labels.** `m1` and `m2` pass G-UX-1, -3 and -7.
- **Clear of other text** (added 2026-12-05 after run 1, before this part's first run; the parts above are unchanged). Run 1 passed every part above, while its screenshots show the exposure readout over the pixel count and the level over the readout's end.
  - In `m1` and `m2`, the readout's bounds must not intersect the bounds of any other node that shows text or has a content description. Nodes whose bounds contain the whole readout (the screen's layers) are exempt.
  - The level draws no node in the dump, so the judge cannot see it. Each run's README says, from the screenshots, whether the readout is clear of it.

Negative control, which must fail the Pixels part: main a903209's build, where the readout shows only the reason.

Not covered: landscape and the pins; a calibrated scale (G-UX-14 covers the length then); how far the pixel count is from the photo's pixels (it counts preview buffer pixels, not photo pixels).

**G-UX-20, the gallery shows the user's captures, with the test output behind a toggle.** Added 2026-12-05 before its first run. Background: most captures on the test phone are automated test output (intents), and the gallery listed them all. The lead's change adds a top-level "source", "user" or "automated", to every report.

Rule under test: a capture's report (`report_<run>.json`, where `<run>` is the capture's name between `photo_` and the extension) decides by its top-level "source". With no report, or no such field, the capture counts as the user's only if its name is `photo_yyyymmdd-hhmmss.png` or `.jpg` (the UI shutter's).

Setup:
- The phone is on its stand, with the pin on Auto and the bench rotation settings (1 and 0), read before and after.
- The capture lists the app's folder with `ls`, and reads each `photo_*` file's report with `cat`. The judge applies the rule in Python, apart from the app, which gives the expected user set U and test set T.
- The app is force-stopped and started. The capture opens the gallery with its button and waits 3 s, then dumps (`grid`). It taps the first cell and dumps after 3 s (`viewer`), then goes back.
- It taps the toggle and dumps after 2 s (`grid-all`). It taps the first cell and dumps after 3 s (`viewer-all`), then goes back twice.
- The app's `holoscope.ui` log is saved, and the folder is listed again at the end.
- If U has fewer than one photo or T fewer than ten, the run is reported as not measured. Fewer than 90 captures in all is not "the full gallery".
- Judged by `python -m holoscope.gates.ux <run> --g20`.

Parts, all must pass:

- **User captures by default.** In `grid`, the title reads "Captures · |U|", the toggle reads "Show test captures (|T|)", and every cell's name (its content description) is in U. If |U| ≤ 6 (all on screen), the cells' names must equal U.
- **Toggle.** In `grid-all`, the title reads "Captures · |U| + |T|" and the toggle reads "Hide test captures (|T|)". Its first cell, the newest capture in the folder, is the newest file of U ∪ T by modification time; a GridView may leave the first cell out of the tree, so it is placed as in G-UX-13.
- **Newest opens within a second.** In each view, the app's log has a "gallery open" line for the first cell's photo, then a "gallery shown" line within 1000 ms. Each viewer dump has the photo's name on screen.
- **Nothing deleted.** The folder's listing at the end has every file of the first listing.
- **Labels.** `grid` and `grid-all` pass G-UX-1, -3 and -7.

Negative control, which must fail "user captures by default": main 870e5a1's build, which lists every capture and has no toggle.

Not covered: captures from before the field whose names match the shutter's pattern but came from an intent. The rule counts them as the user's, which this gate accepts.

**G-UX-20b, the same gate on main after #68 and #70.** Revised 2026-12-05, before its first run on the rebased build. G-UX-20's run 1 stays as it was.

Why the rule changed under the gate:
- #68 made the gallery list Stitch mosaics (`stitch_<run>.png`) as captures.
- #70 made a shutter RAW or HDR shot save its preview as `photo_<run>_raw.png` or `_hdr.png`, and Surface saves `photo_<run>_height.png`.

Under G-UX-20's rule, such a preview has no `report_<run>_hdr.json`, so it would be test output even when its run is the user's.

The revised rule (app and judge):
- Captures are `photo_*` and `stitch_*`, `.png` or `.jpg`.
- A capture's report is `report_<id>.json`, where `<id>` is its name between the first `_` and the extension. If that report is missing, `<id>` loses its trailing `_part`, one part at a time, longest first.
- The shutter-name fallback and the parts are unchanged.
- The capture (`ux_audit.py --g20`) reads each capture's report this way, and the judge counts `stitch_*` cells.

**G-UX-20c, the same gate on main after #71.** Revised 2026-12-05, before any run against it. G-UX-20b's run passed at 32bd325, on main 4f0ad8c.

- #71 made the gallery list super-res results: `sr_<run>.png`, but not their `_single.png` comparisons.
- The test phone had two such results (`sr_sra0.png`, `sr_sra1.png`) at G-UX-20b's run. G-UX-20b's judge does not count them, so on main after #71 its counts would differ from the app's by those two.
- The revision: super-res results are captures too, with their report found as above. The parts are unchanged.

## Not covered by these gates

The emulator CI (G-CRASH-1 on API 21, 24, 29, 34 and 35) must stay green on every UI change; it drives the app by intent, not by touch. Ease of use for real people is not measured here: these gates are necessary, not sufficient.
