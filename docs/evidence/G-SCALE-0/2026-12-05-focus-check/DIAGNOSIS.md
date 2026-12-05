# Why every sweep peaked at its second step: a diagnosis on data already seen

This is a diagnosis, not a validation. It uses only the reports of this folder (the second bench, already seen) and `report_tstack1.json` from the first bench. A fix found here is validated only on a bench not yet seen.

**Where the card lies is unknown.** `README.md` inferred that the card lies near 3.2 D, from the autofocus photos at 3.09 and 3.32 D. An independent sweep of this bench (10:17–10:20, 4–12 D in 0.25 D steps) found the whole scene's best focus at a median 7.15 D (P2 4.25 D, P98 9.75 D). That sweep does not locate the card or its ruler, so it neither confirms nor refutes the inference. A later G-UX-18 run on this bench found the ruler's scores falling steadily from 6.2 D to 10 D, which puts the ruler's best focus below 6 D. The card's distance is treated as unknown, between the autofocus readings and the low end of the 6–10 D search. The diagnosis below does not depend on it.

## The first sample scores the lens's starting setting

Each `focus_check` starts with the lens at the bracket's centre, and its first sample is for the bracket's lower end. The table compares that first sample with the score the same sweep records at the centre, the setting the lens started from.

| Run | Start (D) | First sample, recorded as start − 0.30 D | Score at the start setting, later in the sweep | Second sample |
|---|---|---|---|---|
| gs0nm | 5.70 | 7.224 | 7.290 | 7.889 |
| gs0np | 6.30 | 6.103 | 6.132 | 6.491 |
| gs0p01 | 6.00 | 6.445 | 6.443 | 6.926 |
| gs0p02 | 6.00 | 6.484 | 6.455 | 6.912 |
| gs0p03 | 6.00 | 6.495 | 6.497 | 6.940 |
| gs0p04 | 6.00 | 6.674 | 6.491 | 6.924 |
| gs0p05 | 6.00 | 6.494 | 6.515 | 6.937 |
| gs0p06 | 6.00 | 6.504 | 6.534 | 6.975 |
| gs0p07 | 6.00 | 6.410 | 6.529 | 6.992 |
| gs0p08 | 6.00 | 6.516 | 6.566 | 7.015 |
| gs0p09 | 6.00 | 6.540 | 6.540 | 7.010 |
| gs0p10 | 6.00 | 6.552 | 6.578 | 7.092 |
| gs0s850 | 8.50 | 4.458 | 4.452 | 4.559 |

In all 13 sweeps, the first sample matches the starting setting's score within 3 %, against 1–9 % for the next step. So the first sample was scored on frames from before the lens left its starting setting. The reference search started from the autofocus position, and its first sample (17.98 at "6.00 D", against 6.23 next) fits the same cause. On the first bench, `report_gs4p.json` shows the same first-step jump (10.7 against 6.1).

## Why the samples were not settled

`CameraController.stepSearch` takes a sample at least 70 ms after the step was requested, once the **latest** capture result reports a focus within 0.05 D of the step and the lens is not MOVING (or after 400 ms regardless). The scores it takes are from the **latest analysed frame**, which is not matched to that result. Analysis takes about 36 ms per frame, so the analysed frame can be several frames older than the result. The 0.05 D tolerance is also nearly the 0.06 D step of the check, so a result still at the previous step can pass.

On the first bench, the capture engine's stack (`docs/evidence/CAPTURE-MODES/2026-12-05-topo-modes/report_tstack1.json`) took 314–336 ms for each 0.67 D step to report STATIONARY. That is far longer than 70 ms.

From these reports alone, two causes cannot be told apart: the lens had not moved, or the scored frame predates the result that was read. The reports hold no per-sample timestamp, reported focus or lens state. Both causes have the same fix, which is what the G-SCALE-0 (d) amendment adopts: score a frame only against its own result (matched by sensor timestamp), only once that result reports STATIONARY at the step, and at the focus it reports.

## Effect on the steps after the first

A lag of one sample would shift every point of a sweep by one step toward its start. That biases the fitted peak by up to one step: 0.06 D in the check, 0.2 D in the 6–10 D search. These reports cannot measure it. The fix removes the lag rather than correcting for it.
