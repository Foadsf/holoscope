# Halos under overlay marks (issue #123, part 2)

Defect, from a committed phone screenshot: in `docs/evidence/surface-mode/2026-12-05-phone/1_surface_mode.png`, the level's white ring lies partly over white paper. `halo_bands.py ring` on that screenshot (half scale; centre 632, 170; radius 69) gives the ring a contrast of 1.15–1.48 against what lies next to it in the sectors over the paper (0°, 45°, 270°, 315°). Over the dark parts it is 5.4–6.6. WCAG 1.4.11 asks 3 : 1 for a graphic that must be seen.

The marks drawn straight on the live image have no halo. That covers the level's ring and bubble, the focus brackets, the tap ring, the focus gauge and the stitch frame with its cross. Over a white image, white, yellow and green marks fall below 3 : 1 (white ring 1.00, accent 1.61, stitch yellow 1.63, level green 1.69).

Fix:
- Each of these marks is drawn over a dark halo (`Style.OVERLAY_HALO = 0xAA000000`, the colour `MeasureOverlay` already uses under its line), `HALO_DP` = 1.5 dp wider on each side.
- The gauge track moves from `OUTLINE` (0x66FFFFFF) to `OVERLAY_LINE` (0xCCFFFFFF). Against the halo, `OUTLINE` reaches only 2.62.

`UiStyleTest.overlayMarksStandOutOnWhiteAndBlack` checks every mark over a white and a black image. A mark passes on its own (3 : 1 against the image) or through its halo, where both edges must reach 3 : 1: the halo against the image, and the mark against the halo. With the halo, over white: ring 5.49, text 6.81, accent 4.64, stitch yellow 4.57, level green 3.49, level amber 3.72; the halo against white is 7.46. The red ones (stitch lost 3.19, level off 3.01) already pass on their own. Over black, every mark passes on its own.

## Predictions (committed before the CI run of the fix and before the phone run)

| Check | Main | Fix |
|---|---|---|
| CI, first commit (the test alone, marks as drawn today, no halo) | fails: `mark 66FFFFFF over FFFFFFFF: 1.00` | — |
| CI, all jobs | — | pass |
| Phone, Stitch with one tile, `halo_bands.py ring … 1266 342 138`: band just outside the ring / image band | measured on main's committed `screen_stitch_A.png` (#167 run 1): 1.000 | 0.25–0.45 (the halo leaves 0.333 of the image) |
| Same, ring against the band next to it | 11.66 | ≥ 11.66 (a darker neighbour) |
| Phone, same screenshot, `halo_bands.py frame`: band just outside the frame's top edge / image band | main's `screen_stitch_A.png`: 0.961 | 0.25–0.45 |
| Phone, logcat | — | no crash |

Main's values come from the screenshot already committed with #167; the fix's are from one new screenshot. The bench scene is dark, so the white-image case is judged by the test's arithmetic plus the halo measured as drawn. The focus brackets, the tap ring and the gauge use the same helper; they are not measured on the phone.

## Results (SM-N950F, API 33, locked, portrait, rotation 1/0 before and after, 26 s, battery 24.2–24.3 °C), in `run1-b-cafe1f8/`

| Check | Main (`screen_stitch_A.png`, #167) | Fix (`screen_stitch_B.png`) | Prediction |
|---|---|---|---|
| CI, test alone (run 47721344133) | `overlayMarksStandOutOnWhiteAndBlack FAILED` | — | met |
| Ring: band just outside / image band | 23.3 / 23.3 = 1.000 | 7.7 / 23.3 = 0.329 | met (0.25–0.45) |
| Ring against the band next to it | 11.66 | 12.71 | met (≥ 11.66) |
| Stitch frame top edge: band just outside / image band | 24.3 / 25.3 = 0.961 | 8.0 / 25.3 = 0.316 | met (0.25–0.45) |
| Logcat | — | no crash; `level turn=0 text=15.6° …` | met |

The halo leaves 0.33 of the image's value, as `0xAA000000` should (0.333). Over a white image, that is the halo the test's arithmetic assumes. The 225° sector (10.04) is where the tilt pill covers the ring. CI of the fix: see the PR.
