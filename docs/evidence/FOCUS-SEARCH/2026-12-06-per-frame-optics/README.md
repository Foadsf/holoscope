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

## Phone runs (2026-12-06, SM-N950F, portrait, rotation 1/0 before and after each, battery 24.2–26.7 °C)

There were three holds, 471 s + 44 s + 44 s = 559 s in all. Each ended with its own files deleted and the display build reinstalled.

**Run 1, `run1-surface-ab-98b8a74/`: Surface by hand on A, then on B.**

| Check | A (main) | B (fix) | Prediction |
|---|---|---|---|
| status | ok | ok | met |
| lo, hi, n, slices_from | 7, 10, 25, photo 4032x3024 | 7, 10, 25, photo 4032x3024 | — |
| `dof_d` | 0.496071842636514 | 0.496071842636514 | met |
| formula at f = 4.30 mm, N = 1.70, 5.645 mm / 4032 px, CoC 2 px, ref 8.5 | 0.496071744, 2.0e-7 relative from both reports | | met |
| `fit_half` | 8 | 8 | met |

Both runs warned "no focus peak found: the stack is centred on the focus in use", as on this bench before.

In run 1 the photo and Super-res intents sent after B's Surface shot got no report and wrote no file. After a Surface shot, `SurfaceActivity` is on top. `MainActivity` is `singleTop`, so `am start -n .MainActivity` most likely creates a second instance, whose camera never becomes ready. This was already the case on main and is not changed here; it is reported as a separate finding. Runs 2 and 3 started from a fresh launch with no Surface shot.

**Run 2, `run2-sr-dark-98b8a74/`: photo and Super-res intents on B, no torch.**

| Check | Result | Prediction |
|---|---|---|
| photo, zoom 1 and zoom 2: `focal_length_mm`, `aperture` | 4.30, 1.70 at both | met |
| Super-res status, zoom 1 and zoom 2 | ok, ok (verdict `no_gain`) | met |
| `params.zoom` | 1, 2 | met |
| `raw.size`, `super_res.out_size` | [1600, 1200] and [3200, 2400] at both | met (`raw.size` the same) |
| `params.crop` at zoom 2 | [1216, 912, 1600, 1200], the same as at zoom 1 | **not met** |
| DNG NCC | 0.20, but the 8 × 8 block means have a std of 0.74 DN: too dark to compare | not measured |

The crop prediction was wrong about the design, not about the app. `SuperRes.crop` takes the zoom's view and caps it at `MAX_CROP_W` x `MAX_CROP_H` (1600 x 1200) about its centre. At zoom 1 the view is 4032 x 3024 and at zoom 2 it is 2016 x 1512; both are larger than the cap, so both give the same centred 1600 x 1200. That crop lies inside the zoom-2 view, so the result covers what the user sees.

**Run 3, `run3-sr-torch-98b8a74/`: run 2 again with the torch on (photo intents `--ez torch true`, which Super-res inherits).**

| Check | Result | Prediction |
|---|---|---|
| Super-res status, zoom 1 and zoom 2 | ok, ok (`no_gain`) | met |
| `params.crop`, `raw.size`, `out_size` | the same as run 2 at both zooms | — |
| texture: std of the 8 × 8 block means, zoom 1 | 136.8 DN | — |
| DNG NCC, zoom 1 vs zoom 2 | 0.9992 | met |
| control: zoom 2 vs the centre half of zoom 1 (as if the HAL zoomed RAW 2×) | 0.155 | — |

So the HAL does not zoom RAW by `CONTROL_ZOOM_RATIO`, and Super-res at zoom 2 crops the same sensor region as at zoom 1. The path left unmeasured by #162 works on this phone.
