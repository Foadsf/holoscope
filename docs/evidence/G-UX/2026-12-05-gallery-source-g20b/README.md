# G-UX-20b on main after #68 and #70: PASS (2026-12-05 22:12)

The gate (G-UX-20b in `docs/gates/UX.md`) was committed in 32bd325 before this run. The run used #74's build at 32bd325, on main 4f0ad8c.

- **Capture:** `android/ci/ux_audit.py <run> --g20`.
- **Judge:** `python -m holoscope.gates.ux <run> --g20` (`judge.json`).

| Part | Result |
|---|---|
| User captures by default: `grid` reads "Captures · 7" and "Show test captures (122)", and every cell is in U | PASS |
| Toggle: `grid-all` reads "Captures · 129" and "Hide test captures (122)", and the newest capture is first | PASS |
| Newest opens within a second, in each view | PASS |
| Nothing deleted | PASS |
| Labels (G-UX-1, -3, -7 on `grid` and `grid-all`) | PASS |

The judge's split comes from the rule written in Python: 7 user and 122 test captures out of 129. The app shows the same counts.

**What the run exercised of the revision:**

- 3 Stitch mosaics were counted as captures.
- 31 derived images (`_aif`, `_height`, …) found their run's report by the shortened id.
- All of these are test output from earlier runs, so none is a user capture.
- A user's RAW or HDR preview shown by default is covered by `GalleryFilterTest.aDerivedImageFollowsTheRunThatMadeIt`, not by this phone run.

**Phone procedure:**

- **Lock:** held from 22:11:57 to 22:13:49.
- **Battery:** 36.5 °C at the start, 36.1 °C at the end.
- **Rotation:** 1/0 before and after.
- **Gravity:** references at the start and end.
- **Display APK:** reinstalled at release.

Kept here: `judge.json`, `g20.json` (the folder listing and each capture's report), `meta.json`, and the two grid dumps with their screenshots.
