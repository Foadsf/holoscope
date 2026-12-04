# G-TOPO-DFF-1 repeatability, phone, 2026-12-04: FAIL

**Verdict: fail on both parts.** The height difference between two stacks has an RMS of 9.04 mm, against the gate's 0.49 mm (as written; see the erratum below). The normalised difference has a robust SD of 6.0, against the gate's 0.5–2.0. The reported uncertainty is about 8× too small, and a fifth of the cells pick a different peak.

## Capture

Phone: SM-N950F camera 0, static on its stand, with the bench untouched between stacks. Two focus stacks of 51 photos each, taken one after the other through the app's `photo` intent (`stack_s1.json`, `stack_s2.json`). Settings: 7.00 to 10.00 D in 0.06 D steps; every slice reported its requested distance to within 1e-6 D. Exposure 20 ms, ISO 160, AF/AE off.

Both stacks were taken in one phone-lock session from 17:57 to 18:07 CET, about 4 min each, with nothing installed in between. The app's package record, read before the first stack and after the second (`app_before.txt`, `app_after.txt`), is identical: versionName 0.1.0, lastUpdateTime 2026-12-04 17:51:08. That build was installed by another worker. Its base.apk has sha256 1661f42877dc1e7ebc940db99a01ba6658d61320495b7a6b1b16841168d331ab, which matches no APK we hold, so its source commit is not known. Both stacks used it. Disclosure of a discarded stack: an earlier second stack, `tdff2` (51 slices, the same settings, captured 16:02–16:07), was taken after another worker reinstalled the app at 15:53. It was therefore on a different build from the first stack of the day, `tdff1` (15:13–15:18, the stack behind G-HEIGHT-3 and G-TOPO-CARD-1). It was discarded for that reason before any analysis, and no numbers from it exist. The pair here was captured afresh on one build instead.

Analysis: `python/tools/topo_phone.py` at commit 67fe454 (main), with `command.txt`, writing `results.json` (keys `s1`, `s2`, `G-TOPO-DFF-1`).

## Results

| | Measured | Gate |
|---|---|---|
| Cells valid in both stacks | 11 505 (1.5 % of the 1008 × 756 grid) | |
| RMS height difference | **9.04 mm** (9.02 mm after removing the common offset of +0.45 mm) | ≤ 0.49 mm, as written in the gate |
| Robust SD of Δ / √(σ₁² + σ₂²) | **6.0** | 0.5 to 2.0 |

Distribution of |Δz| over the shared cells (diagnosis only; the gate is scored as written):

| Percentile | 50 | 68 | 90 | 95 | 99 |
|---|---|---|---|---|---|
| \|Δz\| (mm) | 0.79 | 1.76 | 16.6 | 24.1 | 33.0 |
| \|Δd\| (D) | 0.049 | 0.117 | 1.20 | 1.71 | 2.32 |

- **Not only outliers.** The median cell already differs by 0.79 mm (0.049 D), above the limit.
- **The uncertainty is under-reported.** The median reported σ is 0.006 D per stack, against a typical difference of 0.049 D.
- **Peak jumps.** 21 % of shared cells differ by more than 0.5 D, which means a different focus peak was chosen. `diff_abs_d.png` maps |Δd| from 0 to 0.5 D (grey is not shared).
- Both stacks pass G-HEIGHT-3 on their own (16 of 16 tiles), and each reports a depth in about 6 % of cells, as the earlier stack 1 did. Within-stack sharpness is fine; it is the per-cell depth that does not repeat.

## Not established

- Why the stacks differ. Candidates, none tested: the focus actuator not landing where it reports (the stacks agree on the requested distances, not on the lens position); illumination or flicker changes between stacks; and the peak fit on weak, multi-peaked focus curves in low-texture cells.
- Erratum (in `docs/gates/TOPO.md`): the gate writes "0.1 · DOF (0.49 mm)", but 0.1 · DOF = 0.0496 D is 0.754 mm at the median depth of 123 mm. The limit stays 0.49 mm as written, because the gate was fixed before the run. The run fails against either number, so the erratum changes no verdict. `results.json` reports the tool's conversion as `threshold_rms_mm` (0.754).
- The field-dependent focus offset seen earlier (about 0.27 D over 50 mm) is still a hypothesis with the lead. No correction is applied here.
