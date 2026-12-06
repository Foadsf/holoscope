# Shots find their own focus: results

All runs were on the SM-N950F through the UI (uiautomator taps), with the focus not set by hand. Each run was judged against predictions committed before it.

## Runs

| Run | Build | What happened |
|---|---|---|
| focus1 | 5c15225 | Photo: the coarse pass kept all 21 steps (centre score peak near 8.3 D). The fine pass dropped all 11 steps: the start offset was read from a stale result while the lens was being parked. The Stack search found no peak and refused the shot. **Failed: a defect, fixed in d108088.** |
| focus2 | d108088 | Stack 20261206-112916: peak 8.40 D, 0 dropped, centred there. Photo ran out of its 60 s bound during an about 50 s search. |
| focus3 | +120 s bound | Photo 20261206-113245: peak 8.47 D, 64.5 s from the tap. Works, but too slow. |
| focus4 | c72c94e (quick search) | Every search took the full pass: 24.6, 31.8 and 30.3 s. **Q1 and Q3 failed.** |
| focus5 | 4f33224 | Photo 114226: full pass, 6.1 s search. Photo 114249: local pass, **1.8 s search**, 5.2 s from the tap to the saved photo. Stack 114308: local pass, **1.8 s search**, centred at 8.51 D. |

## Predictions

| # | Prediction | Result |
|---|---|---|
| P1 | Photo peak in [6.8, 7.6] D | **MISSED**: 8.47 D (focus3), and 8.37 and 8.36 D (focus5) |
| P2 | Stack peak in [6.8, 7.6] D, centred on it | **MISSED**: 8.40 D (focus2) and 8.51 D (focus5); each stack was centred on its peak |
| P3 | Laplacian variance ≥ 2 × 110131 over the same pixels | **Not comparable**: the phone moved (see below), so the same pixels are not the same card area. Over each image's own card area the variance is 176 (114249) and 430 (Stack 112916), against 60 (110131). |
| P4 | Card text readable at 1:1 | **PASS**: `crop_1to1_114249.jpg` reads; the same text in `crop_1to1_110131.jpg` does not |
| P5 | source "user", no "no focus peak" warning | **PASS** in focus2, focus3 and focus5 |
| Q1, Q3 | Quick pass under 5 s | **FAILED** (focus4: the full pass every time) |
| Q2 | Photos within 0.2 D of 8.40 D | PASS (focus4: 8.32 and 8.32 D) |
| Q1b, Q3b | Quick pass under 5 s | **PASS**: local pass in 1802 ms (Photo) and 1782 ms (Stack) |
| Q2b | Photos within 0.2 D of 8.40 D | **PASS**: 8.37 and 8.36 D |

## The phone moved since the morning; the 7.2 D prediction still missed

- **Gravity in the device frame,** as the angle to the device's z axis: 22.5° (110051), 34.0° (110131), 15.8° (112916 and 114249).
- **The ruler's mm ticks:**
  - 110051: 24.4 px/mm, read from the cm labels (the ticks are too blurred for the FFT).
  - 112916 and 114249: 34.8 px/mm, from the FFT of the tick profile.
  - So the ruler was about 1.43 × closer.

By the same thin-lens rule that gave 7.2 D for the morning (scale × f_px 3396), today's 28.7 µm/px would give 97 mm, or about 10.3 D. The searches found 8.4 D. So the reported focus distance does not follow that rule on this lens, and the prediction's method is off as well as the geometry. The prediction stands as missed.

## Scale reached at the found focus

- **Measured on the ruler:** 28.7 µm/px (34.8 px/mm, mm-tick FFT) at about 8.4 D.
- **The app's own scale there:** approximate only. The photo's metadata says "approximate only: no calibration at 8.36 D", and the stored calibration covers 8.50 D only.

The 1:1 crop shows the card's title and the Chinese text sharp. Its smallest numbers, about 5 px high, are soft.
