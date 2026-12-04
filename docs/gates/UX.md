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
- World, added 2026-12-04 after run2 and before this part's first run. The pin comparison above only shows that the states agree with each other. This part checks the camera-to-phone transform against the world. (A first version compared against a desk photo; it was replaced before any run because that photo does not show what the camera sees.) Both checks must pass:
  - Transform: take a photo of the current bench that records gravity (the capture of the scale work, PR #4) and fit it with `python -m holoscope.calib <photo> <truth> --pose`. That fits the card plane's normal from the image's perspective alone. The angle between that normal and gravity, mapped into the camera frame through the standard `SENSOR_ORIENTATION` transform (docs/MEASURE.md), must be at most 5°.
    - On the stand gravity is tilted about 16° in the camera frame, so a transform 90° off would give about 23° and a sign error about 32°. Card flatness and accelerometer bias are expected to stay within a few degrees.
    - The threshold is set from that separation. The scale work had already reported 1.6° for this bench before this part was written.
  - Preview: in the bench state (pin on Auto, lock on, `user_rotation` 3), the central 60 % of the preview, turned into phone coordinates as in the pin comparison, is compared with that photo turned clockwise by `SENSOR_ORIENTATION` (the transform the photo was checked with). Both are reduced to the same scale. Of the four quarter turns, the zero turn must correlate best, at ≥ 0.70. That shows the preview uses the same transform.
  - Upright for the viewer: Foad's bench photo is used only to tell which edge of the phone faces him. It is not committed. In the photo the nav bar and USB cable are on his left and the top edge on his right, with the screen towards him, so the phone's right side (portrait terms) is nearest him. In the bench state the UI must draw with its top along the phone's left side, the edge away from him: the dump's window rotation is 270°, whose top edge is the phone's left side.
  - The screenshot of the bench state is committed. A failure of the transform or preview check means the buffer rotation is wrong. A failure of the upright check means the screen's rotation does not match the viewer's seat.

## Not covered by these gates

The emulator CI (G-CRASH-1 on API 21, 24, 29, 34 and 35) must stay green on every UI change; it drives the app by intent, not by touch. Ease of use for real people is not measured here: these gates are necessary, not sufficient.
