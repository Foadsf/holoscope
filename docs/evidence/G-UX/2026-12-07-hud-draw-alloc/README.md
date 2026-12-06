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
