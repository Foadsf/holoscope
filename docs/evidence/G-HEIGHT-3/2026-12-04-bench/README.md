# G-HEIGHT-3 on the phone, 2026-12-04: PASS

Phone: SM-N950F camera 0, static on its stand. Focus stack of 51 photos through the app's `photo` intent, 7.00 to 10.00 D in 0.06 D steps (every slice reported its requested distance to within 1e-6 D), exposure 20 ms (a whole number of 100 Hz flicker cycles), ISO 160, AF/AE off. Captured in 658 s. Analysed by `python/tools/topo_phone.py` at commit 37c0a01 (`results.json`, key `s1`).

Result: the all-in-focus image has a higher mean modified-Laplacian focus measure than every one of the 51 slices in all 16 of 16 tiles (4 × 4), and all 16 tiles are textured. Per tile, the fused value is 1.3 to 2.3 times the best slice (`g_height_3.tiles`).

How the slices were aligned: an ECC chain, scale and shift, measured on the images. The measured scale runs from 0.9906 to 1.0091 across the stack, against 0.9933 to 1.0067 from the thin-lens model, so the real lens breathes about 35 % more than the thin lens predicts. The shift is at most 1.2 px.

The depth map itself (same run) is reported here but not gated: 6.5 % of cells are reported. The rest is mostly physics of this bench, not a fault:

| Flag | Cells | Why |
|---|---|---|
| bad fit (8) | 50 % | Plain white paper, the blade's face and the cloth have almost no texture at 31 µm per pixel. Their focus curves are 2.2 D wide at one third of their range, with only a 1.4 × contrast, against 0.66 D and 3.4 × on the card's print, so the curve exceeds the fit window. |
| edge peak (2) | 26 % | The far end of the scene (the steel ruler) peaks at the stack's 7.0 D limit. The near side is closer than the 10 D closest focus. |
| low contrast (4) | 18 % | Too little signal above noise. |
| valid (1) | 6.5 % | Mostly the printed card. Median σ is 0.25 mm. |

In short: about **68 %** of cells fail because their focus curve is flat or weak (bad fit plus low contrast: too little texture at this sampling), and about **26 %** because the surface is out of the stack's 7–10 D range (edge peak). The rest (0.7 %) carry both flags. The split by cause rests on these flags and on focus-curve widths measured in four sample regions (card print 0.66 D, paper 2.2 D, blade 2.2 D, ruler peaking at 7.0 D); no per-cell cause was otherwise checked.

Files: `results.json`, `stack.json` (the capture log), `aif_s1_quarter.jpg` (the fused image at quarter size; the full-resolution PNG is not committed), `height_s1.png` and `depth_s1.png` (colour maps, ±3 mm and ±15 mm), `command.txt`.

Still open: G-TOPO-DFF-1, the repeatability gate, needs a second identical stack and was not captured, to keep the phone hold short. G-HEIGHT-1 and G-HEIGHT-2 stay unmeasured, because no caliper-measured step of 2 mm or more and no known flat surface is in view.
