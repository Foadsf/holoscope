# G-SCALE-2 capture plan

This plan says how the data for G-SCALE-2 (scale from focus, no reference in view; [GATES.md](../GATES.md)) is captured and turned into the judge's input. It was written on 2026-12-05, before any G-SCALE-2 data, and it changes neither the gate nor its judge (`python/holoscope/gates/scale2.py`). It is written for whatever bench comes next: it fixes rules and checks, not card positions. No capture under it starts until the bench is settled, and nobody is asked to place a target or move the phone for it.

## What the judge needs

- Truth at three or more calibration focus settings and at least one held-out setting not used in the calibration.
- Each held-out test's truth uncertainty (k = 2: its own, the fit's, the card's local print error `card_rel` and, unless it cancels, the card's absolute scale `card_abs`) at most a third of the 1.0 % tolerance, i.e. 0.33 %; otherwise UNMEASURED.
- For `card_abs_cancels`, every point from one named artefact (the calibration card).

## One geometry per data set

Every calibration and test point of one judged data set comes from one geometry: the same phone placement, card position and stand, in one session, with no handling in between. A geometry gets an id when its first capture is taken (`geom-<date>-<n>`), and every report, photo and judge input of the session records it.

The session is void, and all its points are discarded together, if any of these changes between its first and last capture:

- the plane normal fitted from the image (`holoscope.calib --pose`) by more than 0.2°;
- the accelerometer's gravity in the camera frame by more than 0.2°;
- the focus peak of a fixed window, searched at the start and at the end, by more than 0.2 DOF in diopters (`dof_diopters` from `optics.py`).

Data from an earlier geometry is never combined with a later one, in a fit or in a judge input. These are earlier-bench data and stay labelled so:

- the 2026-12-04 G-SCALE-1 runs (`docs/evidence/G-SCALE-1/2026-12-04-card-x-axis`, `.../2026-12-04-card-pose-holdout`, including the posP pose fit);
- the pose and plane distance in the phone's stored calibration.

The lens calibration (focal length in px, k1, k2) is a property of the lens and carries over. The stored plane pose does not: it describes the card where it lay. The stored height at a focus setting is a distance along that old plane normal. Its optical content, the axial depth that is sharp at that setting, carries over; the stored number does not, unless the tilt is unchanged.

## How several focus settings arise in one geometry

In one geometry, distinct focus settings come from depth across the field, not from moving anything. A card tilted by θ from the image plane spans a depth of about ΔZ ≈ L · sin θ over a length L along its depth gradient. At an axial distance Z that is a focus span of ΔD ≈ 1000 · ΔZ / Z² diopters (Z in mm). The span splits into bands one DOF apart, each sharp at its own focus setting.

The number of usable bands is ΔD / DOF_D. Example, for the SM-N950F at Z ≈ 129 mm and θ ≈ 16°, over the photo's 102 mm short side: ΔZ ≈ 28 mm, ΔD ≈ 1.7 D and DOF_D ≈ 0.38 D (DOF/u = 4.9 %), so about four bands. That is just enough for three calibration settings and one held-out.

A geometry qualifies only if all of these hold. They are checked from one focus sweep and the image before any point is taken:

- **Bands.** At least four bands, at least one DOF_D apart, each holding truth.
- **Truth along the gradient.** A truth feature crosses the bands: a ruler whose direction lies within 30° of the depth gradient in the image. A ruler across the gradient sits at one depth and gives one band.
- **Interval length.** In every band, truth intervals of at least 300 px lie within ±DOF/2 of the band's sharp depth, measured on the depth-from-focus map.
- **Field.** Every band lies inside the central 80 % of the field, as in G-SCALE-1.

If the geometry does not qualify, the session records why and stops. No point is taken from it.

Recommended truth: the mm ruler alone, one segment per band. One feature keeps `card_abs_cancels` valid and keeps the feature-to-feature print differences out of the budget, leaving only the ruler's own local print error.

## Prerequisites

1. **The focus search scores a chosen window.** Today `CameraController.focusSearch` scores the centre of the frame only. So in one geometry it can find only the band that crosses the centre. The `focus_search` action needs a window extra: a normalised rectangle scored by the same `FocusSearch.peak`. The twin's `twin_app.py` must take the same extra in the same commit. Until then, the only way to get several settings with the app's search is several geometries, which this plan does not combine.
2. **`card_rel` is recorded.** The card's local print error between the ruler segments used must be fixed before data. Every committed scale result so far carries `card_rel_uncertainty: 0.0` as a placeholder. The two 2026-12-04 benches' inch-to-mm ratios (+0.031 % and +0.138 %) disagree by more than their uncertainties, so the card's relative uncertainty is not yet established ([GATES.md](../GATES.md), "Its own accuracy is established first").
3. **A thermal and lock check per session**, as for every phone run: battery below 40 °C, the phone lock held for under 20 minutes per hold, and the phone's settings restored afterwards.

## Per point

For each band, in an order fixed before the session (alternating ends towards the middle, so slow drift does not line up with focus):

1. The app's `focus_search`, with the band's window, gives the focus setting `focus_d` (the report's `focus_search.peak_diopters`).
2. A photo at that setting, in manual focus (`photo` with `focus_d`).
3. The plane model of that photo on the host. The lens is fixed from the lens calibration. The plane's normal comes from the image, fitted on the truth outside the band, and its distance on the band's own truth. The focal length stays at its prior, as in the G-SCALE-1 pose run, so only the ratio of depth to focal length enters.
4. The point's `mm_per_px` is the field-centre object-pixel size, for a specimen square to the axis, at the depth where the band is sharp. It comes from the band's own truth intervals (≥ 300 px) on that plane model, which corrects for the band's distance from the centre and for its obliquity.
5. Its `mm_per_px_u_rel_k2` comes from the tick scatter along the band's segment and the fit covariance (k = 2).

The judge input is built by a script that applies the pre-registered rules below. Nobody picks points by hand after seeing the data.

## Pre-registered choices

- **Held-out band.** Sort the qualifying bands by `focus_d`. The held-out test is the middle band (for an even count, the lower of the two middle ones). It is never an end band, so the verdict is an interpolation within the calibrated range. All other bands are calibration points. Extrapolation beyond the range is not part of the verdict; if computed at all, it is reported in a separate judge run labelled as such.
- **Tolerance.** `optics.py`'s max(1.0 %, 0.2 DOF/u), 1.0 % on the SM-N950F.
- **Artefact.** "calibration card 2026-12", with `card_abs_cancels` true and `card_abs_uncertainty` 0.0036 (k = 2) reported beside every test.
- **Field curvature.** Off-centre bands may focus at a slightly different setting from an on-axis object at the same depth. The radial term of the depth-from-focus residual, at each band's radius, is reported as a diagnostic. A band where it exceeds 0.1 DOF_D is excluded, by rule, before the judge runs. The card's own shape is not radial, but it is not fully separable from that term; the result states this residual risk.

## What the result reports

The geometry id, its qualification numbers (θ, ΔD, band count, ruler-to-gradient angle), the void checks at the start and end, the judge's output, `card_abs` beside every test, and the field-curvature diagnostic per band. A twin run of this plan is labelled `sim3d_twin` and never counts.
