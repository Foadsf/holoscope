"""Optical and sampling limits of a bare phone camera used as a microscope.

Every number in docs/GATES.md that depends on the optics comes from :func:`limits`, fed only with values the camera
reports in its static characteristics (focal length, f-number, pixel pitch, closest focus). Thin-lens, paraxial,
focus distance measured from the lens. No measured value enters here.

    python -m holoscope.optics --focal-mm 4.30 --f-number 1.70 --pixel-um 1.40 --focus-diopters 10 --width 4032 \\
        --height 3024
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass

WAVELENGTH_UM = 0.55  # green, the peak of the luminance response
COC_PX = 2.0  # circle of confusion for depth of field: two pixels (one Bayer period)


@dataclass(frozen=True)
class Limits:
    focus_diopters: float
    object_distance_mm: float
    magnification: float
    object_pixel_um: float
    nyquist_lp_mm: float
    na_object: float
    diffraction_cutoff_lp_mm: float
    rayleigh_um: float
    limit_lp_mm: float
    limited_by: str
    field_mm: tuple[float, float]
    dof_mm: float
    dof_diopters: float
    sr_ceiling_lp_mm: float


def limits(focal_mm: float, f_number: float, pixel_um: float, focus_diopters: float, width: int, height: int,
           wavelength_um: float = WAVELENGTH_UM, coc_px: float = COC_PX) -> Limits:
    """Limits at one focus setting (diopters > 0)."""
    if focus_diopters <= 0:
        raise ValueError("focus_diopters must be > 0 (a finite object distance)")
    u_mm = 1000.0 / focus_diopters
    if u_mm <= focal_mm:
        raise ValueError("object inside the focal length")
    m = focal_mm / (u_mm - focal_mm)
    obj_px_um = pixel_um / m
    nyq = 1000.0 / (2.0 * obj_px_um)
    pupil_radius_mm = focal_mm / f_number / 2.0
    na = math.sin(math.atan(pupil_radius_mm / u_mm))
    cutoff = 2.0 * na / (wavelength_um / 1000.0)
    rayleigh = 0.61 * wavelength_um / na
    lim = min(nyq, cutoff)
    # Depth of field (object side) for a circle of confusion c on the sensor: total ~ 2 N c u (u - f) / f^2.
    c_mm = coc_px * pixel_um / 1000.0
    dof = 2.0 * f_number * c_mm * u_mm * (u_mm - focal_mm) / focal_mm ** 2
    dof_d = dof / u_mm ** 2 * 1000.0
    return Limits(
        focus_diopters=focus_diopters, object_distance_mm=u_mm, magnification=m, object_pixel_um=obj_px_um,
        nyquist_lp_mm=nyq, na_object=na, diffraction_cutoff_lp_mm=cutoff, rayleigh_um=rayleigh, limit_lp_mm=lim,
        limited_by="sampling" if nyq < cutoff else "optics",
        field_mm=(width * obj_px_um / 1000.0, height * obj_px_um / 1000.0), dof_mm=dof, dof_diopters=dof_d,
        sr_ceiling_lp_mm=cutoff)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--focal-mm", type=float, required=True)
    ap.add_argument("--f-number", type=float, required=True)
    ap.add_argument("--pixel-um", type=float, required=True)
    ap.add_argument("--focus-diopters", type=float, required=True, help="closest focus (LENS_INFO_MINIMUM_FOCUS_DISTANCE)")
    ap.add_argument("--width", type=int, required=True)
    ap.add_argument("--height", type=int, required=True)
    a = ap.parse_args(argv)
    lim = limits(a.focal_mm, a.f_number, a.pixel_um, a.focus_diopters, a.width, a.height)
    print(json.dumps(asdict(lim), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
