# Zoom by CONTROL_ZOOM_RATIO (issue #113 part 2)

Before: the app zoomed only by `SCALER_CROP_REGION`, a centred crop of the active array.

After:
- From API 30, on a camera whose `CONTROL_ZOOM_RATIO_RANGE` goes past 1, a zoom with no pan is requested as `CONTROL_ZOOM_RATIO`. The crop region is then the whole active array: the HAL zooms, and on a logical multi-camera it may switch lens.
- A pan (Stitch's crop drive) still uses the crop region, with the ratio set to 1.
- AF regions follow the zoomed field's coordinates.
- `PhotoSaver.planeFor` maps a crop the HAL reports with a ratio back to the sensor (`CameraController.sensorCrop`), so the object-plane model sees the same field as before.
- The app logs `zoom by CONTROL_ZOOM_RATIO (ratio range …)` when it switches path.

SM-N950F support, from a read-only `dumpsys media.camera` on the phone (API 33): `android.control.zoomRatioRange` is [1, 10] on cameras 0 and 2 and [1, 4] on camera 1. `availableMaxDigitalZoom` gives the same maximums. None of the cameras is a logical multi-camera, and none goes below 1×. So on this phone the ratio path adds no lens switch and no zoom below 1×; its observable effect is only that the HAL, not the app, does the crop. Zoom below 1× (ultra-wide logical cameras) is not in this part: the app's zoom stays at 1× or more.

Tests: `ZoomRatioTest` (JVM). It checks `sensorCrop` at ratio 1, the whole array at ratio 2, a 4:3 crop inside a 16:9 zoomed field, and agreement with the crop-region path's centred crop. It also checks when the ratio path is used: API 30 or later, a range past 1, no pan. The test does not compile on main.

## Predictions (committed before any phone reading)

Each photo is a `photo` intent with `--ef focus_d 8.5 --ez torch true`, so the thin-lens focal length is the same in every run. A is main (38bbb68), B is this branch, run in that order on the same static bench.

| Check | Prediction |
|---|---|
| `image.plane_model.f`, A at zoom 2 vs B at zoom 2 | equal within 0.5 % |
| `image.plane_model.f`, B at zoom 2 / B at zoom 1 | 2.00 ± 0.02 |
| app log | B logs `zoom by CONTROL_ZOOM_RATIO (ratio range 1.00-10.00)`; A logs no such line |
| field of view: NCC of the 8×-downsampled lumas, A zoom 2 vs B zoom 2 | above 0.8 |
| field of view: NCC of B zoom 2 vs the centre half of B zoom 1, upscaled 2× | above 0.8 |

The two NCC checks hold only if the scene has texture. If the 8×-downsampled luma of A at zoom 2 has a standard deviation below 2 grey levels, both are reported as not measured.

## Phone A/B (2026-12-06, SM-N950F, portrait, rotation 1/0 before and after, battery 24.7–25.0 °C, 39 s)

Run in `run1-ab-76226a1/`: reports, app logs, `run_log.txt`, `ncc.json`, the downsampled images and the script that computed the NCC (`zoom_ncc.py`). The full-size photos were deleted from the phone and are not committed. The scene is a PCB lying on the calibration card.

| Check | Result | Prediction |
|---|---|---|
| `plane_model.f`, A at zoom 2 vs B at zoom 2 | 6792.72 vs 6797.22 (+0.07 %) | met |
| `plane_model.f`, B at zoom 2 / B at zoom 1 | 6797.22 / 3396.36 = 2.001 | met |
| app log | B: `zoom by CONTROL_ZOOM_RATIO (ratio range 1.00-10.00)`; A: no such line | met |
| texture: std of the 8×-downsampled A zoom 2 luma | 41.6 grey levels (so the NCC checks count) | — |
| NCC, A zoom 2 vs B zoom 2 | 0.990 | met |
| NCC, B zoom 2 vs the centre half of B zoom 1 | 0.969 | met |
| control: NCC, B zoom 2 vs the whole of B zoom 1 | −0.18 | — |

So the HAL's ratio zoom gives the same field as the crop-region zoom, and the plane model's focal length agrees with it to 0.07 %.

Not measured:
- Super-res at zoom 2. `SuperRes` crops the RAW frame itself, from `cropRegion`, on the assumption that RAW is not cropped by the zoom ratio.
- A Stitch run. Its centre tile has no pan and goes through the ratio path, while the other tiles use the crop region.
- A pinch zoom by hand. It reaches the same request builder as the intent's `zoom`.
