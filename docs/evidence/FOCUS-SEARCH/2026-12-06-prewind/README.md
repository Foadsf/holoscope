# VCM pre-wind (issue #113 part 4)

Sweeps and stacks run far to near (rising diopters). Two landings came from the other side, or from anywhere:
- A focus search parks at its peak after the sweep has passed it, so the lens comes back from nearer focus. The photo is then taken at a landing the search never scored.
- A stack's first slice is reached from wherever the live view left the lens. The 2026-12-04 G-TOPO-DFF-1 cause study found two stacks landing 0.018 D apart for the same request.

Fix: before a park, the lens settles `FocusSearch.PREWIND_D` (0.5 D) below the peak and comes back from far focus. The same happens before a search's first step and before the first slice of a Stack, Surface or focus_stack run. The app logs each pre-wind (`prewind A D before B D`). `PrewindTest` (JVM) checks the pre-wind target, that nothing is pre-wound below infinity, and that sweeps run far to near.

Gravity droop is not in this part. Calibrating it needs the same scene focused at several tilts of the phone, and on this bench the phone sits fixed on its stand.

## Method

Landing is measured from magnification, as in the cause study. The focus breathing of this lens is 0.00636 scale per diopter (`docs/evidence/G-TOPO-DFF-1/2026-12-04-bench/cause/README.md`). For two photos, ΔD = ln(s) / 0.00636, where s is the ECC (affine) scale of one against the other on lumas reduced 4×.

Per build (A is main 2c6f833, B is this branch), in this order, every photo with the torch on:
1. `focus_search` with the window `roi_x` 0.1, `roi_y` 0.3, `roi_size` 0.2. The bench has texture there; the window stays for the photo's search.
2. H: `photo --ez focus_search true`, the app's own search, then the shot at its park. Its report gives the peak P.
3. `photo --ef focus_d P-1`, then R: `photo --ef focus_d P`, reached from far focus.
4. `photo --ef focus_d P-1`, then R2: the same again, to measure the noise.
5. `photo --ef focus_d P+1`, then U: `photo --ef focus_d P`, reached from near focus.

Photo intents with `focus_d` are not pre-wound on either build, so R, R2 and U have the same meaning on both.

## Predictions (committed before any phone reading)

| Check | A (main) | B (fix) |
|---|---|---|
| noise: abs ΔD(R2 vs R) | ≤ 0.010 D | ≤ 0.010 D |
| backlash, the positive control: abs ΔD(U vs R) | ≥ 0.03 D | ≥ 0.03 D |
| park: abs ΔD(H vs R) | ≥ 0.03 D (parked from near focus) | ≤ 0.015 D (parked from far focus) |
| app log | no `prewind` line | `prewind` lines before the search's first step and before the park |

If the positive control fails on both builds (backlash below 0.03 D), this lens shows no backlash that matters at this scale. The issue's claim of 0.05–0.20 D would then be false for this phone, and the park check cannot show anything.
