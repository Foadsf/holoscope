"""G-CAM-1/2 inputs from the torch-lit hold of 2026-12-05 (bench at 7.77 D, card about 129 mm from camera 0).

usage: gcam_bench.py RUN_DIR OUT_DIR    (RUN_DIR as pulled by the hold: report_*.json, DNGs and captures, not committed)

Writes wide.json and tele.json for ``python -m holoscope.gates.cam`` and edges.json with every edge measured, and
prints the geometry check, the ruler scale and the tele-to-wide scale match. Coordinates: "half" is the half-resolution
grey image of camera 0's RAW (2x2 quads, gates.shake.half_grey); "full" is the full-resolution RAW grid; tele is the
camera-2 frame (1440x1080).
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter, gaussian_filter1d

from holoscope import dng
from holoscope.calib import ruler_ticks
from holoscope.capture import read_capture
from holoscope.gates.cam import edge_measure
from holoscope.gates.sfr import esfr
from holoscope.gates.shake import half_grey, phase_shift

GRAVITY_MAX_DEG = 0.2  # geometry-change thresholds, fixed before the reference numbers were computed
SHIFT_MAX_PX = 2
NCC_MIN = 0.95

# blade ROIs on the half-resolution grey image, (y0, y1, x0, x1); the full-resolution ROI is twice each bound
BLADE = {"v": (830, 1010, 862, 925), "h": (760, 805, 975, 1130)}
# the printed dark square's right (v) and bottom (h) edges, seen by both cameras (supplementary, not the gate's edge)
SQUARE_WIDE = {"v": (200, 500, 1150, 1225), "h": (505, 565, 850, 1150)}
SQUARE_TELE = {"v": (90, 430, 860, 1020), "h": (410, 570, 540, 880)}
FLAT_FULL = (1400, 1480, 2600, 2800)  # plain card, for the CFA channel balance


def report(d: Path, run: str) -> dict:
    return json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))


def ncc(a: np.ndarray, b: np.ndarray) -> float:
    za, zb = (a - a.mean()) / a.std(), (b - b.mean()) / b.std()
    return float((za * zb).mean())


def geometry(d: Path) -> dict:
    cs, ce = (read_capture(d / report(d, r)["files"]["capture"]) for r in ("grav_start", "grav_end"))

    def g(c):
        a = np.array([e.v[:3] for e in c.sensors if e.type == 1]).mean(0)
        return a / np.linalg.norm(a)
    gs, ge = g(cs), g(ce)
    a = np.mean([f.image().astype(float) for f in cs.frames], 0)
    b = np.mean([f.image().astype(float) for f in ce.frames], 0)
    fr = report(d, "cwraw2")["raw"]["frames"]
    r0, r1 = (half_grey(dng.read(d / f["dng"])[1], f["black"]) for f in (fr[0], fr[-1]))
    t = [f.image().astype(float) for f in read_capture(d / report(d, "ctele2")["files"]["capture"]).frames]
    return {"gravity_change_deg": float(np.degrees(np.arccos(np.clip(gs @ ge, -1, 1)))),
            "tilt_deg": float(np.degrees(np.arccos(abs(gs[2])))),
            "ref_frame_mean": [float(a.mean()), float(b.mean())],
            "ref_ncc_lowpass": ncc(gaussian_filter(a, 3), gaussian_filter(b, 3)), "ref_shift": phase_shift(a, b),
            "wide_raw_first_last_ncc": ncc(r0, r1), "wide_raw_first_last_shift": phase_shift(r0, r1),
            "tele_first_last_shift": phase_shift(t[0], t[-1]),
            "thresholds": {"gravity_max_deg": GRAVITY_MAX_DEG, "shift_max_px": SHIFT_MAX_PX, "ncc_min": NCC_MIN}}


def wide_images(d: Path) -> tuple[np.ndarray, np.ndarray]:
    """Half-resolution grey and the full-resolution RAW with its four CFA phases balanced on the plain card."""
    frames = report(d, "cwraw2")["raw"]["frames"]
    full = half = None
    for f in frames:
        a = dng.read(d / f["dng"])[1].astype(np.float64)
        h, w = a.shape[0] & ~1, a.shape[1] & ~1
        a = a[:h, :w] - np.tile(np.asarray(f["black"], dtype=np.float64).reshape(2, 2), (h // 2, w // 2))
        full = a if full is None else full + a
        g = half_grey(dng.read(d / f["dng"])[1], f["black"])
        half = g if half is None else half + g
    full, half = full / len(frames), half / len(frames)
    y0, y1, x0, x1 = FLAT_FULL
    p = full[y0:y1, x0:x1]
    gain = np.array([[p[0::2, 0::2].mean(), p[0::2, 1::2].mean()], [p[1::2, 0::2].mean(), p[1::2, 1::2].mean()]])
    full = full / np.tile(gain / gain.mean(), (full.shape[0] // 2, full.shape[1] // 2))
    return half, full


def ruler_scale(half: np.ndarray) -> dict:
    """µm per full-resolution px from the card's millimetre scale (0.5 mm ticks) along the blade's columns."""
    xs = np.arange(820, 1440, 60)
    ys = [595 + int(np.argmin(half[595:660, x - 20:x + 20].mean(1))) for x in xs]
    a, b = np.polyfit(xs, ys, 1)  # the scale's baseline; ticks are sampled 4 px above it
    r = ruler_ticks(half, (840, a * 840 + b - 4), (1430, a * 1430 + b - 4), 1.0, 7.3, 0.5, "mm", min_depth=0.2)
    s = np.hypot(*(r.points - r.points[0]).T)
    c = np.polyfit(r.index, s, 3)
    out = {"ticks": int(len(r.index)), "cubic_rms_px": float((s - np.polyval(c, r.index)).std()), "at_x_half": {}}
    for xq in (892, 1050, 1205):
        k = r.index[np.argmin(abs(r.points[:, 0] - xq))]
        pitch = float(np.polyval(np.polyder(c), k))  # half px per 0.5 mm
        out["at_x_half"][str(xq)] = 500.0 / (2.0 * pitch)
    out["um_per_px"] = out["at_x_half"]["1050"]  # the blade's centre
    return out


def scale_match(half: np.ndarray, tele: np.ndarray) -> dict:
    """Camera-2 px per full-resolution wide px: the tele frame resized over the blurred wide half image."""
    wb = cv2.GaussianBlur(half.astype(np.float32), (0, 0), 12)
    tb = cv2.GaussianBlur(tele.astype(np.float32), (0, 0), 4)
    rows = []
    for sc in np.arange(0.55, 0.80, 0.01):
        t = cv2.resize(tb, None, fx=0.5 / sc, fy=0.5 / sc, interpolation=cv2.INTER_AREA)
        _, m, _, loc = cv2.minMaxLoc(cv2.matchTemplate(wb, t, cv2.TM_CCOEFF_NORMED))
        rows.append((float(sc), float(m), loc))
    k = int(np.argmax([r[1] for r in rows]))
    a, b, _ = np.polyfit([r[0] for r in rows[k - 1:k + 2]], [r[1] for r in rows[k - 1:k + 2]], 2)
    return {"scale": float(-b / (2 * a)), "best_step": rows[k][0], "ncc": rows[k][1], "offset_half": rows[k][2],
            "curve": [[round(r[0], 2), round(r[1], 4)] for r in rows]}


def tele_edge(tele: np.ndarray, roi, orientation: str) -> dict:
    """e-SFR of a tele edge. The frame is noisy (10-frame mean about 16 DN, noise 1.4 DN), so esfr's orientation test
    (mean |gradient| along each axis) can be decided by noise; a 1-D Gaussian (3 px) along the edge settles it
    without changing the profile across the edge."""
    img = gaussian_filter1d(tele, 3, axis=1 if orientation == "h" else 0)
    r = esfr(img, roi)
    got = "h" if r["transposed"] else "v"
    return {"orientation": got, "f10_cy_px": r["f10"], "mtf50_cy_px": r["mtf50"], "angle_deg": r["angle_deg"],
            "contrast": r["contrast"], "roi": list(roi), "along_edge_sigma_px": 3}


def main(run_dir: str, out_dir: str) -> int:
    d, o = Path(run_dir), Path(out_dir)
    o.mkdir(parents=True, exist_ok=True)
    geo = geometry(d)
    half, full = wide_images(d)
    tele = np.mean([f.image().astype(float) for f in read_capture(d / report(d, "ctele2")["files"]["capture"]).frames],
                   0)
    scale = ruler_scale(half)
    match = scale_match(half, tele)
    um_w = scale["um_per_px"]
    um_t = um_w / match["scale"]
    edges = {"wide_blade": {}, "wide_square": {}, "tele_blade": {}, "tele_square": {}}
    for k, (y0, y1, x0, x1) in BLADE.items():
        edges["wide_blade"][k] = {**edge_measure(full, (2 * y0, 2 * y1, 2 * x0, 2 * x1)), "roi_half": [y0, y1, x0, x1],
                                  "half_grid": edge_measure(half, (y0, y1, x0, x1))}
    for k, (y0, y1, x0, x1) in SQUARE_WIDE.items():
        edges["wide_square"][k] = {**edge_measure(full, (2 * y0, 2 * y1, 2 * x0, 2 * x1)), "roi_half": [y0, y1, x0, x1],
                                   "half_grid": edge_measure(half, (y0, y1, x0, x1))}
    # the blade in the tele frame, mapped through the scale match. Left edge: rows clear of the pin below (tele rows
    # from about 970), the step between 30-column bands 25-55 px either side of the mapped edge (outside the ~15 px
    # blur). Top edge: the card's printed line lies about 10 half px (13 tele px) above it, inside the tele blur, so
    # the two cannot be separated; the profile is recorded only.
    f, (ox, oy) = 0.5 / match["scale"], match["offset_half"]
    noise = float(tele[300:400, 700:800].std())
    ex = int(round(((BLADE["v"][2] + BLADE["v"][3]) / 2 - ox) / f))  # the edge sits at the wide ROI's centre
    rows = (int((BLADE["v"][0] - oy) / f), 960)
    left = tele[rows[0]:rows[1], ex - 55:ex - 25].mean()
    right = tele[rows[0]:rows[1], ex + 25:ex + 55].mean()
    n = (rows[1] - rows[0]) * 30
    edges["tele_blade"]["v"] = {"mapped_edge_x": ex, "rows": list(rows), "card_side_dn": float(left),
                                "blade_side_dn": float(right), "step_dn": float(right - left),
                                "step_sigma_dn": noise * float(np.sqrt(2.0 / n)), "pixel_noise_dn": noise,
                                "wide_contrast_dn": float(edges["wide_blade"]["v"]["contrast"])}
    ty = int(round(((BLADE["h"][0] + BLADE["h"][1]) / 2 - oy) / f))
    cols = (int((BLADE["h"][2] - ox) / f), int((BLADE["h"][3] - ox) / f))
    prof = tele[ty - 80:ty + 80, cols[0]:cols[1]].mean(1)
    edges["tele_blade"]["h"] = {"mapped_edge_y": ty, "cols": list(cols), "rows": [ty - 80, ty + 80],
                                "profile_every_10_rows_dn": [round(float(v), 2) for v in prof[::10]],
                                "separable": False,
                                "why": "the card's printed line lies about 13 tele px above the blade's top, inside "
                                       "the tele's ~15 px blur"}
    for k, roi in SQUARE_TELE.items():
        edges["tele_square"][k] = tele_edge(tele, roi, k)
    (o / "edges.json").write_text(json.dumps(edges, indent=1, default=float) + "\n", encoding="utf-8")

    wide = {"camera": "0", "um_per_px": um_w,
            "scale_source": "card millimetre scale (0.5 mm ticks), local pitch at the blade's centre column; "
                            f"{scale['at_x_half']['892']:.1f}-{scale['at_x_half']['1205']:.1f} um/px across the blade",
            "edges": [{"orientation": k, "f10_cy_px": v["f10_cy_px"], "mtf50_cy_px": v["mtf50_cy_px"]}
                      for k, v in edges["wide_blade"].items()],
            "grid": "full-resolution RAW, CFA phases balanced on the plain card"}
    tele_j = {"camera": "2", "um_per_px": um_t,
              "scale_source": f"wide um/px divided by the tele-to-wide scale {match['scale']:.3f} (template match)",
              "edges": [], "focus_sweep": None, "in_focus_range": None,
              "why": {"edges": "no blade edge in the tele frame: under the torch the blade is about 4 % darker than "
                               "the card from the tele's viewpoint (77 % in the wide), a 0.7 DN step against 1.4 DN "
                               "pixel noise on which e-SFR finds no edge (edges.json tele_blade.v); its top lies "
                               "within the blur of the card's printed line (tele_blade.h)",
                      "focus_sweep": "not swept at this bench; on 2026-12-04 the bridge ignored AF, 10 D and 0 D",
                      "in_focus_range": "not established; the frame is defocused (square-edge f10 about 0.02 cy/px, "
                                        "a Gaussian blur of about 15 px) at the focus the HAL applied"}}
    (o / "wide.json").write_text(json.dumps(wide, indent=1) + "\n", encoding="utf-8")
    (o / "tele.json").write_text(json.dumps(tele_j, indent=1) + "\n", encoding="utf-8")
    sup = {}
    for k in ("v", "h"):
        rw = edges["wide_square"][k]["f10_cy_px"] / (um_w / 1000)
        rt = edges["tele_square"][k]["f10_cy_px"] / (um_t / 1000)
        sup[k] = {"R_wide_lp_mm": rw, "R_tele_lp_mm": rt, "ratio": rt / rw}
    summary = {"geometry": geo, "ruler": scale, "scale_match": {k: v for k, v in match.items() if k != "curve"},
               "scale_match_curve": match["curve"], "um_per_px": {"wide": um_w, "tele": um_t},
               "square_supplementary": sup}
    (o / "analysis.json").write_text(json.dumps(summary, indent=1, default=float) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "scale_match_curve"}, indent=1, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
