# G-TOPO-CARD-1 on the phone, 2026-12-04: FAIL (along-ruler component)

This uses the same stack and run as G-HEIGHT-3 (`../../G-HEIGHT-3/2026-12-04-bench/`), at commit 37c0a01. Only the component along the card's 0–50 mm ruler is evaluated, because no other printed feature on this card spans 40 mm in the perpendicular direction.

Printed geometry (the truth side):
- 202 tick centres were found along the ruler on the all-in-focus image. Its ticks are 0.25 mm apart, 7.42 px in the image (the FFT of the tick profile gives 7.42 px; the labels 0 and 50 are 1466 px apart).
- The 3D line through them comes from the lead's lens fit (f carried to the reference slice's focus), with equal spacing fixing scale and direction. It spans 50.25 mm with an RMS residual of 0.057 mm.
- The line lies **2.64°** out of the image plane, at about 114–116 mm.

Depth from focus:
- A 3D plane was fitted (PCA, clipped at 3 robust SD) to the 16,095 valid cells inside the card outline (`card_outline_and_ticks.jpg`, in blue). 14,667 were kept, with a plane RMS of 0.36 mm.
- Intersecting the ruler pixels' rays with that plane gives a line **6.79°** out of the image plane.

Result: the lines differ by **9.47°** in direction and by 4.14° in their angle to the image plane. The gate is 1.5°, so it **fails**.

Absolute depth agrees: at the ruler, the plane's depth over the geometric depth has a median of **1.008** (an offset of 0.92 mm at about 115 mm). The focus-distance scale is right to within 1 %. What differs is how depth changes across the field: 3.6 mm more than the print says over 50 mm along the image's vertical axis, which is about 0.27 D.

Hypothesis, not verified: lens field curvature. Off-axis points focus at a slightly different distance than on-axis ones, and depth from focus reads that as a tilt. A flat textured target filling the frame would separate it. On this bench nothing is known to be flat, so that test is not possible without placing such a target, and the hypothesis stays unproven. Other candidates, also not excluded: a tilt of the focus plane relative to the sensor (lens tilt), and residual registration error in the stack (the ECC chain's scale is measured, but a field-dependent distortion change with focus is not modelled).

Files: `results.json` (key `G-TOPO-CARD-1`), `ruler_ticks_s1.csv` (tick pixels, their position along the ruler, the geometric depth and the depth-from-focus plane's depth at each tick), `card_outline_and_ticks.jpg` (the card outline used and the detected ticks, in red), `stack.json`, `command.txt`.
