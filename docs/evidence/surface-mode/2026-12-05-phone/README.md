# Surface mode on the phone, from the shutter (2026-12-05 12:29–12:32)

One run of the debug build of this branch's head (473b263) on the test phone, camera 0, through the UI. `run.txt` is the script's log; `report_20261205-123000.json` is the app's own report of the run.

## Steps

1. The app is started and the Surface tab tapped (`1_surface_mode.png`). The tab is available: the shutter reads "take a focus stack and map the surface height".
2. The shutter is tapped at 12:29:59 (`2_running.png`).
3. The app runs a focus search over the lens's range; its peak is 3.54 D.
4. It takes 25 full-resolution stills (4032 × 3024, NV21) from 2.04 to 5.04 D. Every slice settled at its request. It feeds them to the core's depth from focus, with the thin-lens breathing scale and the window from the depth of field (0.51 D at this resolution, fit_half 4).
5. The report is written 74 s after the tap: 38 s capture, 0.6 s for the core's finish, the rest saving the 12 MP all-in-focus PNG.
6. The result screen opens on its own (`3_result.png`).
7. A box dragged on the map gives that region's Ra and Rq (`4_region.png`).
8. The gallery lists the run's height map and all-in-focus image as its two newest tiles (`5_gallery.png`). Tapping the height map opens the same result screen (`6_gallery_open.png`).
9. Files kept here:
   - `height_map.png`: as saved for the gallery, turned upright.
   - `aif_1008.png`: the all-in-focus image, downscaled from 4032 × 3024 and turned upright.
   - The screenshots, downscaled to 720 px wide.

## What it shows, and what it does not

- **Units:** the camera reports its focus distance as CALIBRATED. In this build (473b263) heights were therefore shown in µm, or in mm from 1 mm on, above the plane fitted to the cells with a depth. Without that flag they would read "relative". Since bdbaa24 they read as approximate; see the label check below.
- **The scene:** the phone looks obliquely at a desk about 300 mm away, from the temporary position after the morning's move.
- **Coverage:** 5.1 % of cells have a depth (38,504 of 762,048), scattered.
- **Map limits:** −148 to +104 mm, the 2nd–98th percentile. These are not surface heights. The core's VALID flag passes many cells without a single focus peak, and G-TOPO-DFF-1b's dominance rule is not applied on the phone. The on-screen note says so.
- **What this run demonstrates:** the mode works end to end from the shutter, it is honest about its gates, and its results reach the gallery.
- **What it does not demonstrate:** height accuracy. G-TOPO-DFF-1 and G-TOPO-DFF-1b still FAIL, as the app states on screen and in every saved map.
- **Bench state:** the lock was held 12:29:39–12:31:59, and the battery was at 34.2 °C. Settings were the same before and after: user rotation 0, accelerometer rotation 1. The display APK was reinstalled afterwards, and its sha256 was checked against the file.

## Label check on bdbaa24 (12:49–12:52)

The orchestrator asked for heights to read as approximate, because the CALIBRATED flag is the camera's own claim. The same run through the UI on bdbaa24 is in `label-check-bdbaa24/` (`legend.png` is the bottom of the result screen).

- **Scale bar:** reads "≈ −145.52 mm … ≈ 95.92 mm, height above the fitted plane, ≈ µm (from the lens's reported focus, not verified)".
- **Ra/Rq:** carry "≈".
- **Sparse line:** "Sparse: only 9.7 % of cells have a depth. Read this map as scattered points, not a surface." This is the whole map's coverage, `valid_fraction` 0.0966 in the report; it is shown below 20 %.
- **FAIL note:** stays.
- **Bench state:** lock held 12:49:25–12:51:45, battery 35.9 °C, settings 0/1 before and after. The display APK (86b817…) was reinstalled after the run.
