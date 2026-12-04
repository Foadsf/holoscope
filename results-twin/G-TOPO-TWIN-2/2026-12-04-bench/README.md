# G-TOPO-TWIN-2, the bench as it is (TWIN ONLY, sim3d_twin), 2026-12-04

These are rendered handheld bursts processed by the ported pose stage and plane sweep, via `twin_mv_burst(seed=S, scene="bench", ...)` with card scale. The scene is a 0.25 mm card bowed 0.05 mm, with print relief of 3 µm and a sheen. A rigid 0.1 mm blade stands off the card with a gap. Seeds 0–3. Not phone measurements.

| Case | Pass | Measured step per segment (mm) | Truth (mm) | T (mm) |
|---|---|---|---|---|
| Gap rising 0 to 0.3 mm (tilt about 1.7°) | 4/4 | 0.148–0.359 | 0.151–0.353 | 0.038 |
| Blade in contact | 4/4 | 0.093–0.108 | 0.100–0.102 | 0.038 |
| Blade removed (negative control, must read 0) | 4/4 | −0.0004 to 0.0007 | 0 | 0.038 |

G-TOPO-MV-1's three parts pass on every blade case: lower bound, planarity (RMS 0.0054–0.0068 mm) and a linear gap (RMS 0.0008–0.0024 mm). With no blade, the lower bound fails, as it must.

Command: `python -c "from holoscope.topo import mv; mv.twin_mv_burst(seed=S, scene='bench', gap_mm=(0.0, 0.3))"`, with `gap_mm=(0.0, 0.0)` for contact and `blade=False` for the control, S = 0..3.
