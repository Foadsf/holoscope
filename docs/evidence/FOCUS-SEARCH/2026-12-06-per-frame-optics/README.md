# Per-frame focal length and aperture (issue #113 part 3), and Super-res at zoom 2 (#162 follow-up)

Before, three places took the lens from the characteristics' first listed value (`[0]`), so a zoom lens or a variable aperture was never followed:
- `CameraController.focalPx`, used by the shake model and the live overlays;
- `StackShot`, for the focus-breathing scale;
- `SurfaceMode`, for the depth of field that sets the DFF fit window.

After, each takes the newest capture result's `LENS_FOCAL_LENGTH` and `LENS_APERTURE` (`CameraController.focalMm`, `fNumber` and `lensValue`). It falls back to the first listed value, then to the old default. `PhotoSaver` and `DngPack` already read the capture result.

SM-N950F, from a read-only `dumpsys media.camera` (API 33): camera 0 lists one aperture (1.7) and one focal length (4.30 mm), and its sensor is 5.645 x 4.234 mm. So on this phone the per-frame values are the listed ones, and nothing observable should change. The phone run checks that, and that Surface still runs end to end. It cannot show the benefit, which needs a zoom lens or a variable aperture.

Test: `LensValueTest` (JVM). The frame's value wins, including when it is not the first listed. Without one, the first listed value is used; with neither, the default. It does not compile on main.

## Predictions (committed before any phone reading)

A is main (69ff0f3), B is this branch, on the same bench.

| Check | Prediction |
|---|---|
| Surface tab, after a focus drag, then the shutter, on A and on B | status ok on both. Each report's `params.dof_d` equals `DepthFromFocus.dofDiopters` from its own `lo` and `hi` (ref = (lo + hi) / 2), with f = 4.30 mm, N = 1.70, pixel = 5.645 mm / the width in `slices_from` and CoC 2 px, to 1e-6 relative. `fit_half` is the same on both builds when `lo`, `hi` and `n` are the same. |
| Photo intent on B, `focus_d` 8.5 | `image.focal_length_mm` 4.30 and `image.aperture` 1.70 |

Super-res at zoom 2, the riskiest path left unmeasured by #162 (Super-res crops the RAW frame itself, from `cropRegion`). This runs on B only:
1. a `photo` intent at zoom 1, then `super_res` with `--ei frames 2 --ez dng true`;
2. a `photo` intent at zoom 2, which leaves the zoom at 2, then the same `super_res`.

| Check | Prediction |
|---|---|
| status, both zooms | ok (on a static bench the verdict may be `no_gain`) |
| `params.zoom` | 1, then 2 |
| `params.crop` at zoom 2 | the centred half of the zoom-1 crop in each dimension, ± 2 px |
| `raw.size` | the same at both zooms |
| first DNG frame, zoom 2 vs zoom 1 (NCC of 8 × 8 block means of the CFA) | above 0.9: the RAW frame is not zoomed by `CONTROL_ZOOM_RATIO`, so the crop is applied once |

If that last NCC comes out low, the HAL zooms RAW by the ratio, so Super-res at zoom 2 crops an already zoomed frame. That would be a bug in #162, to be fixed before part 4.
