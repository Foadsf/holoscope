# G-TOPO-TWIN-2 on a rendered handheld burst (twin, never a phone result)

Scene: a printed texture on a plane at 100 mm, with blocks raised 0.1 mm (the blade's thickness) and 0.5 mm, ray-cast by `holoscope.topo.mv`. The burst: 38 frames at 20 fps along an arc ±26 mm that keeps looking at the target, with a roll wobble. Gyro and accelerometer run at 500 Hz from the exact trajectory, with white noise (0.004 rad/s, 0.03 m/s²) and constant biases. The estimator sees only the images and the IMU. It runs the holoscan-core pose stage ported unchanged (gyro-seeded KLT tracks, keyframes, linear init, rolling-shutter BA, loose IMU scale, VI-BA), then the plane sweep with SGM on the middle frame against the four farthest frames. Heights are taken along the reference's optical axis, above a plane fitted to the base around each block.

| Scale | Seeds | BA rms | Scale error before correction | 0.1 mm step | 0.5 mm step | T | Gate |
|---|---|---|---|---|---|---|---|
| card-like (a printed 20 mm length on the base) | 0–3 | 0.016–0.031 px | −7.4 % to +1.1 % | 0.087–0.099 mm | 0.488–0.497 mm | 0.038 mm | **pass** 4/4 |
| IMU only (VI-BA) | 0–3 | same | same | 0.094–0.103 mm | 0.489–0.527 mm | 0.035–0.038 mm | **pass** 4/4 |

T = 3·δd·z²/(f_px·B), with δd = 0.1 px, z = 100 mm, f_px = 3071 and B the median source baseline (25.6–27.8 mm). Both steps satisfy T ≤ h/2, so both are evaluable.

Two findings shaped the defaults:
- **Labels must be finer than the heights measured.** With 192 sweep labels over 85–115 mm (0.16 mm per label), the 0.1 mm step read 0.115 mm even with exact poses, because sub-label refinement locks toward the labels. 512 labels (0.06 mm) fix it.
- **The IMU's metric scale is the weak part at this scale.** It is up to 7.4 % off with a claimed σ of 2 %. The 0.5 mm step then reads 0.527 mm, near the tolerance. A printed length in view (the card) removes that.
