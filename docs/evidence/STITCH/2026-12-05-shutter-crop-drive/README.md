# Stitch mode on the phone, from the shutter, with the crop drive

Two runs on the SM-N950F on 2026-12-05, on the bench as it lay: wood, a calibration card, a ruler and a razor blade. **Nothing on the bench moved.** Each run was armed by an intent (`--es action stitch --ez arm true --es drive crop`), then started by a tap on the app's own shutter in Stitch mode (`adb shell input tap` at the shutter's position from a UI dump). The crop drive pans the zoomed crop region (zoom 3) a little at a time to each tile position. The live tracker measures that image motion as it would a sliding specimen, and takes each tile when the view is on target and still. **Tiles moved by hand are not measured here.** Both runs are automated captures (`"source": "automated"`).

## Run 2, the evidence: final build (`report_run2.json`)

- **Build:** app/stitch with the exposure and white-balance lock, rebased on main a903209.
- **Run:** 9 tiles of 2016 × 1512 (full-resolution stills, halved) joined into a 4840 × 3632 mosaic, `stitch_20261205-124603.png`, 17.6 MB. Its SHA-256 is 39f334cdec4b9fae29206b4c580faec49a3bfd61da07b895158c11799161e8b1. It is not committed: a quarter-size copy and a full-resolution crop are.
- **Registration:**
  - 20 tile pairs overlap. 15 matched and 0 were rejected; 5 had no correlation peak and are placed through the others.
  - The seam RMS after the adjustment is 0.96 px.
  - The tracker followed 446 live frames and lost none.
  - With exposure and white balance held, the tile gains were 0.993–1.005.
- **Time:**
  - From the tap to the saved mosaic took 33.4 s, of which 26.0 s was capture, with the crop drive's pace setting most of it.
  - **result_ms 5722**: from the last tile's shutter to the saved mosaic (registration 2.7 s, blend 1.4 s, PNG 0.8 s). G-TIME-6's target for stitching 3 × 3 captured tiles is 30 s.
  - No prediction was committed before this run, so this is a measurement, not a gate verdict.
- **Gallery:**
  - The mosaic is listed first in the in-app gallery (`screen_run2_gallery.jpg`).
  - It opens in the viewer, upright, captioned with its file name (`screen_run2_viewer.jpg`).
  - The viewer's pinch zoom is the existing gesture (1–8×). It was not exercised here, since adb cannot pinch.
- **Guide:** `screen_run2_guide.jpg` shows the guide during the run: "Stitch: taking tile 2 of 9…", the next tile's frame, and the grid map with tile 1 taken.

## Run 1: before the exposure lock (`report_run1.json`)

- **Build:** the same code on main 870e5a1, without the exposure and white-balance lock.
- **Result:** a seamless 4840 × 3630 mosaic. 17 of 20 pairs matched and 0 were rejected; the seam RMS was 0.08 px and result_ms was 5859.
- **Exposure:** auto exposure changed as the view panned between dark wood and the white card (ISO 160 during the run, 250 after). The tile gains reached their 0.7 and 1.4 limits. That is why a run now locks exposure and white balance.

## Not measured

- Tiles moved by hand, sliding the specimen or moving the phone. Neither the hand-held tracking, nor the speed of the guide, nor the result on a moving bench is measured.
- G-STITCH-1 (a truth length across tiles within max(0.5 %, 2 px); seam residual ≤ 1.0 px). No truth length was set up. The crop-driven tiles are 3× digital crops of one sensor area, so they test the pipeline, not the optics.
- The mosaic carries no scale yet (`um_per_px` null; "stitch: the mosaic carries no scale yet").

Both holds took the phone lock and kept rotation at 1/0. The battery was at 35.2 and 35.6 °C. The display APK was reinstalled at the end of each.
