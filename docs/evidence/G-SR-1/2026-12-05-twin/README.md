# G-SR-1 on the twin generator, 2026-12-05

This is the twin generator (`holoscope.gates.sr.Sim`, analytic scenes), not a phone measurement, and not the sim3d device twin. The gate and its method are in [docs/gates/SR.md](../../../gates/SR.md), fixed at commit 6938a19 before this run.

- **Run:** `python -m holoscope.gates.sr twin --cases 20` at commit `6938a19e54302815a327a8c863a2581a2050cd17`, on a Colab CPU high-memory runtime (8 CPUs, Python 3.13; `provenance.json`). The core was built there from that commit. The run took 264 s.
- **Record:** every case is in `gsr1.json`, with the judgement under `judgement`; `log.txt` is the run's output. The seeds are the gate's (1000·ISO + 7·case + kind) and were not used during development.

## Result: PASS

| Part | Limit | Result |
|---|---|---|
| (a) registration, worst RMS over the `random` cases | ≤ 0.10 raw px | 0.034 (ISO 100), 0.062 (ISO 800): **pass** |
| (b) `still` or `integer` cases labelled `gain` | 0 of 40 per ISO | 0 and 0: **pass** |
| (b) `random` cases labelled `gain` | ≥ 19 of 20 per ISO | 20 and 20: **pass** |
| (c) ISO 100 median MTF50 ratio against the best of three controls | ≥ 1.08, and ≥ 1.00 in 18 of 20 | 1.136 (range 1.116–1.158), 20 of 20: **pass** |
| (c) ISO 800 median ratio | ≥ 1.00 | 1.023 (range 0.981–1.060): **pass** |
| (d) bars at 0.625 cy/raw px, `random` cases at the true frequency | ≥ 18 of 20 | 18: **pass** |
| (d) `still` cases at the true frequency | at most 2 of 20 (18 of 20 not) | 0: **pass** |

Observations, not changes to the gate:

- **Aliasing at the limit.** The two `random` misses in (d) are cases 0 and 15. Both are labelled `gain`, but their strongest peak is the alias, at 0.376, and it is barely the strongest: 1.13× and 1.78× the next peak. Bars just above Nyquist with σ 0.35 px optics are a hard case. 18 of 20 is exactly the limit.
- **Noise at ISO 800.** The resolution gain is small: the median is 2 %, and 4 of 20 cases are slightly below 1.00. Noise dominates the edge there.
