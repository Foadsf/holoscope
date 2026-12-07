# HUD drawing without allocation, ripples kept (issue #123, part 1)

Issue #123 lists HUD polish and frame-time items. This part takes the ones that can be checked mechanically or on the phone:

- **DrawAllocation.** Lint found two allocations in `onDraw` (`LevelView`, `ScaleBarView`: a location array each). `StitchOverlay` made a `RectF` per tile per draw, which lint does not see because a helper made it. `PreviewRenderer` rebuilt its quad from new arrays every GL frame. Lint's `DrawAllocation` is now an error, so lintGate fails on a new one. The first commit (draft PR #167) added the check alone, to show it red on main's code.
- **Content description in `onDraw`.** `ScaleBarView` set its TalkBack text while drawing. It now sets it when the value, the turn or the layout changes.
- **Ripples.** `Chip`, `ModeStrip` and the settings button made a new `RippleDrawable` on every refresh, so the tap that changed the state lost its ripple with the old drawable. `Style.setPressable` keeps the drawable and changes only its fill.

Claim checked and found false on the SM-N950F: "proportional digits jitter". Its UI dumps from earlier runs show the focus readout at the same width for `Focus 0.27 D`, `Focus 0.59 D` and `Focus 1.24 D` (305 px each), so the phone's font already has tabular digits. No `tnum` change is made in this part.

Left for later parts of #123: halos and card borders, the status banner's fade and severity, the top pills' heights, and the icons.

## Predictions (committed before the CI run of the fix and before the phone run)

| Check | Main (A: the display build b2d4477) | Fix (B) |
|---|---|---|
| CI lintGate, first commit (the check alone, main's code) | fails: DrawAllocation at `LevelView.java:90` and `ScaleBarView.java:111` | — |
| CI, all jobs | — | pass |
| Phone: tap the Photo tab from Live, screen recording, tab region (`ripple_frames.py`) | the tab is flat at its final level by the first frame after the change: ripple ≤ 40 ms | the level stays more than 3 grey levels off its final value for ≥ 100 ms after the change (the ripple fades on the new fill) |
| Phone: Stitch, one tile taken (one screenshot each) | the yellow target frame and the tile map are drawn; status "tile 1 of 9 taken" | the same |
| Phone: Live, clickable controls (uiautomator) | — | the same bounds as A; a scale bar's description, if A shows one, is the same text |
| Phone: logcat | — | no crash; `level turn=` lines in the same format as A |

The phone is locked on its bench; the gallery is not measured.

## Results, run 1 (SM-N950F, API 33, locked, portrait, rotation 1/0 before and after, 98 s, battery 23.4–24.6 °C)

In `run1-a-b2d4477-b-2d3b68a/`:
- **CI lintGate on the check alone** (run 47719116553): failed with `Lint found 2 errors` and `LevelView.java:90 … [DrawAllocation]`. Prediction met.
- **Ripple, A:** not measured. The recording was cut before the phone finished writing it (`moov atom not found`): an instrument failure, not a result.
- **Ripple, B:** prediction not met. With `input tap` (press and release within milliseconds), the tab's level went from 20.6 to 184.9 in one frame. It then rose at most 2.4 grey levels over about 150 ms, then settled: never more than 3 levels off. A press this short leaves little ripple to see, so the probe does not separate A from B.
- **Stitch:** A and B both drew the yellow target frame and the tile map, with one tile taken. Their screenshots have the same number of overlay-yellow pixels (11012 of a quarter sample). `screen_stitch_B.png` shows the status "Stitch: tile 1 of 9 taken". Prediction met.
- **Live:** A and B have the same 25 UI nodes with the same bounds. Neither shows a scale bar (scale unknown on this bench), so its description is not measured.
- **Logcat:** no crash in A or B. `level turn=0 text=15.6° text_rect=1124,423,1218,484 …` (A) and `… text=15.7° text_rect=1124,423,1218,484 …` (B) have the same format and rectangle. Prediction met.

## Prediction for run 2 (committed before it)

The probe now holds the press: `input motionevent DOWN` on the Photo tab, 600 ms, then `UP`. The recording is pulled only after the phone's `screenrecord` has exited. The tab's fill changes on the release.

| Check | A (main) | B (fix) |
|---|---|---|
| After the change frame, frames more than 3 grey levels off the final level | the ripple goes with the old drawable: ≤ 40 ms | the ripple fades on the new fill: ≥ 100 ms |

## Results, run 2 (68 s, battery 24.8–25.3 °C), in `run2-held-press/`

- **A:** not measured again: the recording was cut (`moov atom not found`). Both times, A's recording was the first one after waking the screen.
- **B:** prediction not met. During the press, the transparent tab rose from 20.6 to 32.4 grey levels: the ripple, at about 5 % white as drawn, not the 25 % of its colour. On release, the fill changed to the accent (186.95 in the first frame). The level then fell to its final 185.0 over about 250 ms (8 frames): the ripple fading on the new fill. It was never more than 1.9 levels off, below the committed 3-level threshold. The threshold was set for a 25 % ripple; at 5 %, the largest possible excess over the accent is about 3.5 levels.
