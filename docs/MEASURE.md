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

## What each photo records

The app averages the accelerometer over the 500 ms before the shutter and stores the plane model in the photo, in two places: the PNG's `holoscope` iTXt chunk and the report's `image` block. The record holds:
- `plane_model`: k1, k2, cx, cy, norm, f, down and height_mm;
- `gravity`: the mean, the standard deviation and the sample count;
- `tilt_deg`;
- `um_per_px_x` and `um_per_px_y` at the image centre;
- `scale_source`.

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

`--ez reset true` clears a camera's calibration.

## Judging it

`python -m holoscope.gates.scale photo.png truth.json` measures G-SCALE-1 with the plane model the photo carries, so whatever correction the app applied is included:
- every pair of truth ticks at least 300 px apart, with both ends inside the central 80 % of the field, must be within max(0.5 %, 1 object pixel);
- the intervals are judged separately per image axis, and both axes need truth.

## Known limits

- **Accelerometer bias.** The test phone reads |a| = 10.20 m/s² at rest, against 9.81 m/s², so its accelerometer carries a bias. That puts roll and pitch off by up to about 1°, and over half the field a 1° error is roughly a 0.9 % scale gradient. The fitted f absorbs part of the error when the tilt at measurement time matches the tilt at calibration. A six-position (or in-use) accelerometer calibration is planned.
- **The specimen must be horizontal.** The model assumes the specimen lies flat, normal to gravity. A sloped specimen needs a reference in view.
- **No y-axis truth yet.** On the 2026-12-04 bench, the only y-axis truth (the steel ruler) rests on the card at one end. It is neither on the card's plane nor flat, so G-SCALE-1 has x-axis evidence only (`docs/evidence/G-SCALE-1/`).
