# G-UX-13 (every gallery cell in the accessibility tree), 2026-12-04, test phone on its stand

The gate in `docs/gates/UX.md` was committed (009ebe7) before either run. Capture: `android/ci/ux_audit.py <run> --g13`. Judge: `python -m holoscope.gates.ux <run> --g13`. Both runs used the same 51 photos within two minutes of each other, with no system setting changed; `accelerometer_rotation` 1 and `user_rotation` 0 before and after.

| Part | control: main 5cb56bf | fix |
|---|---|---|
| Lattice | **FAIL**: 31 of the 32 visible cells; the first node in tree order is the second cell ([369,180]), and the newest photo is missing | **PASS**: 32 cells, 4 columns × 8 rows, in row-major order from the top-left ([12,180]) |
| Tap on the first node | PASS (opens the second photo, the first node in the tree) | PASS (opens the newest photo) |
| Labels (G-UX-7 in the gallery) | **FAIL**: the scrollable grid has no content description | **PASS** |

Negative control: the lattice check also fails on the `gallery.xml` of all four G-UX-12 runs (`../2026-12-04-portrait-g12/`), with the same missing first cell.

The two `gallery.png` screenshots are byte-identical (same SHA-256), so the fix changes the accessibility tree and not what is drawn.

## Cause

GridView measures its first cell, marks that cell's layout params `forceAdd`, and hands the view back to the adapter at layout. The adapter replaced the params on every `getView`, which dropped the mark. The cell was then attached with `attachViewToParent` instead of being added, so it had no window: it was drawn but left out of the accessibility tree. The fix (`GalleryActivity.cellSize`) sizes the cell in its existing params. The grid also gets a content description ("Captures, N photos").

Only this pair of runs separates the cause: between them, the only change to the cells is how their size is set. The grid's own label does not add or remove child nodes.

## Not verified

- TalkBack itself was not run. The gate reads the tree that TalkBack and uiautomator share.
- Run on the test phone only, at API 33. No other Android version was run.
