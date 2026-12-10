"""Judges for G-LED-1..4 and G-LED-2b (docs/GATES.md) with the methods of docs/gates/CAPTURE.md.

    python -m holoscope.gates.led --dir DIR [--interleave RUN] [--flicker RUN_10MS --flicker-control RUN_300HZ]
        [--device device.json] [--out result.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from .. import flash
from ..capture import read_capture


def _capture(d: Path, run: str):
    rep = json.loads((d / f"report_{run}.json").read_text(encoding="utf-8"))
    return rep, read_capture(d / rep["files"]["capture"])


def g_led_1(cap, rep: dict, n_required: int = 200, need: float = 0.99) -> dict[str, Any]:
    a = flash.alternation(cap)
    a["pass"] = bool(a["frames"] >= n_required and a["agree_fraction"] >= need and rep.get("status") == "ok")
    a["required_fraction"] = need
    return a


def g_led_2(cap, limit: float = 0.02) -> dict[str, Any]:
    r = flash.ambient_residual(cap)
    r["limit"] = limit
    r["pass"] = bool("residual" in r and r["residual"] <= limit)
    return r


def g_led_2b(cap, limit: float = 0.02, n_required: int = 40) -> dict[str, Any]:
    """PASS, FAIL or UNMEASURED: unmeasured when the ambient to remove is not above the limit (the test could not
    fail) or when fewer than n_required null frames exist."""
    r = flash.ambient_removal_null(cap)
    r["limit"] = limit
    r["null_frames_required"] = n_required
    if "residual" not in r or r["null_frames"] < n_required:
        r["verdict"] = "UNMEASURED"
        r.setdefault("why", f"{r.get('null_frames', 0)} null frames, {n_required} required")
    elif r["ambient_rel_median"] <= limit:
        r["verdict"] = "UNMEASURED"
        r["why"] = (f"ambient to remove is {r['ambient_rel_median']:.4f} of the LED-only signal, not above the "
                    f"limit {limit}: even no subtraction would pass")
    else:
        r["verdict"] = "PASS" if r["residual"] <= limit else "FAIL"
    r["pass"] = r["verdict"] == "PASS"
    return r


def g_led_3(cap, control=None, limit: float = 0.01, n_required: int = 100) -> dict[str, Any]:
    m = flash.frame_means(cap)
    rms = float(m.std() / m.mean())
    res: dict[str, Any] = {"frames": len(m), "exposure_ms": cap.frames[0].header.exposure_ns * 1e-6,
                           "mean_rms_rel": rms, "limit": limit, "bands": flash.flicker_bands(cap)}
    if control is not None:
        mc = flash.frame_means(control)
        res["control"] = {"frames": len(mc), "exposure_ms": control.frames[0].header.exposure_ns * 1e-6,
                          "mean_rms_rel": float(mc.std() / mc.mean()), "bands": flash.flicker_bands(control)}
        b0 = res["bands"]["band_amplitude_rel_median"] or 0.0
        b1 = res["control"]["bands"]["band_amplitude_rel_median"] or 0.0
        # the control shows the test can see flicker: its frame-mean variation or its row bands clearly larger
        res["control_detects_flicker"] = bool(res["control"]["mean_rms_rel"] > 3 * rms or b1 > 3 * max(b0, 1e-6))
    res["pass"] = bool(len(m) >= n_required and rms <= limit and res.get("control_detects_flicker", False))
    if control is None:
        # no control run: the test was not exercised, not failed (as g_led_2b does for insufficient null frames)
        res["verdict"] = "UNMEASURED"
        res["why"] = "no flicker control supplied: the test cannot show it detects flicker"
    else:
        res["verdict"] = "PASS" if res["pass"] else "FAIL"
    return res


def g_led_4(device: dict, camera_id: str = "0") -> dict[str, Any]:
    cam = (device.get("cameras") or {}).get(camera_id, {})
    levels = cam.get("torch_strength_levels")
    if levels is None or levels <= 1:
        return {"applicable": False, "torch_strength_levels": levels,
                "why": "the camera offers no torch strength levels (FLASH_INFO_STRENGTH_MAXIMUM_LEVEL absent or 1)"}
    return {"applicable": True, "torch_strength_levels": levels, "pass": False, "why": "not evaluated"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", required=True, type=Path)
    ap.add_argument("--interleave")
    ap.add_argument("--flicker")
    ap.add_argument("--flicker-control")
    ap.add_argument("--device", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    res: dict[str, Any] = {}
    if a.interleave:
        rep, cap = _capture(a.dir, a.interleave)
        res["G-LED-1"] = g_led_1(cap, rep)
        res["G-LED-2"] = g_led_2(cap)
        res["G-LED-2b"] = g_led_2b(cap)
    if a.flicker:
        _, cap = _capture(a.dir, a.flicker)
        ctl = _capture(a.dir, a.flicker_control)[1] if a.flicker_control else None
        res["G-LED-3"] = g_led_3(cap, ctl)
    if a.device:
        res["G-LED-4"] = g_led_4(json.loads(a.device.read_text(encoding="utf-8")))
    txt = json.dumps(res, indent=1, default=lambda o: o.tolist() if isinstance(o, np.ndarray) else float(o))
    if a.out:
        a.out.write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0 if all(v.get("pass", True) for v in res.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
