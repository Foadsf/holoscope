# G-UX-20: the gallery shows the user's captures, with the test output behind a toggle

The test phone on its bench, 2026-12-05, with the pin on Auto and `accelerometer_rotation` 1, `user_rotation` 0, read before and after. Captured with `android/ci/ux_audit.py --g20` and judged with `python -m holoscope.gates.ux <run> --g20`.

Each run folder has the dumps, the app's `holoscope.ui` log, and `g20.json`: the folder listing before and after, and each photo's report as read with `cat`. It also has the judge's `result.json` and 0.4-scale JPEGs, with the SHA-256 of the full PNGs.

The folder held 118 captures. By the rule, applied in Python apart from the app, 6 are the user's and 112 are test output. The 6 are `photo_yyyymmdd-hhmmss` names whose reports predate the "source" field. Whether each came from the UI shutter cannot be told from these files; the gate counts them as the user's.

## Run 1

| Build | APK SHA-256 | default | toggle | newest | nothing deleted | labels |
|---|---|---|---|---|---|---|
| Control: main 870e5a1 | c74d3bc7… | FAIL | FAIL | FAIL | PASS | FAIL |
| Head 9c078f5 | e9e85aaa… | PASS | PASS | PASS | PASS | PASS |

- **Control.** It listed all 118 captures ("Captures · 118") and had no toggle. Its labels part fails only because `grid-all` was never captured.
- **Head, default view.** It showed "Captures · 6" and "Show test captures (112)", with exactly the 6 expected photos.
  - The newest, `photo_20261205-122317.png`, showed its thumbnail 9 ms after the tap, the preview at 391 ms and the full image at 780 ms.
- **Head, with test captures.** It showed "Captures · 118" and "Hide test captures (112)". The first cell was the newest file in the folder, `photo_20261205-132032_raw.png`, shown at 36 / 282 / 405 ms.
- **Nothing deleted.** Every file in the first listing was still there at the end.
- **Listing cost.** The app logged "gallery listed 118 captures: 6 user, 112 test, 180 ms". The listing and the report reads run on the UI thread when the gallery opens.
