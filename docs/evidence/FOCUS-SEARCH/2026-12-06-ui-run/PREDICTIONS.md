# Shots find their own focus: predictions (committed before the run)

The problem: the four shots of 2026-12-06 11:00 are out of focus at 1:1.
- photo_20261206-110051 was taken at autofocus's 3.32 D.
- 110131's focus search returned 6.0 D, the low end of its 6–10 D sweep.
- The Stack 110223 was centred on 6.11 D.
- The Super-res run 110259 was at 6 D.

The card lies at about 7.2 D. Two estimates agree: the ruler's scale (about 40 µm/px with f_px 3396 gives about 136 mm), and hs-topo's probe at 7.14 D.

The run: this branch's build on the SM-N950F, the bench as it lies, focus not set by hand. Through the UI (uiautomator taps), take one shot in Photo mode (format Photo) and one in Stack mode. One run, judged as it comes; nothing is tuned after it.

| # | Prediction | Pass when |
|---|---|---|
| P1 | Photo finds the card | the photo report's focus_search.peak_diopters is in [6.8, 7.6] |
| P2 | Stack finds the card | the stack report's focus_search.peak_diopters is in [6.8, 7.6], and params.stack_centre_d equals it within 0.05 D |
| P3 | Sharper than this morning | Laplacian variance (3 × 3 kernel, 8-bit luma) over the card's printed area in the new photo is at least 2 × that of photo_20261206-110131 over the same pixels |
| P4 | Readable | the card's printed text reads at 1:1 in a crop of the new photo (shown next to the same crop of 110131) |
| P5 | A user shot that focused | both reports have source "user" and no "no focus peak" warning |

The card's printed area is located by eye in the new photo, and the same pixel rectangle is applied to 110131. The phone and the card have not been moved since this morning, as far as is known; if they have, P3 is not comparable and is reported so.
