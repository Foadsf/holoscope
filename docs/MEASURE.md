# Measuring on the object plane

How Holoscope turns pixels into millimetres, and how a phone is calibrated for it. The model lives in `core/src/measure.cpp` (the app calls it through the C ABI). Its Python twin is `python/holoscope/measure.py`, and `python/tests/test_measure.py` checks that the two agree to 1e-9 mm.

## Why a plane model

A phone held over a specimen is almost never parallel to it. On the test phone's stand, the camera looked down at 15.9° from vertical. In the photo that changed the card ruler's local scale by 25 % from one end of its 50 mm to the other. With one global µm/px, every card interval of 300 px or more was off by up to 10.4 %.

A tilted camera sees a plane through a perspective: its scale changes linearly across the field, along the direction of the tilt. The image's own scale (foreshortening along the tilt) changes as the square of the distance. The accelerometer measures that tilt directly, because at rest it reads the reaction to gravity, and a specimen on a table lies flat.

## The model

An image point (x, y) of a W × H image maps to plane millimetres in four steps:

1. **Radial distortion**, inverse form: p_u = c + (p − c)(1 + k1 r² + k2 r⁴), with r = |p − c| / norm. The centre c is ((W − 1)/2, (H − 1)/2) and norm is half the image diagonal, so k1 and k2 do not depend on the image size.
2. **Pinhole ray**: r = ((x_u − cx)/f, (y_u − cy)/f, 1), where f is the focal length in pixels.
3. **The plane**: it lies at distance H along the gravity direction d (a unit vector in the camera frame: x right, y down, z forward). The ray meets it at X = H r / (r · d).
4. **Plane axes**: e1 is the camera x axis with its gravity component removed, and e2 = d × e1. The plane coordinates are (X · e1, X · e2). For a level camera these are the image axes.

Gravity in the camera frame comes from the accelerometer, read in the device frame, and the camera's `SENSOR_ORIENTATION`:
- the camera's y axis is the device's −y axis turned clockwise by the orientation;
- its z axis is −z for a back camera and +z for a front camera;
- x = y × z.

For the test phone (back camera, orientation 90) this gives camera x = device −y, camera y = device −x, camera z = device −z. The front-camera mapping has not been verified on a phone.

**Zoom and stream size.** The centre c, norm and f above are those of the full field: the active pixel array, which is what the calibration photo shows at zoom 1. Every other stream (the preview, a zoomed photo) shows a part of that array: the zoom crop (`SCALER_CROP_REGION`) cut to the stream's aspect about its centre. Its model is the full-field one expressed in the stream's pixels (`Plane.streamField`, `Plane.forField`). With s stream px per array px and (l, t) the field's top-left corner, c = ((W_array / 2 − l) s − 0.5, (H_array / 2 − t) s − 0.5), norm = half the array's diagonal × s, and f = f_array × s. At zoom 1 with the array's aspect this is the formula of step 1, so a full-size photo is unchanged. At 2× zoom, f and norm double in the photo's pixels. On the test phone, the recorded µm/px at zoom 1 against zoom 2 is 1.9986, and matching the zoom-2 photo to the zoom-1 photo's centre gives an optical ratio of 2.000 (2026-12-04, image calibration at 8.50 D).

**Live measurements.** The Measure mode's segment is measured by `PlaneMeasureEngine` on the preview's model: the same `PhotoSaver.planeFor` that writes a photo's `plane_model`, at the preview size. Its end points are normalised over the preview buffer, so pixel x = u W − 0.5. The engine reports no uncertainty yet, because the calibration does not store its own. On the test phone the default segment, (0.4, 0.5)–(0.6, 0.5) of the buffer, measured 27.711 mm live against 27.682 mm from the next photo's recorded model at zoom 1 (+0.11 %), and 13.852 mm against 13.849 mm at zoom 2 (+0.02 %).

## What each photo records

The app averages the accelerometer over the 500 ms before the shutter and stores the plane model in the photo, in two places: the PNG's `holoscope` iTXt chunk and the report's `image` block. The record holds:
- `plane_model`: k1, k2, cx, cy, norm, f, down and height_mm;
- `gravity`: the mean, the standard deviation and the sample count;
- `tilt_deg`;
- `um_per_px_x` and `um_per_px_y` at the image centre;
- `scale_source`;
- `plane_from` (`gravity`, or `image` when a stored image normal set the plane), `gravity_down` (gravity in the camera frame, whatever set the plane) and `pose_moved_deg` (how far gravity has turned in the camera frame since the calibration photo).

The capture file also carries the raw accelerometer events around the shutter (`/sensor/accelerometer`), so the host can recompute gravity.

Until the camera is calibrated, f and H come from the thin lens at the reported focus:
- f = v / pitch, where v = 1 / (1/F − D) is the image distance;
- H = u · d_z, where u = 1/D is the focus distance.

Reported focus distances carry each lens's calibration bias, so this scale is marked approximate (`scale_source` `focus_model`, and "≈" in the app).

## Calibrating a phone

The calibration is per camera and is stored on the phone (SharedPreferences `calibration`). It has two parts.

**1. Lens (f, k1, k2): once per phone.**
- Take a photo of one or more straight rulers, ideally covering both image axes. The rulers need not lie at the same height, because only their shape is used.
- On the host, run `python -m holoscope.calib photo.png truth.json`. It finds every tick (`ruler_ticks`, with a projective re-numbering so that a missing tick cannot shift the count), then fits f, k1 and k2 so that, on the gravity plane, every ruler is straight and evenly spaced. Gravity stays fixed from the photo.
- It prints the extras for `am start … --es action calibrate --ef f_px F --ei width W --ef k1 K1 --ef k2 K2`.
- The tilt helps here: under tilt, the scale gradient across the field pins f. On a level phone, f is weakly determined but also matters little.

**2. Plane distance: once per focus setting.**
- Run `am start … --es action calibrate --ef focus_d D --ef length_mm L --ef x0 … --ef y0 … --ef x1 … --ef y1 …`.
- The app takes a photo and stores the H that makes the image segment measure L. Photos within 0.02 D of that focus then use it (`scale_source` `ruler_calibration`).
- The scale-against-focus curve that removes this per-focus step is G-SCALE-2's job.

**3. Plane from the image (instead of gravity).** The plane is the card, not the table, and the accelerometer carries a bias, so the plane's orientation comes from the card's own features and gravity is the cross-check (docs/GATES.md).
- Mark each ruler in `truth.json` with `"role": "fit"` or `"role": "validate"`.
- On the host, run `python -m holoscope.calib photo.png truth.json --pose`. It fits k1, k2, the plane's tilt from gravity (tx, ty) and its distance H so that, on one plane, every fit ruler's ticks lie on a straight line at the ruler's true pitch (`fit_pose`). Two parallel rulers at different image heights fix both tilt components: their perspective convergence and their pitch ratio. The focal length stays at its prior, because one view of a nearly fronto-parallel card does not determine it (on the 2026-12-04 bench its fitted 1-sigma exceeded f itself). It reports each parameter's 1-sigma and the angle between the image normal and gravity.
- It prints the extras for `--es action calibrate --ef f_px … --ef k1 … --ef k2 … --ef nx … --ef ny … --ef nz … --ef gx … --ef gy … --ef gz … --ef height_mm H --ef focus_d D`: the lens, the image normal with the gravity its photo recorded, and H at that focus.
- Later photos take the stored normal, turned by however gravity has turned in the camera frame since (`pose_moved_deg`), so a phone that moves keeps the plane where the card is. At a calibrated focus their `scale_source` is `image_calibration`.

`--ez reset true` clears a camera's calibration.

## Judging it

`python -m holoscope.gates.scale photo.png truth.json` measures G-SCALE-1 with the plane model the photo carries, so whatever correction the app applied is included:
- every pair of truth ticks at least 300 px apart, with both ends inside the central 80 % of the field, must be within max(0.5 %, 1 object pixel);
- an interval's endpoints are tick positions from straight-line fits over ±3 mm of ticks, never single ticks, and each interval carries its truth uncertainty (k = 2) from the scatter of those fits, the card's relative scale uncertainty between features and its absolute scale uncertainty (`card_abs_uncertainty`: 0.36 % for the calibration card, which only a flatbed scan references); an interval whose uncertainty exceeds a third of its tolerance is not evaluated, and an axis with none left is `UNMEASURED`;
- `relative` reports, apart from the verdict, each held-out ruler's fitted pitch against each fit ruler's divided by their nominal ratio (for the inch ruler against the mm ruler, the print's consistency with 25.4 mm per inch); the absolute scale cancels there;
- the intervals are judged separately per image axis, and both axes need truth;
- when rulers carry roles, the verdict uses only the `validate` rulers (a hold-out by feature), and the `fit` rulers are reported apart (`fit_x`, `fit_y`).

`--model fitted.json` measures with another plane model: an offline check, reported as `OFFLINE`, never gate evidence.

## Known limits

- **Accelerometer bias.** The test phone reads |a| = 10.20 m/s² at rest, against 9.81 m/s², so its accelerometer carries a bias. That puts roll and pitch off by up to about 1°, and over half the field a 1° error is roughly a 0.9 % scale gradient. The fitted f absorbs part of the error when the tilt at measurement time matches the tilt at calibration. A six-position (or in-use) accelerometer calibration is planned.
- **One plane.** The model is one plane; the card is not flat. The joint fit of the card's shape with the distortion is the next step (docs/GATES.md).
- **Without an image normal the specimen must be horizontal.** The gravity model assumes the specimen lies normal to gravity. A sloped specimen needs a reference in view (part 3).
- **Truth along both axes.** The card's long printed rulers (0–50 mm and 0–2 in) locate to 2–4 µm per tick, but they run along one axis at a time. The other axis has only the grid's edge rulers, whose ticks are faint dashes beside the dark grid and scatter by 37–58 µm, and the reticle, whose 0.1 mm ticks the phone does not resolve, so the reticle is an orthogonality check only. A grid edge ruler's full span then carries 0.35–0.57 % (k = 2), above a third of the 0.5 % tolerance, so on each bench one axis is `UNMEASURED` (`docs/evidence/G-SCALE-1/2026-12-04-card-pose-holdout/`).
