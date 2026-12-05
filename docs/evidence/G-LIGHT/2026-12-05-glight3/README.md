# G-LIGHT-3 precondition on the bench, 2026-12-05

G-LIGHT-3 (`docs/gates/CAPTURE.md`) self-calibrates the torch's position from the blade's specular highlight. The highlight gives a ray, reflected about the blade plane whose pose comes from the card, and the card's shading fixes the distance along that ray.

**Check.** The torch-only image of the fresh interleave `lled2b1` was taken at 02:08 on 2026-12-05: 640 × 480, 1 ms, ISO 64, linear tonemap. Its run and report are in `docs/evidence/G-LED/2026-12-05-led2b/` on #39. The image is the mean over 50 lit frames of lit minus the interpolated unlit neighbours (`torch_only_lled2b1.png`, scaled to its 99.9th percentile).

**Finding.** The blade shows no specular highlight of the torch. It is dark in the torch-only image: lying nearly flat, it mirrors the torch away from the camera. The only glints are:
- a streak along the edge of the steel ruler at the right of the frame (233 pixels saturated in lit frames);
- a small spot on the pearl-headed pin at about (197, 381).

**G-LIGHT-3 UNMEASURED.** Its method needs the blade's highlight in view, and this scene has none. The phone and scene were not moved for this. A variant using the pin's spherical highlight, or the ruler's glint, would be a new gate written before its first run (G-LIGHT-3b), so it is not done here.
