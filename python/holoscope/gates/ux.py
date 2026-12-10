"""G-UX judge: reads ``uiautomator dump`` hierarchies and screenshots of the app and decides the UX gates
(docs/gates/UX.md) that the phone measures: G-UX-1, -2, -3 (on-screen contrast), -4 (geometry), -6 and -7.

    python -m holoscope.gates.ux RUN_DIR [--out result.json]

RUN_DIR holds ``<state>_<orientation>.xml`` and ``<state>_<orientation>.png`` per audited state (orientation is
``portrait`` or ``landscape``) and ``meta.json`` with ``{"density": <dpi>}``. G-UX-5 (live rate) is judged by
``holoscope.gates.live``; G-UX-8 (haptics) and the size half of G-UX-3 by the app's unit tests and a dumpsys log.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..calib import PRIOR_RATIO

PKG = "io.github.foadsf.holoscope"
MODES = ("Live", "Photo", "Stack", "Super-res", "Stitch", "Measure", "Surface")
MIN_TARGET_DP = 48.0
MIN_CONTRAST = 4.5
SHUTTER_MIN_DP = 64.0
SHUTTER_DESC = "Shutter"
SHEET_HANDLE_DESC = "Camera settings"
GEOMETRY_STATES = ("live", "sheet", "mode-measure")
_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


@dataclass
class Node:
    cls: str
    text: str
    desc: str
    rid: str
    bounds: tuple[int, int, int, int]
    interactive: bool
    selected: bool
    enabled: bool

    @property
    def w(self) -> int:
        return self.bounds[2] - self.bounds[0]

    @property
    def h(self) -> int:
        return self.bounds[3] - self.bounds[1]

    def label(self) -> str:
        return self.desc or self.text or self.rid or self.cls


def parse_dump(text: str) -> tuple[list[Node], tuple[int, int, int, int]]:
    """Nodes of the app package and the bounds of the hierarchy's root node (the window, i.e. the screen)."""
    root = ET.fromstring(text)
    nodes: list[Node] = []
    # the screen is the hierarchy root's own node (a top-level window of the app package), not the first node
    # with parseable bounds anywhere in the dump (a status-bar or popup window can precede it)
    screen: tuple[int, int, int, int] | None = None
    for el in root:
        if el.tag != "node":
            continue
        m = _BOUNDS.fullmatch(el.get("bounds", ""))
        if m and el.get("package") == PKG:
            screen = tuple(int(v) for v in m.groups())
            break
    if screen is None:
        for el in root:
            if el.tag != "node":
                continue
            m = _BOUNDS.fullmatch(el.get("bounds", ""))
            if m:
                screen = tuple(int(v) for v in m.groups())
                break
    for el in root.iter("node"):
        m = _BOUNDS.fullmatch(el.get("bounds", ""))
        if not m:
            continue
        b = tuple(int(v) for v in m.groups())
        if el.get("package") != PKG:
            continue
        a = el.get
        cls = a("class", "")
        inter = any(a(k) == "true" for k in ("clickable", "long-clickable", "checkable", "scrollable")) \
            or cls == "android.widget.SeekBar"
        nodes.append(Node(cls, a("text", ""), a("content-desc", ""), a("resource-id", ""), b, inter,  # type: ignore[arg-type]
                          a("selected") == "true", a("enabled") != "false"))
    return nodes, screen or (0, 0, 0, 0)


def _paeth(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    p = a + b - c
    pa, pb, pc = np.abs(p - a), np.abs(p - b), np.abs(p - c)
    return np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c))


def read_screencap(path: str | Path) -> np.ndarray:
    """RGB uint8 array of an 8-bit RGB or RGBA, non-interlaced PNG (what ``screencap -p`` writes). Uses OpenCV when
    installed (fast); the pure-numpy decoder below is the fallback."""
    try:
        import cv2  # optional: allowed in tools, not required by the package
        im = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if im is not None:
            return im[:, :, ::-1].copy()
    except ImportError:
        pass
    return decode_png(Path(path).read_bytes())


def decode_png(b: bytes) -> np.ndarray:
    """Pure-numpy PNG decode (8-bit RGB/RGBA, non-interlaced) to RGB uint8."""
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    o, idat = 8, bytearray()
    w = h = ch = 0
    while o < len(b):
        (n,) = struct.unpack_from(">I", b, o)
        typ, data = b[o + 4:o + 8], b[o + 8:o + 8 + n]
        if typ == b"IHDR":
            w, h, depth, ctype, _c, _f, interlace = struct.unpack(">IIBBBBB", data)
            if depth != 8 or interlace or ctype not in (2, 6):
                raise ValueError("unsupported PNG flavour")
            ch = 3 if ctype == 2 else 4
        elif typ == b"IDAT":
            idat += data
        elif typ == b"IEND":
            break
        o += 12 + n
    raw = np.frombuffer(zlib.decompress(bytes(idat)), np.uint8).reshape(h, 1 + w * ch)
    out = np.zeros((h, w * ch), np.int32)
    prev = np.zeros(w * ch, np.int32)
    for y in range(h):
        f, line = raw[y, 0], raw[y, 1:].astype(np.int32)
        if f == 0:
            cur = line
        elif f == 2:
            cur = (line + prev) & 255
        elif f == 1:
            cur = (np.cumsum(line.reshape(w, ch), axis=0) & 255).reshape(-1)
        elif f in (3, 4):
            # Left-dependent filters: run per pixel column group (vectorised over channels only).
            cur = np.zeros_like(line)
            for x in range(0, w * ch, ch):
                left = cur[x - ch:x] if x else np.zeros(ch, np.int32)
                up = prev[x:x + ch]
                if f == 3:
                    pred = (left + up) // 2
                else:
                    ul = prev[x - ch:x] if x else np.zeros(ch, np.int32)
                    pred = _paeth(left, up, ul)
                cur[x:x + ch] = (line[x:x + ch] + pred) & 255
        else:
            raise ValueError(f"bad filter {f}")
        out[y] = cur
        prev = cur
    return out.reshape(h, w, ch)[:, :, :3].astype(np.uint8)


def rel_luminance(rgb: np.ndarray) -> np.ndarray:
    """WCAG 2.x relative luminance of sRGB values in 0..255."""
    c = rgb.astype(np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return lin @ np.array([0.2126, 0.7152, 0.0722])


def contrast(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def node_contrast(img: np.ndarray, n: Node) -> float:
    x0, y0, x1, y1 = n.bounds
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.shape[1], x1), min(img.shape[0], y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return float("nan")
    lum = rel_luminance(img[y0:y1, x0:x1].reshape(-1, 3))
    return contrast(float(np.percentile(lum, 95)), float(np.percentile(lum, 5)))


def _inside(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def judge_state(nodes: list[Node], screen: tuple[int, int, int, int], density: float,
                img: np.ndarray | None) -> dict[str, Any]:
    dp = 160.0 / density
    # disabled nodes are not targets: they cannot be tapped, so they are neither small nor unlabelled targets
    inter = [n for n in nodes if n.interactive and n.enabled]
    small = [{"node": n.label(), "w_dp": round(n.w * dp, 1), "h_dp": round(n.h * dp, 1)} for n in inter
             if n.w * dp < MIN_TARGET_DP or n.h * dp < MIN_TARGET_DP]
    unlabeled = [n.cls + " " + str(n.bounds) for n in inter if not (n.desc.strip() or n.text.strip())]
    offscreen = [n.label() for n in inter if not _inside(n.bounds, screen)]
    overlaps = []
    for i, a in enumerate(inter):
        for b in inter[i + 1:]:
            if _overlap(a.bounds, b.bounds) and not (_inside(a.bounds, b.bounds) or _inside(b.bounds, a.bounds)):
                overlaps.append([a.label(), b.label()])
    low = []
    if img is not None:
        for n in nodes:
            if n.text.strip():
                c = node_contrast(img, n)
                if not c >= MIN_CONTRAST:
                    low.append({"node": n.label(), "contrast": None if c != c else round(c, 2)})
    return {"interactive": len(inter), "small_targets": small, "unlabeled": unlabeled, "offscreen": offscreen,
            "overlaps": overlaps, "low_contrast": low, "contrast_measured": img is not None,
            "descs": sorted({n.desc for n in inter if n.desc})}


def mode_tabs(nodes: list[Node], screen: tuple[int, int, int, int]) -> dict[str, Any]:
    out = {}
    for m in MODES:
        hit = [n for n in nodes if n.interactive and n.desc.startswith(m) and "mode" in n.desc.lower()
               and _inside(n.bounds, screen)]
        out[m] = hit[0].bounds if hit else None
    return out


def shutter_reach(nodes: list[Node], screen: tuple[int, int, int, int], density: float,
                  portrait: bool) -> dict[str, Any]:
    dp = 160.0 / density
    sw, sh = screen[2] - screen[0], screen[3] - screen[1]
    s = [n for n in nodes if n.interactive and n.desc.startswith(SHUTTER_DESC)]
    if not s:
        return {"found": False, "pass": False}
    n = s[0]
    cx, cy = (n.bounds[0] + n.bounds[2]) / 2 - screen[0], (n.bounds[1] + n.bounds[3]) / 2 - screen[1]
    size_ok = min(n.w, n.h) * dp >= SHUTTER_MIN_DP
    if portrait:
        pos_ok = cy >= 0.75 * sh and 0.25 * sw <= cx <= 0.75 * sw
    else:
        # "Away from the mode strip": the shutter is nearer its screen edge than the strip is, so the strip lies
        # between the shutter and the screen centre.
        strip = [b for b in mode_tabs(nodes, screen).values() if b]
        strip_x = float(np.mean([(b[0] + b[2]) / 2 for b in strip])) - screen[0] if strip else sw / 2
        right = cx > sw / 2
        outer = cx >= 0.75 * sw if right else cx <= 0.25 * sw
        beyond_strip = cx > strip_x if right else cx < strip_x
        pos_ok = outer and beyond_strip and 0.25 * sh <= cy <= 0.75 * sh
    res = {"found": True, "size_dp": round(min(n.w, n.h) * dp, 1), "centre_frac": [round(cx / sw, 3),
           round(cy / sh, 3)], "size_ok": size_ok, "position_ok": bool(pos_ok)}
    if portrait:
        hd = [x for x in nodes if x.interactive and x.desc.startswith(SHEET_HANDLE_DESC)]
        res["sheet_handle_centre_frac_y"] = round(((hd[0].bounds[1] + hd[0].bounds[3]) / 2 - screen[1]) / sh, 3) \
            if hd else None
        res["sheet_handle_ok"] = bool(hd) and res["sheet_handle_centre_frac_y"] >= 0.60
    res["pass"] = size_ok and bool(pos_ok) and res.get("sheet_handle_ok", True)
    return res


def judge_dir(run: Path) -> dict[str, Any]:
    meta = json.loads((run / "meta.json").read_text())
    density = float(meta["density"])
    states: dict[str, dict[str, Any]] = {}
    parsed: dict[str, tuple[list[Node], tuple[int, int, int, int]]] = {}
    for xml in sorted(run.glob("*_*.xml")):
        key = xml.stem
        nodes, screen = parse_dump(xml.read_text(encoding="utf-8"))
        png = xml.with_suffix(".png")
        img = read_screencap(png) if png.exists() else None
        parsed[key] = (nodes, screen)
        states[key] = judge_state(nodes, screen, density, img)
    orients = sorted({k.rsplit("_", 1)[1] for k in states})
    g1 = all(not s["small_targets"] for s in states.values())
    g7 = all(not s["unlabeled"] for s in states.values())
    g3 = all(not s["low_contrast"] and s["contrast_measured"] for s in states.values())
    # G-UX-2: tab on screen in the live state, and selected in that mode's own state.
    g2 = {}
    for o in orients:
        if f"live_{o}" not in parsed:
            continue
        tabs = mode_tabs(*parsed[f"live_{o}"])
        for m in MODES:
            key = f"mode-{m.lower()}_{o}"
            sel = None
            if key in parsed:
                sel = any(n.selected and n.desc.startswith(m) and "mode" in n.desc.lower() for n in parsed[key][0])
            g2[f"{m}_{o}"] = {"tab_bounds": tabs[m], "selected_after_tap": sel,
                              "pass": tabs[m] is not None and sel is True}
    g2_pass = bool(g2) and all(v["pass"] for v in g2.values())
    geo = {}
    for o in orients:
        for s in GEOMETRY_STATES:
            k = f"{s}_{o}"
            if k in states:
                st = states[k]
                geo[k] = not st["small_targets"] and not st["offscreen"] and not st["overlaps"]
    same = None
    if "live_portrait" in states and "live_landscape" in states:
        same = states["live_portrait"]["descs"] == states["live_landscape"]["descs"]
    want_geo = {f"{s}_{o}" for s in GEOMETRY_STATES for o in ("portrait", "landscape")}
    g4 = want_geo <= set(geo) and all(geo.values()) and same is True and g1 and g2_pass
    g6 = {o: shutter_reach(*parsed[f"live_{o}"], density, o == "portrait") for o in orients if f"live_{o}" in parsed}
    verdict = {
        "G-UX-1": "PASS" if g1 else "FAIL",
        "G-UX-2": "PASS" if g2_pass else "FAIL",
        "G-UX-3-contrast-on-screen": "PASS" if g3 else "FAIL",
        "G-UX-4-geometry": "PASS" if g4 else "FAIL",
        "G-UX-6": "PASS" if g6 and all(v["pass"] for v in g6.values()) else "FAIL",
        "G-UX-7": "PASS" if g7 else "FAIL",
    }
    return {"schema": "holoscope.gate/1", "gate": "G-UX", "density": density, "verdicts": verdict,
            "modes": g2, "geometry": geo, "same_controls_both_orientations": same, "thumb_reach": g6,
            "states": states}


# ---------------------------------------------------------------------------------------------------------- G-UX-9

ORIENT_ROTATIONS = (0, 90, 180, 270)
GESTURE_DESC = "Drag up or down to focus"
NCC_MIN, FOV_TOL = 0.90, 0.03
_SCALE_LOG = re.compile(r"scale_bar um=([\d.]+) px=([\d.]+) image_long_px=([\d.]+)")
_UMPX = re.compile(r"([\d.]+) µm/px")
_ORIENT_LOG = re.compile(r"orient g=(-?[\d.]+),(-?[\d.]+),(-?[\d.]+)")


def dump_rotation(text: str) -> int | None:
    m = re.search(r'<hierarchy[^>]*rotation="(\d)"', text)
    return int(m.group(1)) * 90 if m else None


def preview_crop(img: np.ndarray, nodes: list[Node], aspect: float = 4 / 3, frac: float = 0.6) -> np.ndarray | None:
    """Central `frac` of the displayed preview: the image fitted (letterboxed) in the gesture layer's bounds."""
    area = [n for n in nodes if n.desc.startswith(GESTURE_DESC)]
    if not area:
        return None
    x0, y0, x1, y1 = area[0].bounds
    w, h = x1 - x0, y1 - y0
    iw, ih = (w, w / aspect) if w >= h else (h / aspect, h)
    s = min(w / iw, h / ih)
    iw, ih = iw * s, ih * s
    cx, cy = x0 + w / 2, y0 + h / 2
    return img[int(cy - ih * frac / 2):int(cy + ih * frac / 2), int(cx - iw * frac / 2):int(cx + iw * frac / 2)]


def to_phone(img: np.ndarray, display_rot: int) -> np.ndarray:
    """A screenshot (display coordinates) turned clockwise by the display rotation, i.e. into phone coordinates."""
    return np.rot90(img, k=-(display_rot // 90) % 4)


def ncc(a: np.ndarray, b: np.ndarray) -> float:
    """Normalised cross-correlation of two crops, compared as 96 x 72 (or 72 x 96) grey images."""
    def prep(x: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
        g = x.astype(np.float64) @ np.array([0.299, 0.587, 0.114]) if x.ndim == 3 else x.astype(np.float64)
        # block-average resize without OpenCV
        ys = np.linspace(0, g.shape[0], shape[0] + 1).astype(int)
        xs = np.linspace(0, g.shape[1], shape[1] + 1).astype(int)
        out = np.array([[g[ys[i]:max(ys[i + 1], ys[i] + 1), xs[j]:max(xs[j + 1], xs[j] + 1)].mean() for j in range(shape[1])]
                        for i in range(shape[0])])
        return out - out.mean()
    if (a.shape[0] >= a.shape[1]) != (b.shape[0] >= b.shape[1]):
        return float("nan")
    shape = (96, 72) if a.shape[0] >= a.shape[1] else (72, 96)
    pa, pb = prep(a, shape), prep(b, shape)
    den = float(np.sqrt((pa * pa).sum() * (pb * pb).sum()))
    return float((pa * pb).sum() / den) if den > 0 else float("nan")


def judge_orientation(run: Path) -> dict[str, Any]:
    """G-UX-9 from rot-<deg>.xml/.png (forced rotations), phys-lockon / phys-lockoff (real gravity) and orient.json."""
    meta = json.loads((run / "meta.json").read_text())
    orient = json.loads((run / "orient.json").read_text())
    density = float(meta["density"])
    states: dict[str, dict[str, Any]] = {}
    crops: dict[int, np.ndarray] = {}
    for key in [f"rot-{r}" for r in ORIENT_ROTATIONS] + ["phys-lockon", "phys-lockoff"]:
        xml = run / f"{key}.xml"
        if not xml.exists():
            states[key] = {"missing": True, "pass": False}
            continue
        text = xml.read_text(encoding="utf-8")
        nodes, screen = parse_dump(text)
        png = xml.with_suffix(".png")
        img = read_screencap(png) if png.exists() else None
        st = judge_state(nodes, screen, density, img)
        rot = dump_rotation(text)
        tabs = mode_tabs(nodes, screen)
        sideways = [n.text for n in nodes if n.text.strip() and "\n" not in n.text and n.h > n.w]
        umpx = [float(m.group(1)) for n in nodes for m in [_UMPX.search(n.text)] if m]
        res: dict[str, Any] = {
            "window_rotation": rot, "small_targets": st["small_targets"], "unlabeled": st["unlabeled"],
            "offscreen": st["offscreen"], "overlaps": st["overlaps"], "modes_on_screen": sum(1 for b in tabs.values() if b),
            "sideways_text": sideways, "um_per_px_readout": umpx[0] if umpx else None,
        }
        ok = not (st["small_targets"] or st["unlabeled"] or st["offscreen"] or st["overlaps"] or sideways) \
            and res["modes_on_screen"] == len(MODES)
        res["pass_layout_no_rot"] = ok
        if key.startswith("rot-"):
            want = int(key[4:])
            res["rotation_ok"] = rot == want
            ok = ok and rot == want
            if img is not None and rot is not None:
                c = preview_crop(img, nodes)
                if c is not None:
                    crops[want] = to_phone(c, rot)
            line = orient.get("scale_bar", {}).get(key)
            m = _SCALE_LOG.search(line or "")
            res["scale_bar_log"] = line
            res["fov_um"] = float(m.group(1)) / float(m.group(2)) * float(m.group(3)) if m else None
        else:
            want = orient.get("sensor_rotation", {}).get(key)
            res["sensor_rotation"] = want
            res["rotation_ok"] = want is not None and rot == want
            ok = ok and res["rotation_ok"]
        res["pass_layout"] = ok
        states[key] = res
    # Preview upright (vs rotation 0) and field of view (vs rotation 0).
    ref = crops.get(0)
    fov0 = states.get("rot-0", {}).get("fov_um")
    um0 = states.get("rot-0", {}).get("um_per_px_readout")
    for r in ORIENT_ROTATIONS:
        st = states[f"rot-{r}"]
        if st.get("missing"):
            continue
        if ref is not None and r in crops:
            # Candidates: the crop at this rotation turned by each extra quarter turn; the expected one is k = 0.
            scores = {k * 90: ncc(np.rot90(crops[r], k=-k), ref) for k in range(4)}
            best = max(scores, key=lambda k: -1 if scores[k] != scores[k] else scores[k])
            st["ncc"] = scores[0]
            st["ncc_by_extra_turn"] = scores
            st["preview_ok"] = scores[0] >= NCC_MIN and best == 0
        else:
            st["preview_ok"] = False
        fov = st.get("fov_um")
        st["fov_ok"] = bool(fov and fov0 and abs(fov / fov0 - 1) <= FOV_TOL)
        um = st.get("um_per_px_readout")
        st["um_per_px_ok"] = bool(um and um0 and abs(um / um0 - 1) <= FOV_TOL)
        st["pass"] = st["pass_layout"] and st["preview_ok"] and st["fov_ok"] and st["um_per_px_ok"]
    for k in ("phys-lockon", "phys-lockoff"):
        if not states[k].get("missing"):
            states[k]["pass"] = states[k]["pass_layout"]
    # G-UX-10: the window rotation against gravity as the app logged it before each physical dump.
    persisted = re.search(r'name="device_rotation" value="(\d+)"', orient.get("persisted_before") or "")
    prev = int(persisted.group(1)) if persisted else 0
    g10 = {}
    for k in ("phys-lockon", "phys-lockoff"):
        st = states[k]
        m = _ORIENT_LOG.search((orient.get("orient_line") or {}).get(k) or "")
        if st.get("missing") or not m:
            g10[k] = {"pass": False, "why": "no dump or no gravity line"}
            continue
        gx, gy, gz = (float(v) for v in m.groups())
        n = math.sqrt(gx * gx + gy * gy + gz * gz)
        frac = math.hypot(gx, gy) / n if n > 0 else 0.0
        ang = (math.degrees(math.atan2(gx, gy)) + 360) % 360
        q = int(round(ang / 90.0)) % 4 * 90
        off = abs((ang - q + 540) % 360 - 180)
        if frac < 0.2:
            want: int | None = prev
        elif off <= 25:
            want = q
        else:
            want = None  # undecided band: fails
        ok = want is not None and st["window_rotation"] == want and st["pass_layout_no_rot"]
        g10[k] = {"gravity": [gx, gy, gz], "in_plane_fraction": frac, "angle_deg": ang, "expected_rotation": want,
                  "window_rotation": st["window_rotation"], "layout_ok": st["pass_layout_no_rot"], "pass": ok}
        prev = st["window_rotation"] if st["window_rotation"] is not None else prev
    a = all(states[k].get("pass") for k in ("phys-lockon", "phys-lockoff"))
    b = all(states[f"rot-{r}"].get("pass") for r in ORIENT_ROTATIONS)
    c = orient.get("new_activity_creates") == 0 and orient.get("new_camera_opens") == 0
    verdicts = {"G-UX-9-A": "PASS" if a else "FAIL", "G-UX-9-B": "PASS" if b else "FAIL",
                "G-UX-9-C": "PASS" if c else "FAIL",
                "G-UX-10-gravity": "PASS" if all(v["pass"] for v in g10.values()) else "FAIL"}
    return {"schema": "holoscope.gate/1", "gate": "G-UX-9/10", "verdicts": verdicts, "g10": g10, "states": states,
            "restart": {k: orient.get(k) for k in ("new_activity_creates", "new_camera_opens")},
            "settings_before": orient.get("settings_before"), "settings_after": orient.get("settings_after")}

# ---------------------------------------------------------------------------------------------------------- G-UX-11

PIN_DESC = "Screen orientation"


def _gravity_expect(line: str | None, prev: int) -> tuple[int | None, dict[str, Any]]:
    """G-UX-10's rule for one logged gravity reading: (expected window rotation or None if undecided, details)."""
    m = _ORIENT_LOG.search(line or "")
    if not m:
        return None, {"why": "no gravity line"}
    gx, gy, gz = (float(v) for v in m.groups())
    n = math.sqrt(gx * gx + gy * gy + gz * gz)
    frac = math.hypot(gx, gy) / n if n > 0 else 0.0
    ang = (math.degrees(math.atan2(gx, gy)) + 360) % 360
    q = int(round(ang / 90.0)) % 4 * 90
    off = abs((ang - q + 540) % 360 - 180)
    want = prev if frac < 0.2 else q if off <= 25 else None
    return want, {"gravity": [gx, gy, gz], "in_plane_fraction": frac, "angle_deg": ang}


def judge_g11(run: Path) -> dict[str, Any]:
    meta = json.loads((run / "meta.json").read_text())
    log = json.loads((run / "g11.json").read_text())
    density = float(meta["density"])
    expect: dict[str, int | None] = {f"pin{p}-{lk}": p for p in ORIENT_ROTATIONS for lk in ("lockon", "lockoff")}
    expect.update({"lock3": 270, "lock1": 90, "persist-pin90": 90})
    grav_prev = 0
    m = re.search(r"\b(?:gravity_)?rot=(\d+)", (log["states"].get("gravity-auto-lockoff") or {}).get("orient") or "")
    if m:
        grav_prev = int(m.group(1))
    want_g, gdetail = _gravity_expect((log["states"].get("gravity-auto-lockoff") or {}).get("orient"), grav_prev)
    expect["gravity-auto-lockoff"] = want_g
    res: dict[str, dict[str, Any]] = {}
    crops: dict[int, np.ndarray] = {}
    for key, want in expect.items():
        xml = run / f"{key}.xml"
        if not xml.exists():
            res[key] = {"missing": True, "pass": False}
            continue
        text = xml.read_text(encoding="utf-8")
        nodes, screen = parse_dump(text)
        png = xml.with_suffix(".png")
        img = read_screencap(png) if png.exists() else None
        st = judge_state(nodes, screen, density, img)
        rot = dump_rotation(text)
        sideways = [n.text for n in nodes if n.text.strip() and "\n" not in n.text and n.h > n.w]
        tabs = sum(1 for b in mode_tabs(nodes, screen).values() if b)
        pins = [n for n in nodes if n.interactive and n.desc.startswith(PIN_DESC)]
        badge = None
        if key.startswith("pin") or key.startswith("persist"):
            badge = bool(pins) and pins[0].selected and f"{want} degrees" in pins[0].desc
        umpx = [float(mm.group(1)) for n in nodes for mm in [_UMPX.search(n.text)] if mm]
        sb = _SCALE_LOG.search((log["states"].get(key) or {}).get("scale_bar") or "")
        r = {"expected_rotation": want, "window_rotation": rot, "rotation_ok": want is not None and rot == want,
             "small_targets": st["small_targets"], "unlabeled": st["unlabeled"], "offscreen": st["offscreen"],
             "overlaps": st["overlaps"], "low_contrast": st["low_contrast"], "sideways_text": sideways,
             "modes_on_screen": tabs, "badge_ok": badge,
             "um_per_px_readout": umpx[0] if umpx else None,
             "fov_um": float(sb.group(1)) / float(sb.group(2)) * float(sb.group(3)) if sb else None}
        r["layout_ok"] = not (st["small_targets"] or st["unlabeled"] or st["offscreen"] or st["overlaps"]
                              or sideways) and tabs == len(MODES)
        r["pass"] = r["rotation_ok"] and r["layout_ok"] and badge is not False
        if key.endswith("-lockon") and img is not None and rot is not None:
            c = preview_crop(img, nodes)
            if c is not None:
                crops[int(key[3:].split("-")[0])] = to_phone(c, rot)
        res[key] = r
    ref = crops.get(0)
    r0 = res.get("pin0-lockon", {})
    for p in ORIENT_ROTATIONS:
        r = res.get(f"pin{p}-lockon", {})
        if r.get("missing"):
            continue
        if ref is not None and p in crops:
            scores = {k * 90: ncc(np.rot90(crops[p], k=-k), ref) for k in range(4)}
            best = max(scores, key=lambda k: -1 if scores[k] != scores[k] else scores[k])
            r["ncc_by_extra_turn"] = scores
            r["preview_ok"] = scores[0] >= NCC_MIN and best == 0
        else:
            r["preview_ok"] = False
        f0, f = r0.get("fov_um"), r.get("fov_um")
        u0, u = r0.get("um_per_px_readout"), r.get("um_per_px_readout")
        r["fov_ok"] = bool(f and f0 and abs(f / f0 - 1) <= FOV_TOL)
        r["um_per_px_ok"] = bool(u and u0 and abs(u / u0 - 1) <= FOV_TOL)
        r["pass"] = r["pass"] and r["preview_ok"] and r["fov_ok"] and r["um_per_px_ok"]
    restart_ok = log.get("new_activity_creates") == 0 and log.get("new_camera_opens") == 0
    v = {
        "pin": all(res[k]["pass"] for k in res if k.startswith("pin")),
        "system_lock": all(res[k]["pass"] for k in ("lock3", "lock1")),
        "gravity": res["gravity-auto-lockoff"]["pass"],
        "persistence": res["persist-pin90"]["pass"],
        "no_restart": restart_ok,
    }
    verdicts = {f"G-UX-11-{k}": "PASS" if ok else "FAIL" for k, ok in v.items()}
    return {"schema": "holoscope.gate/1", "gate": "G-UX-11", "verdicts": verdicts, "gravity": gdetail,
            "states": res, "restart": {k: log.get(k) for k in ("new_activity_creates", "new_camera_opens",
                                                                 "opened_after_base", "creates_after_base",
                                                                 "first_open")},
            "settings_before": log.get("settings_before"), "settings_after": log.get("settings_after")}


WORLD_MAX_DEG = 5.0
WORLD_MIN_NCC = 0.70
WORLD_MIN_MARGIN = 0.2
WORLD_STATES = tuple(f"pin{p}-{lk}" for p in ORIENT_ROTATIONS for lk in ("lockon", "lockoff")) + ("lock3",)


def _square(x: np.ndarray) -> np.ndarray:
    s = min(x.shape[:2])
    y0, x0 = (x.shape[0] - s) // 2, (x.shape[1] - s) // 2
    return x[y0:y0 + s, x0:x0 + s]


def _cw(v: tuple[float, float], deg: int) -> tuple[float, float]:
    """A vector in image axes (x right, y down) after the image is turned clockwise by deg (a multiple of 90)."""
    x, y = v
    for _ in range((deg // 90) % 4):
        x, y = -y, x
    return x, y


def to_device(v_cam: list[float], phi: int) -> np.ndarray:
    """A camera-frame vector (x along photo pixels right, y down, z forward) in the device's natural frame (x right,
    y up, z out of the screen), when the photo appears on the glass turned clockwise by phi."""
    sx, sy = _cw((v_cam[0], v_cam[1]), phi)
    return np.array([sx, -sy, -v_cam[2]], dtype=np.float64)


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    c = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def register(glass: np.ndarray, photo_sq: np.ndarray) -> dict[str, Any]:
    """Turn phi (clockwise, degrees) that brings photo pixels onto the glass image: NCC per candidate."""
    scores = {phi: ncc(glass, np.rot90(photo_sq, k=-(phi // 90))) for phi in ORIENT_ROTATIONS}
    order = sorted(scores, key=lambda k: -scores[k] if scores[k] == scores[k] else 9)
    best, second = order[0], order[1]
    ok = scores[best] >= WORLD_MIN_NCC and scores[best] - scores[second] >= WORLD_MIN_MARGIN
    return {"phi": best, "ok": ok, "ncc": {str(k): v for k, v in scores.items()}}


def judge_world(run: Path, photo: Path, fit: Path, sensor_orientation: int = 90,
                extra_turn: int = 0) -> dict[str, Any]:
    """G-UX-11 world part: is the displayed preview a window onto the scene? For each state (screenshot + dump in
    `run`) the preview, in the device's natural frame, is registered to the gravity photo; the photo's image-fitted
    plane normal (`holoscope.calib --pose` output `fit`) is carried onto the glass by that turn and compared with the
    photo's gravity in device coordinates. `extra_turn` turns every screenshot further (the negative control)."""
    f = json.loads(fit.read_text())
    fi = f.get("fit", f)
    normal_cam = [float(v) for v in fi["image_down"]]
    g_dev = to_device([float(v) for v in fi["gravity_down"]], sensor_orientation)  # the documented transform
    ph = read_screencap(photo)
    h, w = ph.shape[:2]
    ph_sq = _square(ph[int(h * 0.2):int(h * 0.8), int(w * 0.2):int(w * 0.8)])
    log = json.loads((run / "g11.json").read_text()) if (run / "g11.json").exists() else {}
    states: dict[str, Any] = {}
    for key in WORLD_STATES:
        if not (run / f"{key}.png").exists():
            continue
        xml = (run / f"{key}.xml").read_text(encoding="utf-8")
        nodes, _ = parse_dump(xml)
        rot = dump_rotation(xml) or 0
        crop = preview_crop(read_screencap(run / f"{key}.png"), nodes)
        if crop is None:
            states[key] = {"pass": False, "error": "no preview area"}
            continue
        glass = _square(np.rot90(to_phone(crop, rot), k=-(extra_turn // 90)))
        reg = register(glass, ph_sq)
        ang = _angle(to_device(normal_cam, reg["phi"]), g_dev)
        live = None
        m = _ORIENT_LOG.search(((log.get("states") or {}).get(key) or {}).get("orient") or "")
        if m:
            live_down = -np.array([float(m.group(i)) for i in (1, 2, 3)])
            live = {"photo_vs_live_gravity_deg": _angle(g_dev, live_down),
                    "normal_vs_live_gravity_deg": _angle(to_device(normal_cam, reg["phi"]), live_down)}
        states[key] = {"window_rotation": rot, "registration": reg, "normal_vs_gravity_deg": ang, "live": live,
                       "pass": bool(reg["ok"] and ang <= WORLD_MAX_DEG)}
    ok = bool(states) and all(s["pass"] for s in states.values())
    return {"schema": "holoscope.gate/1", "gate": "G-UX-11-world", "extra_turn": extra_turn,
            "verdicts": {"G-UX-11-world": "PASS" if ok else "FAIL"},
            "photo_fit": {"normal_vs_gravity_deg": fi.get("normal_vs_gravity_deg"), "image_down": normal_cam,
                          "gravity_down": fi.get("gravity_down"), "gravity_device": g_dev.tolist()},
            "max_deg": WORLD_MAX_DEG, "min_ncc": WORLD_MIN_NCC, "min_margin": WORLD_MIN_MARGIN, "states": states}


P12_STATES = WORLD_STATES + ("auto-lock0", "gravity-auto-lockoff")
P12_PHOTO = "photo_ux12-photo"
VIEWER_GRID_MARGIN = 0.3
_TURN_LOG = re.compile(r"\bturn=(\d+)")


def fitted_image(nodes: list[Node], aspect: float = 4 / 3) -> tuple[float, float, float, float] | None:
    """(x0, y0, w, h) of the preview image fitted (letterboxed) in the gesture layer, as preview_crop places it."""
    area = [n for n in nodes if n.desc.startswith(GESTURE_DESC)]
    if not area:
        return None
    x0, y0, x1, y1 = area[0].bounds
    w, h = x1 - x0, y1 - y0
    iw, ih = (w, w / aspect) if w >= h else (h / aspect, h)
    s = min(w / iw, h / ih)
    iw, ih = iw * s, ih * s
    return x0 + (w - iw) / 2, y0 + (h - ih) / 2, iw, ih


def _centre_square(img: np.ndarray, cx: float, cy: float, side: float) -> np.ndarray:
    h = side / 2
    return img[max(int(cy - h), 0):int(cy + h), max(int(cx - h), 0):int(cx + h)]


# Name prefixes of the captures a gallery grid shows (GalleryActivity): every kind is a cell.
GRID_CAPTURES = ("photo_", "stitch_", "sr_")


def first_grid_cell(nodes: list[Node]) -> tuple[int, int, int, int] | None:
    """Bounds of a gallery grid's first (newest) cell. GridView leaves that cell out of the accessibility tree on the
    test phone, so it is placed from the other cells: the leftmost column's x and the top row's y."""
    cells = [n.bounds for n in nodes if n.desc.startswith(GRID_CAPTURES) and n.cls.endswith("ImageView")]
    if len(cells) < 2:
        return None
    w = max(b[2] - b[0] for b in cells)
    h = max(b[3] - b[1] for b in cells)
    x0 = min(b[0] for b in cells)
    y0 = min(b[1] for b in cells)
    if any(b[0] == x0 and b[1] == y0 for b in cells):
        return next(b for b in cells if b[0] == x0 and b[1] == y0)
    return x0, y0, x0 + w, y0 + h


def match4(crop: np.ndarray, ref: np.ndarray, extra_turn: int = 0, margin: float = WORLD_MIN_MARGIN) -> dict[str, Any]:
    """NCC of crop (turned clockwise by extra_turn, then by each quarter turn) against ref; the zero turn must win
    at >= WORLD_MIN_NCC with WORLD_MIN_MARGIN over the next."""
    c = _square(np.rot90(crop, k=-(extra_turn // 90) % 4))
    r = _square(ref)
    sc = {str(k * 90): ncc(np.rot90(c, k=-k), r) for k in range(4)}
    order = sorted(sc, key=lambda k: -sc[k] if sc[k] == sc[k] else 9)
    ok = order[0] == "0" and sc["0"] >= WORLD_MIN_NCC and sc["0"] - sc[order[1]] >= margin
    return {"ncc": sc, "best": order[0], "pass": bool(ok)}


def judge_p12(run: Path, extra_turn: int = 0, photo: Path | None = None, fit: Path | None = None) -> dict[str, Any]:
    """G-UX-12 from a p12 run (ux_audit.py --p12): layout, label turn, thumbnail in each state, then the gallery
    grid and the full-screen view; G-UX-11's world part when the gravity photo and its fit are given."""
    meta = json.loads((run / "meta.json").read_text())
    density = float(meta["density"])
    log = json.loads((run / "g11.json").read_text()) if (run / "g11.json").exists() else {}
    lstates = log.get("states") or {}
    res: dict[str, Any] = {}
    grav_prev = 0
    for key in P12_STATES:
        if not (run / f"{key}.png").exists():
            continue
        xml = (run / f"{key}.xml").read_text(encoding="utf-8")
        nodes, screen = parse_dump(xml)
        img = read_screencap(run / f"{key}.png")
        rot = dump_rotation(xml)
        sw, sh = screen[2] - screen[0], screen[3] - screen[1]
        sh_nodes = [n for n in nodes if n.interactive and n.desc.startswith(SHUTTER_DESC)]
        st = judge_state(nodes, screen, density, None)
        tabs = mode_tabs(nodes, screen)
        r: dict[str, Any] = {"window_rotation": rot, "small_targets": st["small_targets"],
                             "unlabeled": st["unlabeled"], "modes_on_screen": sum(1 for v in tabs.values() if v)}
        if sh_nodes:
            b = sh_nodes[0].bounds
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            r["shutter_centre_frac"] = [round((cx - screen[0]) / sw, 3), round((cy - screen[1]) / sh, 3)]
            r["layout_ok"] = bool(rot == 0 and cy >= screen[1] + 0.75 * sh
                                   and screen[0] + 0.25 * sw <= cx <= screen[0] + 0.75 * sw)
        else:
            r["layout_ok"] = False
        r["g_ux_1_2_7"] = not st["small_targets"] and not st["unlabeled"] and r["modes_on_screen"] == len(MODES)
        # turn
        orient = (lstates.get(key) or {}).get("orient") or ""
        m = _TURN_LOG.search(orient)
        logged = int(m.group(1)) if m else None
        pm = re.match(r"pin(\d+)-", key)
        if pm:
            expected: int | None = int(pm.group(1))
        else:
            expected, _ = _gravity_expect(orient, grav_prev)
            if expected is not None:
                grav_prev = expected
        um = [n for n in nodes if "µm/px" in n.text]
        if um:
            u = um[0]
            r["umpx_wh"] = [u.w, u.h]
            readout_ok = (u.h > u.w) if (expected or 0) % 180 else (u.w > u.h)
        else:
            readout_ok = False
        r.update({"turn_logged": logged, "turn_expected": expected, "readout_ok": bool(readout_ok)})
        r["turn_ok"] = bool(expected is not None and logged == expected and readout_ok)
        # thumbnail
        fi = fitted_image(nodes)
        gal = [n for n in nodes if n.interactive and n.desc.startswith("Gallery")]
        if fi and gal:
            g = gal[0].bounds
            thumb = _centre_square(img, (g[0] + g[2]) / 2, (g[1] + g[3]) / 2, 0.7 * min(g[2] - g[0], g[3] - g[1]))
            prev = _centre_square(img, fi[0] + fi[2] / 2, fi[1] + fi[3] / 2, 0.7 * fi[2])
            r["thumbnail"] = match4(thumb, prev, extra_turn)
        else:
            r["thumbnail"] = {"pass": False, "error": "no gallery button or preview"}
        res[key] = r
    out: dict[str, Any] = {"states": res}
    # gallery grid and full-screen view, against the preview just before the gallery opened
    ref = None
    if (run / "live-gallery.png").exists():
        lx = (run / "live-gallery.xml").read_text(encoding="utf-8")
        ln, _ = parse_dump(lx)
        ref = (read_screencap(run / "live-gallery.png"), fitted_image(ln))
    gal_res: dict[str, Any] = {"pass": False, "error": "not captured"}
    view_res: dict[str, Any] = {"pass": False, "error": "not captured"}
    if ref and ref[1] and (run / "gallery.png").exists():
        gx = (run / "gallery.xml").read_text(encoding="utf-8")
        gn, _ = parse_dump(gx)
        named = [n.bounds for n in gn if n.desc.startswith(P12_PHOTO)]
        cellb = named[0] if named else first_grid_cell(gn)  # the photo is the newest, so the first cell
        if cellb:
            b = cellb
            cw, ch = b[2] - b[0], b[3] - b[1]
            side = 0.8 * min(cw, ch)
            gimg = read_screencap(run / "gallery.png")
            crop = _centre_square(gimg, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, side)
            pimg, f = ref
            prev = _centre_square(pimg, f[0] + f[2] / 2, f[1] + f[3] / 2, side * f[2] / cw)
            gal_res = match4(crop, prev, extra_turn)
            gal_res["cell"] = list(b)
    if ref and ref[1] and (run / "gallery-viewer.png").exists():
        vimg = read_screencap(run / "gallery-viewer.png")
        vh, vw = vimg.shape[:2]
        crop = _centre_square(vimg, vw / 2, vh / 2, 0.5 * vw)
        pimg, f = ref
        prev = _centre_square(pimg, f[0] + f[2] / 2, f[1] + f[3] / 2, 0.5 * f[2])
        view_res = match4(crop, prev, extra_turn)
    # full-screen view against the grid's rendering of the same photo (same light): orientation only
    vg_res: dict[str, Any] = {"pass": False, "error": "not captured"}
    if (run / "gallery.png").exists() and (run / "gallery-viewer.png").exists():
        gn, _ = parse_dump((run / "gallery.xml").read_text(encoding="utf-8"))
        named = [n.bounds for n in gn if n.desc.startswith(P12_PHOTO)]
        b = named[0] if named else first_grid_cell(gn)
        if b:
            cw, ch = b[2] - b[0], b[3] - b[1]
            side = 0.8 * min(cw, ch)
            cell = _centre_square(read_screencap(run / "gallery.png"), (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, side)
            vimg = read_screencap(run / "gallery-viewer.png")
            vh, vw = vimg.shape[:2]
            view = _centre_square(vimg, vw / 2, vh / 2, side * vw / cw)
            vg_res = match4(view, cell, extra_turn, margin=VIEWER_GRID_MARGIN)
    out["gallery"], out["viewer"], out["viewer_vs_grid"] = gal_res, view_res, vg_res
    states = list(res.values())
    verdicts = {
        "G-UX-12-layout": "PASS" if states and all(s["layout_ok"] and s["g_ux_1_2_7"] for s in states) else "FAIL",
        "G-UX-12-turn": "PASS" if states and all(s["turn_ok"] for s in states) else "FAIL",
        "G-UX-12-thumbnail": "PASS" if states and all(s["thumbnail"]["pass"] for s in states) else "FAIL",
        "G-UX-12-gallery": "PASS" if gal_res["pass"] else "FAIL",
        "G-UX-12-viewer": "PASS" if view_res["pass"] else "FAIL",
        "G-UX-12-viewer-vs-grid": "PASS" if vg_res["pass"] else "FAIL",
    }
    if photo and fit:
        w = judge_world(run, photo, fit, extra_turn=extra_turn)
        out["world"] = w
        verdicts["G-UX-12-preview"] = w["verdicts"]["G-UX-11-world"]
    return {"schema": "holoscope.gate/1", "gate": "G-UX-12", "extra_turn": extra_turn, "verdicts": verdicts,
            "settings_before": log.get("settings_before"), "settings_after": log.get("settings_after"), **out}


def grid_lattice(text: str, tol: int = 2) -> dict[str, Any]:
    """G-UX-13 lattice: the photo nodes under the GridView, in tree order, fill the grid row-major from its top-left."""
    root = ET.fromstring(text)
    grid = next((el for el in root.iter("node") if el.get("class") == "android.widget.GridView"), None)
    if grid is None:
        return {"pass": False, "error": "no GridView node"}
    cells = []
    for el in grid.iter("node"):
        m = _BOUNDS.fullmatch(el.get("bounds", ""))
        if m and el.get("content-desc", "").endswith(".png"):
            cells.append((el.get("content-desc"), tuple(int(v) for v in m.groups())))
    if not cells:
        return {"pass": False, "error": "no photo nodes under the GridView"}
    lefts: list[int] = []
    for _, b in sorted(cells, key=lambda c: c[1][0]):
        if not lefts or b[0] - lefts[-1] > tol:
            lefts.append(b[0])
    tops: list[int] = []
    for _, b in sorted(cells, key=lambda c: c[1][1]):
        if not tops or b[1] - tops[-1] > tol:
            tops.append(b[1])
    c = len(lefts)

    def slot(b: tuple[int, ...]) -> int:
        col = min(range(c), key=lambda i: abs(b[0] - lefts[i]))
        row = min(range(len(tops)), key=lambda i: abs(b[1] - tops[i]))
        return row * c + col

    slots = [slot(b) for _, b in cells]
    first = cells[0][1]
    first_ok = abs(first[0] - lefts[0]) <= tol and abs(first[1] - tops[0]) <= tol
    ok = first_ok and slots == list(range(len(cells)))
    return {"pass": ok, "columns": c, "rows": len(tops), "cells": len(cells), "first": cells[0][0],
            "first_bounds": list(first), "first_at_top_left": first_ok, "slots": slots}


def judge_g13(run: Path) -> dict[str, Any]:
    """G-UX-13: every gallery cell is in the accessibility tree, and the first one opens its photo."""
    gx = run / "gallery.xml"
    if not gx.exists():
        return {"verdicts": {"G-UX-13": "FAIL"}, "error": "gallery.xml not captured"}
    text = gx.read_text(encoding="utf-8")
    lat = grid_lattice(text)
    nodes, _ = parse_dump(text)
    unlabelled = [list(n.bounds) for n in nodes if n.interactive and not (n.desc or n.text)]
    tap: dict[str, Any] = {"pass": False, "error": "gallery-viewer.xml not captured"}
    vx = run / "gallery-viewer.xml"
    if vx.exists() and lat.get("first"):
        vn, _ = parse_dump(vx.read_text(encoding="utf-8"))
        hit = [n.text for n in vn if n.text.startswith(lat["first"])]
        tap = {"pass": bool(hit), "viewer_text": hit[:1]}
    v = {
        "G-UX-13-lattice": "PASS" if lat["pass"] else "FAIL",
        "G-UX-13-tap": "PASS" if tap["pass"] else "FAIL",
        "G-UX-13-labels": "PASS" if not unlabelled else "FAIL",
    }
    return {"verdicts": v, "lattice": lat, "tap": tap, "unlabelled": unlabelled}
_LENGTH = re.compile(r"([0-9]+(?:\.[0-9]+)?) (µm|mm)")
_ZOOM = re.compile(r"Zoom, ([0-9]+(?:\.[0-9]+)?)×")


def readout_um(nodes: list[Node]) -> tuple[float | None, str | None]:
    """The Measure readout (content description "Length: …") as µm, or None with its text when it is no length."""
    hit = [n for n in nodes if n.desc.startswith("Length")]
    if not hit:
        return None, None
    m = _LENGTH.search(hit[0].text)
    if not m:
        return None, hit[0].text
    return float(m.group(1)) * (1000.0 if m.group(2) == "mm" else 1.0), hit[0].text


_ZOOM_VALUE = re.compile(r"([0-9]+(?:\.[0-9]+)?)×")


def sheet_zoom(nodes: list[Node]) -> float | None:
    """Zoom from the sheet: the slider's description where it carries the value (API < 30), else the value text
    shown in the Zoom slider's row (API ≥ 30 keeps it in the state description, which uiautomator does not dump)."""
    for n in nodes:
        m = _ZOOM.fullmatch(n.desc)
        if m:
            return float(m.group(1))
    bars = [n for n in nodes if n.cls == "android.widget.SeekBar" and n.desc.startswith("Zoom")]
    vals = [n for n in nodes if _ZOOM_VALUE.fullmatch(n.text.strip())]
    if not bars or not vals:
        return None
    by = (bars[0].bounds[1] + bars[0].bounds[3]) / 2
    best = min(vals, key=lambda n: abs((n.bounds[1] + n.bounds[3]) / 2 - by))
    return float(_ZOOM_VALUE.fullmatch(best.text.strip()).group(1))  # type: ignore[union-attr]


def judge_g14(run: Path, tol: float = 0.10, min_zoom_ratio: float = 1.5) -> dict[str, Any]:
    """G-UX-14: the Measure readout shows the engine's length untouched, and follows a zoom change."""
    def load(key: str) -> list[Node] | None:
        p = run / f"{key}.xml"
        t = p.read_text(encoding="utf-8") if p.exists() else ""
        return parse_dump(t)[0] if t.startswith("<?xml") else None  # a failed dump is not captured

    m = load("measure")
    if m is None:
        untouched: dict[str, Any] = {"pass": False, "error": "measure.xml not captured"}
    else:
        um, text = readout_um(m)
        unknown = any("Scale unknown" in n.text for n in m)
        untouched = {"pass": (um is None) if unknown else (um is not None), "readout": text, "length_um": um,
                     "scale_unknown": unknown}
    s1, s2, d1, d2 = (load(k) for k in ("sheet-z1", "sheet-z2", "zoom1", "zoom2"))
    z1 = sheet_zoom(s1) if s1 else None
    z2 = sheet_zoom(s2) if s2 else None
    l1, t1 = readout_um(d1) if d1 else (None, None)
    l2, t2 = readout_um(d2) if d2 else (None, None)
    zoom: dict[str, Any] = {"z1": z1, "z2": z2, "L1_um": l1, "L2_um": l2, "readout1": t1, "readout2": t2}
    if z1 is None or z2 is None:
        zoom.update(status="not measured", error="zoom not read from the sheet")
    elif z2 / z1 < min_zoom_ratio:
        zoom.update(status="not measured", zoom_ratio=round(z2 / z1, 3))
    elif l1 is None or l2 is None:
        zoom.update(status="FAIL", error="no length in a zoom dump")
    else:
        q = (l1 / l2) / (z2 / z1)
        zoom.update(status="PASS" if abs(q - 1) <= tol else "FAIL", zoom_ratio=round(z2 / z1, 3),
                    length_ratio=round(l1 / l2, 3), q=round(q, 3))
    v = {"G-UX-14-untouched": "PASS" if untouched["pass"] else "FAIL",
         "G-UX-14-zoom": zoom["status"] if zoom["status"] != "not measured" else "NOT MEASURED"}
    return {"verdicts": v, "untouched": untouched, "zoom": zoom}


G15_PINS = (0, 90, 180, 270)
G15_MIN_NCC, G15_MARGIN = 0.70, 0.2
_SCALE_G15_LOG = re.compile(r"scale_bar .*view=(\d+)x(\d+) turn=(\d+) view_at=(-?\d+),(-?\d+) "
                        r"pill=(-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+)")
_LEVEL_LOG = re.compile(r"level turn=(\d+) text=(\S+) text_rect=(-?\d+),(-?\d+),(-?\d+),(-?\d+) "
                        r"view=(-?\d+),(-?\d+),(-?\d+),(-?\d+)")


def _grey_resize(x: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    g = x.astype(np.float64) @ np.array([0.299, 0.587, 0.114]) if x.ndim == 3 else x.astype(np.float64)
    ys = np.linspace(0, g.shape[0], shape[0] + 1).astype(int)
    xs = np.linspace(0, g.shape[1], shape[1] + 1).astype(int)
    out = np.array([[g[ys[i]:max(ys[i + 1], ys[i] + 1), xs[j]:max(xs[j + 1], xs[j] + 1)].mean()
                     for j in range(shape[1])] for i in range(shape[0])])
    return out - out.mean()


def upright4(crop: np.ndarray, ref: np.ndarray, turn: int) -> dict[str, Any]:
    """G-UX-15 "upright": the crop turned back by the screen turn, then by each further quarter turn and resized to
    the reference's shape, must correlate best at zero, at NCC >= G15_MIN_NCC and G15_MARGIN over each other turn."""
    if 0 in crop.shape[:2] or 0 in ref.shape[:2]:  # the element's box lies off the screenshot: nothing to compare
        why = "empty crop" if 0 in crop.shape[:2] else "empty reference"
        return {"ncc": {}, "best": None, "pass": False, "error": why}
    back = np.rot90(crop, k=(turn // 90) % 4)  # content turned clockwise by `turn` on screen, turned back
    h = 48
    shape = (h, max(8, round(h * ref.shape[1] / ref.shape[0])))
    r = _grey_resize(ref, shape)
    sc = {}
    for q in range(4):
        c = _grey_resize(np.rot90(back, k=-q), shape)
        d = float(np.sqrt((c * c).sum() * (r * r).sum()))
        sc[str(q * 90)] = float((c * r).sum() / d) if d > 0 else float("nan")
    order = sorted(sc, key=lambda k: -sc[k] if sc[k] == sc[k] else 9)
    ok = order[0] == "0" and sc["0"] >= G15_MIN_NCC and sc["0"] - sc[order[1]] >= G15_MARGIN
    return {"ncc": {k: round(v, 3) for k, v in sc.items()}, "best": order[0], "pass": bool(ok)}


def to_viewer(turn: int, rect: tuple[float, float, float, float], x: float, y: float) -> tuple[float, float, float, float]:
    """Screen point -> (vx, vy) in the viewer's frame of rect, and the viewer's (vw, vh). Inverse of
    MicroscopeScreen.viewerPoint."""
    l, t, r, b = rect
    k = (turn // 90) % 4
    w, h = r - l, b - t
    vx, vy = [(x - l, y - t), (y - t, r - x), (r - x, b - y), (b - y, x - l)][k]
    vw, vh = (w, h) if k % 2 == 0 else (h, w)
    return vx, vy, vw, vh


def _crop(img: np.ndarray, r: tuple[float, ...]) -> np.ndarray:
    x0, y0, x1, y1 = (int(round(v)) for v in r)
    return img[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]


def _last(pattern: re.Pattern[str], text: str, turn: int) -> re.Match[str] | None:
    hit = None
    for m in pattern.finditer(text):
        if int(m.group(3) if pattern is _SCALE_G15_LOG else m.group(1)) == turn:
            hit = m
    return hit


def _overlap4(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _level_at_shot(logt: str, key: str, turn: int) -> tuple[re.Match[str] | None, str]:
    """The level line for what the screenshot `key` shows: the last one at this turn before the capture's begin
    marker. A level line between the begin and end markers means the text changed during the shot ("changed").
    Without markers (runs before they existed) it falls back to the last line at this turn ("last line")."""
    b = logt.rfind(f"capture begin {key}\n")
    if b < 0:
        b = logt.rfind(f"capture begin {key}")
    if b < 0:
        return _last(_LEVEL_LOG, logt, turn), "last line"
    e = logt.find(f"capture end {key}", b)
    during = logt[b:e if e >= 0 else len(logt)]
    if _last(_LEVEL_LOG, during, turn) is not None:
        return None, "changed"
    return _last(_LEVEL_LOG, logt[:b], turn), "at the shot"


def judge_g15(run: Path, extra_turn: int = 0) -> dict[str, Any]:
    """G-UX-15: sheet, scale bar and level at pins 0/90/180/270. extra_turn judges every state as if turned further
    (the negative control)."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))
    states: dict[str, Any] = {}
    refs: dict[str, np.ndarray] = {}
    texts0: dict[str, str] = {}
    for pin in G15_PINS:
        turn = (pin + extra_turn) % 360
        st: dict[str, Any] = {}
        live, log = run / f"live-pin{pin}.xml", run / f"log-pin{pin}.txt"
        img = read_screencap(run / f"live-pin{pin}.png") if (run / f"live-pin{pin}.png").exists() else None
        logt = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        nodes = parse_dump(live.read_text(encoding="utf-8"))[0] if live.exists() else []
        # ---- scale bar
        m = _last(_SCALE_G15_LOG, logt, pin)
        if m is None:
            st["scale_bar"] = {"status": "not measured", "error": "no scale_bar line at this turn"}
        else:
            vw_, vh_, _, ax, ay = (int(m.group(i)) for i in range(1, 6))
            area = (ax, ay, ax + vw_, ay + vh_)
            pill = tuple(float(m.group(i)) for i in range(6, 10))
            cx, cy = (pill[0] + pill[2]) / 2, (pill[1] + pill[3]) / 2
            vx, vy, vw, vh = to_viewer(turn, area, cx, cy)
            inside = pill[0] >= area[0] - 2 and pill[1] >= area[1] - 2 and pill[2] <= area[2] + 2 and pill[3] <= area[3] + 2
            long_h = (pill[2] - pill[0]) > (pill[3] - pill[1])
            along = long_h == (turn % 180 == 0)
            quarter = vx < vw / 2 and vy > vh / 2
            res: dict[str, Any] = {"pill": pill, "area": area, "inside": inside, "viewer_xy": [round(vx), round(vy)],
                                   "bottom_left_quarter": quarter, "long_side_along_viewer_horizontal": along}
            up = None
            if img is not None:
                crop = _crop(img, pill)
                if pin == 0:
                    refs["pill"] = crop  # pin 0 is upright by definition; the control shifts only the judged turn
                if "pill" in refs and crop.size:
                    up = upright4(crop, refs["pill"], turn)
            res["upright"] = up
            res["status"] = "PASS" if inside and quarter and along and up and up["pass"] else "FAIL"
            st["scale_bar"] = res
        # ---- level
        m, src = _level_at_shot(logt, f"live-pin{pin}", pin)
        if src == "changed":
            st["level"] = {"status": "not measured", "error": "the level's text changed during the screenshot"}
        elif m is None:
            st["level"] = {"status": "FAIL", "error": "no level line at this turn"}
        else:
            text = m.group(2)
            tr = tuple(float(m.group(i)) for i in range(3, 7))
            box = tuple(float(m.group(i)) for i in range(7, 11))
            ar = next(((int(x.group(4)), int(x.group(5)), int(x.group(4)) + int(x.group(1)), int(x.group(5)) + int(x.group(2)))
                       for x in [_last(_SCALE_G15_LOG, logt, pin)] if x), None)
            res = {"text": text, "text_source": src, "box": box}
            if ar is None:
                res.update(status="not measured", error="image area unknown (no scale_bar line)")
            else:
                vx, vy, vw, vh = to_viewer(turn, ar, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                readouts = [n.bounds for n in nodes if any(k in n.text for k in ("µm/px", "Scale", "Focus", "ISO"))]
                pinb = [n.bounds for n in nodes if n.desc.startswith("Screen orientation")]
                clear = not any(_overlap4(box, b) for b in readouts + pinb)
                quarter = vx > vw / 2 and vy < vh / 2
                up = None
                if img is not None:
                    crop = _crop(img, tr)
                    if pin == 0:
                        refs["level"] = crop  # pin 0 is upright by definition; the control shifts only the judged turn
                        texts0["level"] = text
                    if "level" in refs and texts0.get("level") == text and crop.size:
                        up = upright4(crop, refs["level"], turn)
                res.update(viewer_xy=[round(vx), round(vy)], top_right_quarter=quarter, clear_of_readouts_and_pin=clear,
                           upright=up if up is not None else "not measured (pin 0 shows other text, or none)")
                # upright is excused only when pin 0 shows other text (or the text changed); no screenshot is a FAIL
                excused = img is not None and up is None
                res["status"] = "PASS" if quarter and clear and (excused or (up is not None and up["pass"])) else "FAIL"
            st["level"] = res
        # ---- sheet
        sx = run / f"sheet-pin{pin}.xml"
        if not sx.exists() or not sx.read_text(encoding="utf-8").startswith("<?xml"):
            st["sheet"] = {"status": "FAIL", "error": "sheet not captured"}
        else:
            sn, screen = parse_dump(sx.read_text(encoding="utf-8"))
            bars = [n.bounds for n in sn if n.cls == "android.widget.SeekBar"]
            bars_ok = bool(bars) and all(((b[2] - b[0]) > (b[3] - b[1])) == (turn % 180 == 0) for b in bars)
            on_screen = all(_inside(n.bounds, screen) for n in sn if n.interactive)
            js = judge_state(sn, screen, density, None)
            labels_ok = not js["small_targets"] and not js["unlabeled"]
            ff = [n.bounds for n in sn if n.desc.startswith("Find focus") or n.text.startswith("Find focus")]
            up = None
            simg = run / f"sheet-pin{pin}.png"
            if ff and simg.exists():
                crop = _crop(read_screencap(simg), ff[0])
                if pin == 0:
                    refs["ff"] = crop  # pin 0 is upright by definition; the control shifts only the judged turn
                if "ff" in refs and crop.size:
                    up = upright4(crop, refs["ff"], turn)

            def peak(key: str) -> str | None:
                p = run / f"{key}-pin{pin}.xml"
                t = p.read_text(encoding="utf-8") if p.exists() else ""
                if not t.startswith("<?xml"):
                    return None
                return next((n.desc for n in parse_dump(t)[0] if n.desc.startswith("Peaking")), None)

            p0 = next((n.desc for n in sn if n.desc.startswith("Peaking")), None)
            p1, p2 = peak("peak1"), peak("peak2")
            flips = p0 is not None and p1 is not None and p2 is not None and p1 != p0 and p2 == p0
            st["sheet"] = {"seekbars": [list(b) for b in bars], "seekbars_along_viewer_horizontal": bars_ok,
                           "inside_screen": on_screen, "g_ux_1_7": labels_ok, "small": js["small_targets"],
                           "unlabeled": js["unlabeled"], "find_focus_upright": up, "peaking": [p0, p1, p2],
                           "peaking_flips": flips,
                           "status": "PASS" if bars_ok and on_screen and labels_ok and up and up["pass"] and flips
                           else "FAIL"}
        states[str(pin)] = st
    v = {}
    for part in ("scale_bar", "level", "sheet"):
        ss = [states[p][part]["status"] for p in states]
        v[f"G-UX-15-{part}"] = ("FAIL" if "FAIL" in ss or len(ss) < 4 else
                                "NOT MEASURED" if "not measured" in ss else "PASS")
    return {"verdicts": v, "extra_turn": extra_turn, "states": states}


G16_HEADS = ("No scale", "Approximate scale", "Calibrated scale")
G16_READOUT_HINT = "Tap for what the scale means"


def _g16_expected(readout: str) -> str:
    """G-UX-16's table: the card line's opening words for what the scale readout shows."""
    if readout.startswith("Scale unknown"):
        return "No scale"
    if readout.startswith("≈"):
        return "Approximate scale"
    return "Calibrated scale"


def _g16_state(text: str, density: float, img: np.ndarray | None) -> dict[str, Any]:
    nodes, screen = parse_dump(text)
    ro = [n for n in nodes if n.desc.endswith(G16_READOUT_HINT)]
    line = next((n.text for n in nodes if n.text.startswith(G16_HEADS)), None)
    ok_btn = any((n.desc or n.text) == "Got it" for n in nodes)
    js = judge_state(nodes, screen, density, img)
    dp = 160.0 / density
    return {"readout": ro[0].text if ro else None, "readout_h_dp": round(ro[0].h * dp, 1) if ro else None,
            "card_line": line, "card": line is not None and ok_btn,
            "small": js["small_targets"], "unlabeled": js["unlabeled"], "low_contrast": js["low_contrast"],
            "contrast_measured": js["contrast_measured"]}


def judge_g16(run: Path) -> dict[str, Any]:
    """G-UX-16 from a g16 run (ux_audit.py --g16): first-run card, card per tier, labels and reach."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))

    def state(key: str) -> dict[str, Any] | None:
        p = run / f"{key}.xml"
        t = p.read_text(encoding="utf-8") if p.exists() else ""
        if not t.startswith("<?xml"):
            return None
        png = run / f"{key}.png"
        return _g16_state(t, density, read_screencap(png) if png.exists() else None)

    def matches(s: dict[str, Any]) -> bool:
        return bool(s["card"] and s["readout"] is not None and s["card_line"].startswith(_g16_expected(s["readout"])))

    def reach(s: dict[str, Any]) -> bool:
        return (not s["small"] and not s["unlabeled"] and not s["low_contrast"] and s["contrast_measured"]
                and (s["readout_h_dp"] or 0) >= 48)

    first, gone, again = state("first"), state("dismissed"), state("restarted")
    fr: dict[str, Any] = {"first": first, "dismissed": gone, "restarted": again}
    if first is None or gone is None or again is None:
        fr["status"] = "FAIL"
        fr["error"] = "a first-run dump was not captured"
    elif first["readout"] is not None and _g16_expected(first["readout"]) == "Calibrated scale":
        fr["status"] = "not measured"
    else:
        fr["status"] = "PASS" if matches(first) and not gone["card"] and not again["card"] else "FAIL"
    tiers: dict[str, Any] = {}
    want = {"inf": "No scale", "approx": "Approximate scale", "cal": "Calibrated scale"}
    for key, head in want.items():
        s = state(f"card-{key}")
        fs = run / f"focus_{key}.json"
        set_ok = json.loads(fs.read_text()).get("ok", False) if fs.exists() else False
        if s is None:
            tiers[key] = {"status": "FAIL", "error": "not captured"}
            continue
        reached = s["readout"] is not None and _g16_expected(s["readout"]) == head
        if not set_ok or not reached:
            tiers[key] = {**s, "focus_set": set_ok, "status": "not measured"}
            continue
        ok = matches(s) and (key != "inf" or "focus at infinity" in s["card_line"].lower())
        tiers[key] = {**s, "focus_set": set_ok, "status": "PASS" if ok else "FAIL"}
    card_dumps = [x for x in [first, *[tiers[k] for k in tiers]] if isinstance(x, dict) and x.get("card")]
    labels_ok = bool(card_dumps) and all(reach(x) for x in card_dumps)
    ts = [t["status"] for t in tiers.values()]
    v = {"G-UX-16-first-run": fr["status"].upper() if fr["status"] != "not measured" else "NOT MEASURED",
         "G-UX-16-each-tier": "FAIL" if "FAIL" in ts else "NOT MEASURED" if "not measured" in ts else "PASS",
         "G-UX-16-labels": "PASS" if labels_ok else "FAIL"}
    return {"verdicts": v, "first_run": fr, "tiers": tiers}


G17_SENDS = 5


def judge_g17(run: Path) -> dict[str, Any]:
    """G-UX-17 from a g17 run (ux_audit.py --g17): intents to the running app, Home and back, screen off and on."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))
    marks_p = run / "marks.json"
    if not marks_p.exists():
        v = {f"G-UX-17-{p}": "FAIL" for p in ("intents", "background", "screen_off", "labels", "taken_while_paused",
                                                                 "camera_refused")}
        return {"verdicts": v, "error": "no marks.json"}
    marks = {m["step"]: m for m in json.loads(marks_p.read_text())}

    def lines(name: str) -> list[str]:
        p = run / name
        return p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []

    app, ev = lines("logcat_app.txt"), lines("logcat_events.txt")

    def cut(ls: list[str], key: str, a: str, b: str | None) -> list[str]:
        if a not in marks or (b is not None and b not in marks):
            return []
        return ls[marks[a][key]:marks[b][key] if b else len(ls)]

    def opened(ls: list[str]) -> list[str]:
        return [ln.strip() for ln in ls if ": opened " in ln]

    # Intents: from the first open to 15 s after the last send
    res: dict[str, Any] = {}
    seg_app = cut(app, "app", "first-open", "intents-end")
    seg_ev = cut(ev, "events", "first-open", "intents-end")
    first_open = opened(cut(app, "app", "start", "first-open"))
    new_intents = [ln.strip() for ln in seg_ev if ("wm_new_intent" in ln or "am_new_intent" in ln) and PKG in ln]
    creates = [ln.strip() for ln in seg_ev if "am_create_activity" in ln and PKG in ln]
    reopen = opened(seg_app)
    reports_p = run / "reports.json"
    reports = json.loads(reports_p.read_text()) if reports_p.exists() else {}
    written = {rid: any(f"report_{rid}.json written" in ln for ln in app) for rid in reports}
    status = {}
    for rid, txt in reports.items():
        try:
            status[rid] = json.loads(txt).get("status")
        except (ValueError, AttributeError):
            status[rid] = None
    reports_ok = len(reports) == G17_SENDS and all(written.values()) and all(
        s is not None and s != "failed" for s in status.values())
    if not first_open:
        st = "FAIL"
    elif len(new_intents) < G17_SENDS:
        st = "not measured"
    else:
        st = "PASS" if not reopen and not creates and reports_ok else "FAIL"
    res["intents"] = {"first_open": first_open, "new_intents": new_intents, "creates": creates, "reopens": reopen,
                      "reports_written": written, "report_status": status, "status": st}

    # Background and screen off: the first open after leaving comes after coming back
    def leave_and_back(leave: str, back: str, end: str) -> dict[str, Any]:
        away = opened(cut(app, "app", leave, back))
        after = opened(cut(app, "app", back, end))
        ok = leave in marks and not away and bool(after)
        return {"opened_while_away": away, "opened_after_return": after[:1], "status": "PASS" if ok else "FAIL"}

    # Camera taken while paused (amended before its first run): an EVICT of the app's client after the camera app's
    # start makes it measured; then no crash or ANR, an open after the return, and a bench with >= 50 drawn frames.
    ce_p = run / "camera_events.json"
    if "cam-start" in marks and ce_p.exists():
        ce = json.loads(ce_p.read_text())
        t0 = str(marks["cam-start"]["t"])[:14]
        evict = [ln for ln in ce["events"] if "EVICT" in ln and PKG in ln and ln[:14] >= t0]
        crashes = [ln.strip() for ln in cut(ev, "events", "cam-start", "cam-end")
                   if ("am_crash" in ln or "am_anr" in ln) and PKG in ln]
        reopened = opened(cut(app, "app", "cam-return", "cam-end"))
        rc_p = run / "report_cam.json"
        frames, bstat = None, None
        if rc_p.exists():
            try:
                rep = json.loads(next(iter(json.loads(rc_p.read_text()).values())))
                bstat, frames = rep.get("status"), (rep.get("live") or {}).get("frames")
            except (ValueError, StopIteration, AttributeError):
                pass
        ok = not crashes and bool(reopened) and bstat == "ok" and (frames or 0) >= 50
        res["taken_while_paused"] = {"camera_activity": ce.get("camera_activity"), "evict": evict,
                                     "camera_events": [ln for ln in ce["events"] if ln[:14] >= t0][:12],
                                     "crashes": crashes, "opened_after_return": reopened[:1],
                                     "bench_status": bstat, "bench_frames": frames,
                                     "status": ("not measured" if not evict else "PASS" if ok else "FAIL")}
    else:
        res["taken_while_paused"] = {"status": "FAIL", "error": "the step was not captured"}
    # Camera refused (amended before its first run): each action sent while refused reports within 75 s, then a bench
    # streams again; measured only if the refusal took (an action not "ok", or a camera error in the app's log).
    rf_p = run / "refused.json"
    if rf_p.exists() and "refused-start" in marks:
        rf = json.loads(rf_p.read_text(encoding="utf-8"))
        sends = {s["tag"]: s for s in rf.get("sends", [])}

        def rep(tag: str) -> dict[str, Any]:
            s = sends.get(tag) or {}
            try:
                return json.loads(s["report"]) if s.get("report") else {}
            except ValueError:
                return {}

        refused = [sends.get(t) for t in ("ph", "fs", "lv")]
        statuses = {t: rep(t).get("status") for t in ("ph", "fs", "lv", "after")}
        cam_errors = [ln.strip() for ln in cut(app, "app", "refused-start", "refused-reset")
                      if " E holoscope" in ln or "holoscope.cam" in ln]
        took = rf.get("set_uid_state", {}).get("rc") == 0 and "nknown" not in rf.get("set_uid_state", {}).get("out", "")
        took = took and (any(statuses[t] != "ok" for t in ("ph", "fs", "lv")) or bool(cam_errors))
        crashes = [ln.strip() for ln in cut(ev, "events", "refused-start", "refused-end" if "refused-end" in marks
                                            else None) if ("am_crash" in ln or "am_anr" in ln) and PKG in ln]
        in_time = all(s is not None and s.get("report_after_s") is not None and s["report_after_s"] <= 75
                      for s in refused)
        after = rep("after")
        frames = (after.get("live") or {}).get("frames")
        back = (statuses["after"] == "ok" and (frames or 0) >= 50 and (sends.get("after") or {}).get("report_after_s")
                is not None)
        res["camera_refused"] = {"set_uid_state": rf.get("set_uid_state"), "reset_uid_state": rf.get("reset_uid_state"),
                                 "report_after_s": {t: (sends.get(t) or {}).get("report_after_s")
                                                    for t in ("ph", "fs", "lv", "after")},
                                 "status": ("not measured" if not took else
                                            "PASS" if in_time and back and not crashes else "FAIL"),
                                 "report_status": statuses,
                                 "warnings": {t: rep(t).get("warnings") for t in ("ph", "fs", "lv", "after")},
                                 "after_frames": frames, "camera_errors": cam_errors[:8], "crashes": crashes}
    else:
        res["camera_refused"] = {"status": "FAIL", "error": "the step was not captured"}
    res["background"] = leave_and_back("home", "return", "return-end")
    res["screen_off"] = leave_and_back("sleep", "wake", "wake-end")
    lp = run / "live.xml"
    t = lp.read_text(encoding="utf-8") if lp.exists() else ""
    if t.startswith("<?xml"):
        nodes, screen = parse_dump(t)
        png = run / "live.png"
        js = judge_state(nodes, screen, density, read_screencap(png) if png.exists() else None)
        lab_ok = not js["small_targets"] and not js["unlabeled"] and not js["low_contrast"] and js["contrast_measured"]
        res["labels"] = {"small": js["small_targets"], "unlabeled": js["unlabeled"],
                         "low_contrast": js["low_contrast"], "status": "PASS" if lab_ok else "FAIL"}
    else:
        res["labels"] = {"status": "FAIL", "error": "no live dump"}
    v = {f"G-UX-17-{k}": res[k]["status"].upper() if res[k]["status"] != "not measured" else "NOT MEASURED"
         for k in ("intents", "background", "screen_off", "labels", "taken_while_paused",
                                                                 "camera_refused")}
    return {"verdicts": v, **res}


G18_PANEL = ("Add drag", "Check", "Save", "Cancel")
G18_OWN_TEXT = ("Calibrate scale", "Add drag", "Undo", "Check", "Save", "Cancel", "−5", "−1", "+1", "+5")
G18_OWN_PREFIX = ("This drag", "Set the focus by hand", "Check passed", "Not calibrated", "Saved")

# G-UX-18 on a moved bench: what makes a located ruler usable (docs/gates/UX.md), fixed before the first run there
G18_MIN_SPAN_MM = 30.0       # usable inside the frame margin
G18_MAX_RMS_PITCH = 0.1      # the ticks' 1-D projective fit rms, as a share of the pitch
G18_MIN_TICK_SHARE = 0.8     # ticks found over the ticks the span implies
G18_MIN_DRAG_PX = 300.0      # the shortest planned drag, preview px (the engine's floor)


def g18_ruler_problems(found: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """Why a located ruler (holoscope.calib.locate_rulers) and its drags (plan_drags) cannot serve G-UX-18; empty if
    they can. The capture takes the first ruler, in locate_rulers' order, with none."""
    why = []
    if plan.get("usable_span_mm", 0.0) < G18_MIN_SPAN_MM:
        why.append(f"usable span {plan.get('usable_span_mm', 0.0):.1f} mm < {G18_MIN_SPAN_MM:g}")
    if found["fit"]["rms_px"] > G18_MAX_RMS_PITCH * found["pitch_px"]:
        why.append(f"fit rms {found['fit']['rms_px']:.2f} px > {G18_MAX_RMS_PITCH:g} of the pitch")
    want = found["span_mm"] / found["pitch_mm"] + 1
    if found["ticks"] < G18_MIN_TICK_SHARE * want:
        why.append(f"{found['ticks']} ticks of {want:.0f} the span implies")
    if not PRIOR_RATIO[0] <= found["pitch_ratio_to_prior"] <= PRIOR_RATIO[1]:  # the locator's own limit
        why.append(f"pitch {found['pitch_ratio_to_prior']:.2f} of the prior's")
    px = plan.get("preview_px") or [0.0]
    if min(px) < G18_MIN_DRAG_PX:
        why.append(f"shortest drag {min(px):.0f} preview px < {G18_MIN_DRAG_PX:g}")
    return why


def _g18_own(n: Node) -> bool:
    return (n.desc in G18_PANEL or n.desc == "Undo" or n.desc.startswith("Length ") or n.text in G18_OWN_TEXT
            or n.text.startswith(G18_OWN_PREFIX) or n.desc.startswith("Measure ")
            or bool(re.match(r"\d+ mm$", n.text)))


def g18_panel_clear(nodes: list[Node]) -> dict[str, Any]:
    """G-UX-18's "clear of the screen" in one dump: the panel's box (the union of its own nodes) and every other
    visible node of the app that overlaps it, except the handles' line."""
    mine = [n for n in nodes if _g18_own(n) and not n.desc.startswith("Measure ")]
    if not mine:
        return {"error": "no panel nodes"}
    box = (min(n.bounds[0] for n in mine), min(n.bounds[1] for n in mine),
           max(n.bounds[2] for n in mine), max(n.bounds[3] for n in mine))
    hits = [n.label() for n in nodes if not _g18_own(n) and (n.text.strip() or n.desc.strip() or n.interactive)
            and not _inside(box, n.bounds) and _overlap(n.bounds, box)]
    return {"panel_box": box, "overlaps": hits}


def judge_g18(run: Path, screen_only: bool = False) -> dict[str, Any]:
    """G-UX-18 from a g18 run (ux_audit.py --g18): the Measure mode calibration panel, dry runs only. With
    ``screen_only`` (a G-UX-18b screen run, ux_audit.py --g18b-screen) there is no ruler: the accepted check is not
    measured, and no dump of it is looked for."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))
    info = json.loads((run / "g18.json").read_text(encoding="utf-8")) if (run / "g18.json").exists() else {}

    def load(key: str) -> tuple[list[Node], tuple[int, int, int, int], dict[str, Any]] | None:
        p = run / f"{key}.xml"
        t = p.read_text(encoding="utf-8") if p.exists() else ""
        if not t.startswith("<?xml"):
            return None
        nodes, screen = parse_dump(t)
        png = run / f"{key}.png"
        return nodes, screen, judge_state(nodes, screen, density, read_screencap(png) if png.exists() else None)

    def desc(nodes: list[Node], d: str) -> Node | None:
        return next((n for n in nodes if n.desc == d), None)

    def labels_ok(js: dict[str, Any]) -> bool:
        return not js["small_targets"] and not js["unlabeled"] and not js["low_contrast"] and js["contrast_measured"]

    g18_parts = ("entry", "accepted_check", "refused_check", "size_hint", "nothing_saved", "scale_card", "labels",
             "clear_of_screen", "steady_image")
    if info.get("not_measured"):  # the bench in view gave no usable ruler (setup on a moved bench)
        return {"verdicts": {f"G-UX-18-{k}": "NOT MEASURED" for k in g18_parts}, "not_measured": info["not_measured"],
                "locate": info.get("locate")}
    res: dict[str, Any] = {"locate": info.get("locate")}
    live, measure, panel = load("live"), load("measure"), load("panel")
    entry: dict[str, Any] = {}
    if live is None or measure is None or panel is None:
        entry["status"] = "FAIL"
        entry["error"] = "a dump is missing"
    else:
        pn = panel[0]
        length = next((n.desc for n in pn if re.match(r"Length \d+ mm$", n.desc)), None)
        steps = [d for d in ("Length 1 mm shorter", "Length 1 mm longer") if desc(pn, d) is not None]
        controls = {c: desc(pn, c) is not None for c in G18_PANEL}
        box = next((n for n in pn if n.text == "Calibrate scale" and not n.interactive), None)
        handles = [desc(pn, d) for d in ("Measure start point", "Measure end point")]
        # the panel's box: the smallest box holding its title and its controls
        parts = [n for n in pn if n.desc in G18_PANEL or (box is not None and n is box)]
        if parts:
            pb = (min(n.bounds[0] for n in parts), min(n.bounds[1] for n in parts),
                  max(n.bounds[2] for n in parts), max(n.bounds[3] for n in parts))
        else:
            pb = None
        clear = pb is not None and all(h is not None and not _overlap(h.bounds, pb) for h in handles)
        entry.update({"in_live": desc(live[0], "Calibrate scale") is not None,
                      "in_measure": desc(measure[0], "Calibrate scale") is not None,
                      "length_node": length, "length_steps": steps, "controls": controls,
                      "panel_box": pb, "handles": [h.bounds if h else None for h in handles],
                      "handles_clear_of_panel": clear})
        ok = (entry["in_measure"] and not entry["in_live"] and length is not None and len(steps) == 2
              and all(controls.values()) and clear)
        entry["status"] = "PASS" if ok else "FAIL"
    res["entry"] = entry

    def check(key: str, accepted: bool) -> dict[str, Any]:
        st = load(key)
        rep = (info.get(key) or {}).get("report") or {}
        ia = rep.get("in_app") or {}
        out: dict[str, Any] = {"in_app": ia, "lengths": (info.get(key) or {}).get("lengths")}
        if st is None or not ia:
            out["status"] = "FAIL"
            out["error"] = "no dump or no report with in_app"
            return out
        line = next((n.text for n in st[0] if n.text.startswith(("Check passed", "Not calibrated", "Saved"))), None)
        out["panel_line"] = line
        common = (rep.get("action") == "calibrate" and ia.get("dry_run") is True and ia.get("saved") is False
                  and ia.get("drags") == 3)
        if accepted:
            if not ia.get("accepted"):
                out["status"] = "not measured"
                out["reason"] = ia.get("reason")
                return out
            m = re.search(r"plane distance ([\d.]+) mm", line or "")
            shown = m.group(1) if m else None
            same = shown is not None and f"{float(ia.get('height_mm', float('nan'))):.{len(shown.split('.')[-1])}f}" \
                == shown
            out.update({"shown_mm": shown, "same_as_report": same})
            out["status"] = "PASS" if common and line is not None and line.startswith("Check passed") and same \
                else "FAIL"
        else:
            want = "Not calibrated: " + str(ia.get("reason"))
            out["status"] = "PASS" if common and ia.get("accepted") is False and line == want else "FAIL"
        return out

    res["accepted_check"] = {"status": "not measured", "reason": "no ruler in a G-UX-18b screen run"} \
        if screen_only else check("check-ok", True)
    res["refused_check"] = check("check-refused", False)

    hint: dict[str, Any] = {}
    for k in ("hint-short", "hint-long"):
        st = load(k)
        add = desc(st[0], "Add drag") if st else None
        px = next((int(m.group(1)) for n in (st[0] if st else []) for m in [re.match(r"This drag: (\d+) px", n.text)]
                   if m), None)
        hint[k] = {"px": px, "add_enabled": add.enabled if add else None}
    s, lg = hint["hint-short"], hint["hint-long"]
    hint["status"] = ("PASS" if s["px"] is not None and s["px"] < 300 and s["add_enabled"] is False
                      and lg["px"] is not None and lg["px"] >= 300 and lg["add_enabled"] is True else "FAIL")
    res["size_hint"] = hint

    before, after = info.get("calibration_before"), info.get("calibration_after")
    saved = [k for k in ("reference", "check-ok", "check-refused")
             if (((info.get(k) or {}).get("report") if k != "reference" else info.get(k)) or {}).get("in_app", {})
             .get("saved")]
    res["nothing_saved"] = {"before": before, "after": after, "saved_reports": saved,
                            "status": "PASS" if before and before == after and not saved else "FAIL"}

    card = load("card")
    how = next((n.text for n in card[0] if n.text.startswith("How to calibrate")), None) if card else None
    res["scale_card"] = {"how": how, "status": "PASS" if how and "Measure" in how and "Calibrate scale" in how
                         and "computer" not in how else "FAIL"}

    checks = ("check-refused",) if screen_only else ("check-ok", "check-refused")
    panel_dumps = ["panel", "hint-short", "hint-long", *checks]
    lab = {}
    for k in panel_dumps:
        st = load(k)
        lab[k] = None if st is None else {"small": st[2]["small_targets"], "unlabeled": st[2]["unlabeled"],
                                          "low_contrast": st[2]["low_contrast"], "ok": labels_ok(st[2])}
    res["labels"] = {"dumps": lab, "status": "PASS" if all(v and v["ok"] for v in lab.values()) else "FAIL"}

    # Clear of the screen (amended after run 1): the panel's box overlaps no other visible node of the app
    clear: dict[str, Any] = {}
    for k in panel_dumps:
        st = load(k)
        clear[k] = None if st is None else g18_panel_clear(st[0])
    res["clear_of_screen"] = {"dumps": clear, "status": "PASS" if all(
        v and "overlaps" in v and not v["overlaps"] for v in clear.values()) else "FAIL"}
    # Steady image (amended after run 3): the image area (the gesture layer's box) does not move while the panel is open
    drag_names = ("-drag1", "-drag2", "-drag3") if (run / f"{checks[0]}-drag1.xml").exists() else \
        ("-drag35", "-drag40", "-drag45")  # runs 1-4 named the drags by their old-bench lengths
    steady_keys = ["hint-short", "hint-long"] + [f"{c}{s}" for c in checks
                                                 for s in ("-start", *drag_names, "")]
    ref = load("panel")
    ref_box = next((n.bounds for n in ref[0] if n.desc == GESTURE_DESC), None) if ref else None
    boxes: dict[str, Any] = {}
    for k in steady_keys:
        st = load(k)
        boxes[k] = next((n.bounds for n in st[0] if n.desc == GESTURE_DESC), None) if st else None
    moved = [k for k, b in boxes.items() if b != ref_box]
    res["steady_image"] = {"panel": ref_box, "dumps": boxes, "moved": moved,
                           "status": "PASS" if ref_box is not None and not moved else "FAIL"}
    res["reference"] = (info.get("reference") or {}).get("in_app")
    v = {f"G-UX-18-{k}": res[k]["status"].upper() if res[k]["status"] != "not measured" else "NOT MEASURED"
         for k in g18_parts}
    return {"verdicts": v, **res}


G18B_PARTS = ("entry", "length_entry", "size_hint", "refused_check", "nothing_saved", "scale_card", "labels",
              "clear_of_screen", "steady_image", "rotation")
G18B_LENGTHS = ["Length 15 mm", "Length 16 mm", "Length 15 mm", "Length 10 mm", "Length 5 mm", "Length 1 mm",
                "Length 1 mm"]  # +5, +1, -1, -5, -5, -5, -5 from 10 mm (docs/gates/UX.md)


def judge_g18b(run: Path) -> dict[str, Any]:
    """G-UX-18b's screen parts from a screen run (ux_audit.py --g18b-screen): G-UX-18's judge with no ruler, plus the
    length entry and the panel at pins 90/180/270 and back to Auto. The ruler parts are not measured in such a run."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))
    info = json.loads((run / "g18.json").read_text(encoding="utf-8")) if (run / "g18.json").exists() else {}
    base = judge_g18(run, screen_only=True)
    if "not_measured" in base:
        return {"verdicts": {f"G-UX-18b-{k}": "NOT MEASURED" for k in G18B_PARTS + ("accepted_check",
                                                                                   "refused_on_ruler")},
                "not_measured": base["not_measured"], "locate": base.get("locate")}
    res: dict[str, Any] = {k: base[k] for k in ("entry", "refused_check", "size_hint", "nothing_saved", "scale_card",
                                               "labels", "clear_of_screen", "steady_image")}
    steps = info.get("length_steps") or []
    seen = [s[1] for s in steps]
    res["length_entry"] = {"opening": base["entry"].get("length_node"), "after_each_step": seen,
                           "status": "PASS" if base["entry"].get("length_node") == "Length 10 mm"
                           and seen == G18B_LENGTHS else "FAIL"}
    rot: dict[str, Any] = {}
    for key, pin in (("rot-pin90", "pin90_set"), ("rot-pin180", "pin180_set"), ("rot-pin270", "pin270_set"),
                     ("rot-auto", "pin_auto_set")):
        p = run / f"{key}.xml"
        text = p.read_text(encoding="utf-8") if p.exists() else ""
        if not text.startswith("<?xml") or not info.get(pin):
            rot[key] = {"error": "no dump" if not text.startswith("<?xml") else "pin not set"}
            continue
        nodes, screen = parse_dump(text)
        png = run / f"{key}.png"
        js = judge_state(nodes, screen, density, read_screencap(png) if png.exists() else None)
        cl = g18_panel_clear(nodes)
        length = next((n.desc for n in nodes if re.match(r"Length \d+ mm$", n.desc)), None)
        ok = (dump_rotation(text) == 0 and "overlaps" in cl and not cl["overlaps"] and not js["small_targets"]
              and not js["unlabeled"] and not js["low_contrast"] and js["contrast_measured"]
              and length == "Length 16 mm")
        rot[key] = {"window_rotation": dump_rotation(text), "clear": cl, "small": js["small_targets"],
                    "unlabeled": js["unlabeled"], "low_contrast": js["low_contrast"], "length": length, "ok": ok}
    res["rotation"] = {"dumps": rot, "status": "PASS" if all(v.get("ok") for v in rot.values()) else "FAIL"}
    v = {f"G-UX-18b-{k}": res[k]["status"].upper() for k in G18B_PARTS}
    v.update({"G-UX-18b-accepted_check": "NOT MEASURED", "G-UX-18b-refused_on_ruler": "NOT MEASURED"})
    return {"verdicts": v, "ruler_parts": "not measured: a screen run has no ruler (docs/gates/UX.md, G-UX-18b)",
            **res}


G19_TOL, G19_MIN_DRAG_RATIO = 0.03, 1.3
G19_REASONS = ("no scale", "no measurement", "measurement library")
_PX = re.compile(r"([0-9]+) px")
G19_HANDLES = ("Measure start point", "Measure end point")
G19_ENTRY = "Calibrate scale"  # G-UX-18's entry control, which the how-to line names
G19_PARTS = ("no_card", "pixels", "follows", "reason", "labels", "clear")


def _g19_handle_gap(nodes: list[Node]) -> float | None:
    """View distance between the two Measure handles' centres, from their bounds."""
    c = []
    for d in G19_HANDLES:
        h = [n.bounds for n in nodes if n.desc == d]
        if not h:
            return None
        b = h[0]
        c.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
    return float(np.hypot(c[1][0] - c[0][0], c[1][1] - c[0][1]))


def judge_g19(run: Path, tol: float = G19_TOL, min_drag_ratio: float = G19_MIN_DRAG_RATIO) -> dict[str, Any]:
    """G-UX-19 from a g19 run (ux_audit.py --g19): Measure shows pixels, the reason and how to calibrate."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))

    def load(key: str) -> tuple[list[Node], tuple[int, int, int, int]] | None:
        p = run / f"{key}.xml"
        t = p.read_text(encoding="utf-8") if p.exists() else ""
        return parse_dump(t) if t.startswith("<?xml") else None  # a failed dump is not captured

    def readout(nodes: list[Node]) -> list[str] | None:
        hit = [n for n in nodes if n.desc.startswith("Length")]
        return hit[0].text.split("\n") if hit else None

    def px_of(lines: list[str] | None) -> int | None:
        m = _PX.fullmatch(lines[0].strip()) if lines else None
        return int(m.group(1)) if m else None

    d1, d2 = load("m1"), load("m2")
    res: dict[str, Any] = {}
    if d1 is None:
        v = {f"G-UX-19-{k}": "FAIL" for k in G19_PARTS}
        return {"verdicts": v, "error": "m1.xml not captured"}
    n1 = d1[0]
    r1 = readout(n1)
    r2 = readout(d2[0]) if d2 else None
    res["readout1"], res["readout2"] = r1, r2
    if r1 and any(_LENGTH.search(x) for x in r1):
        v = {f"G-UX-19-{k}": "NOT MEASURED" for k in G19_PARTS}
        return {"verdicts": v, **res, "error": "the readout shows a length: the scale is calibrated at this focus"}
    tab = [n.desc for n in n1 if n.desc.startswith("Measure mode")]
    built = [n.text for n in n1 if "not built" in n.text.lower() or n.text.lower().startswith("measure · not yet")]
    res["no_card"] = {"measure_tab": tab, "not_built_texts": built,
                      "status": "PASS" if tab and not any("not yet available" in t.lower() for t in tab) and not built
                      else "FAIL"}
    p1, p2 = px_of(r1), px_of(r2)
    unit = [x for r in (r1, r2) if r for x in r if _LENGTH.search(x)]
    res["pixels"] = {"p1": p1, "p2": p2, "lengths": unit,
                     "status": "PASS" if p1 is not None and p2 is not None and not unit else "FAIL"}
    g1 = _g19_handle_gap(n1)
    g2 = _g19_handle_gap(d2[0]) if d2 else None
    fol: dict[str, Any] = {"d1": g1, "d2": g2, "p1": p1, "p2": p2}
    if g1 is None or g2 is None or not g1:
        fol.update(status="FAIL", error="a handle is missing from a dump")
    elif g2 / g1 < min_drag_ratio:
        fol.update(status="not measured", drag_ratio=round(g2 / g1, 3))
    elif not p1 or p2 is None:
        fol.update(status="FAIL", error="no pixel count in a dump")
    else:
        q = (p2 / p1) / (g2 / g1)
        fol.update(status="PASS" if abs(q - 1) <= tol else "FAIL", drag_ratio=round(g2 / g1, 3),
                   px_ratio=round(p2 / p1, 3), q=round(q, 4))
    res["follows"] = fol
    reason = r1[1].strip() if r1 and len(r1) > 1 else None
    how = r1[-1].strip() if r1 and len(r1) > 2 else None
    entry = any(n.interactive and (n.desc or n.text).startswith(G19_ENTRY) for n in n1)
    res["reason"] = {"reason": reason, "how_to": how, "entry_on_screen": entry,
                     "status": "PASS" if reason and reason.lower().startswith(G19_REASONS) and how
                     and how.startswith("How to calibrate") and G19_ENTRY in how and entry else "FAIL"}
    labs: dict[str, Any] = {}
    lab_ok = d2 is not None
    for key, d in (("m1", d1), ("m2", d2)):
        if d is None:
            continue
        png = run / f"{key}.png"
        js = judge_state(d[0], d[1], density, read_screencap(png) if png.exists() else None)
        ok = not js["small_targets"] and not js["unlabeled"] and not js["low_contrast"] and js["contrast_measured"]
        labs[key] = {"small": js["small_targets"], "unlabeled": js["unlabeled"], "low_contrast": js["low_contrast"],
                     "contrast_measured": js["contrast_measured"], "ok": ok}
        lab_ok = lab_ok and ok
    res["labels"] = {**labs, "status": "PASS" if lab_ok else "FAIL"}
    clear: dict[str, Any] = {}
    clear_ok = d2 is not None
    for key, d in (("m1", d1), ("m2", d2)):
        if d is None:
            continue
        hits = g19_overlaps(d[0])
        clear[key] = hits
        clear_ok = clear_ok and hits is not None and not hits
    res["clear"] = {**clear, "status": "PASS" if clear_ok else "FAIL"}
    v = {f"G-UX-19-{k}": res[k]["status"].upper() if res[k]["status"] != "not measured" else "NOT MEASURED"
         for k in G19_PARTS}
    return {"verdicts": v, **res}


def g19_overlaps(nodes: list[Node]) -> list[dict[str, Any]] | None:
    """Nodes with text or a description whose bounds meet the Measure readout's, except those that contain all of it
    (the screen's layers); None when there is no readout."""
    ro = [n for n in nodes if n.desc.startswith("Length")]
    if not ro:
        return None
    r = ro[0].bounds
    out = []
    for n in nodes:
        b = n.bounds
        if n is ro[0] or not (n.text.strip() or n.desc.strip()):
            continue
        if b[0] <= r[0] and b[1] <= r[1] and b[2] >= r[2] and b[3] >= r[3]:
            continue
        if b[0] < r[2] and r[0] < b[2] and b[1] < r[3] and r[1] < b[3]:
            out.append({"node": (n.text or n.desc)[:60], "bounds": list(b)})
    return out


G20_SHUTTER = re.compile(r"photo_\d{8}-\d{6}\.(png|jpg)")
G20_OPEN_MS = 1000.0
G20_MIN_TOTAL, G20_MIN_USER, G20_MIN_TEST = 90, 1, 10
G20_PARTS = ("default", "toggle", "newest", "nothing_deleted", "labels")
_G20_OPEN = re.compile(r"gallery open (\S+)")
_G20_SHOWN = re.compile(r"gallery shown (\w+) (\S+) (\d+) ms")
_G20_COUNT = re.compile(r"\((\d+)\)")


def g20_split(listing: dict[str, list[int]], reports: dict[str, str | None]) -> tuple[list[str], list[str]]:
    """The user's captures and the test captures, each newest first, by G-UX-20's rule: the report's top-level
    "source", else the UI shutter's name pattern. Written apart from the app's code, as the check of it. G-UX-20b:
    Stitch mosaics (stitch_*) are captures too, and `reports` holds each capture's run report as the capture found it
    (ux_audit.py g20_run, a derived image following its run)."""
    user, test = [], []
    for name in sorted((n for n in listing if n.startswith(("photo_", "stitch_")) and n.endswith((".png", ".jpg"))
                        or n.startswith("sr_") and n.endswith(".png") and not n.endswith("_single.png")),  # G-UX-20c
                       key=lambda n: -listing[n][0]):
        src = None
        try:
            o = json.loads(reports.get(name) or "")
            src = o.get("source") if isinstance(o, dict) else None
        except ValueError:
            pass
        mine = src == "user" or (src != "automated" and G20_SHUTTER.fullmatch(name) is not None)
        (user if mine else test).append(name)
    return user, test


def judge_g20(run: Path) -> dict[str, Any]:
    """G-UX-20 from a g20 run (ux_audit.py --g20): user captures by default, the toggle, the newest photo open within
    a second in each view, nothing deleted, labels."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    density = float(meta.get("density", 480))
    g = json.loads((run / "g20.json").read_text(encoding="utf-8"))
    before, after = g["before"], g["after"]
    user, test = g20_split(before, g["reports"])
    res: dict[str, Any] = {"user": len(user), "test": len(test), "user_names": user}
    if len(user) < G20_MIN_USER or len(test) < G20_MIN_TEST or len(user) + len(test) < G20_MIN_TOTAL:
        return {"verdicts": {f"G-UX-20-{k}": "NOT MEASURED" for k in G20_PARTS}, **res,
                "error": "too few captures of a kind, or not the full gallery"}

    def load(key: str) -> tuple[list[Node], tuple[int, int, int, int]] | None:
        p = run / f"{key}.xml"
        t = p.read_text(encoding="utf-8") if p.exists() else ""
        return parse_dump(t) if t.startswith("<?xml") else None

    def state(nodes: list[Node]) -> dict[str, Any]:
        title = next((n.text for n in nodes if n.text.startswith("Captures · ")), None)
        tog = next((n.desc for n in nodes if n.desc.startswith(("Show test captures", "Hide test captures"))), None)
        cells = [n for n in nodes if n.desc.startswith(GRID_CAPTURES) and n.cls.endswith("ImageView")]
        fb = first_grid_cell(nodes)
        first = next((n.desc for n in cells if fb and n.bounds == tuple(fb)), None)
        m = _G20_COUNT.search(tog or "")
        return {"title": title, "toggle": tog, "toggle_n": int(m.group(1)) if m else None,
                "cells": [n.desc for n in cells], "first": first}

    grid, grid_all = load("grid"), load("grid-all")
    sg = state(grid[0]) if grid else None
    sa = state(grid_all[0]) if grid_all else None
    res["grid"], res["grid_all"] = sg, sa
    ok = bool(sg) and sg["title"] == f"Captures · {len(user)}" and bool(sg["toggle"]) \
        and sg["toggle"].startswith("Show test captures") and sg["toggle_n"] == len(test) \
        and bool(sg["cells"]) and set(sg["cells"]) <= set(user) \
        and (len(user) > 6 or set(sg["cells"]) == set(user))
    res["default"] = {"status": "PASS" if ok else "FAIL"}
    newest_all = max(user + test, key=lambda n: before[n][0])
    tied = {n for n in user + test if before[n][0] == before[newest_all][0]}
    ok = bool(sa) and sa["title"] == f"Captures · {len(user) + len(test)}" and bool(sa["toggle"]) \
        and sa["toggle"].startswith("Hide test captures") and sa["toggle_n"] == len(test) and sa["first"] in tied
    res["toggle"] = {"newest_of_all": sorted(tied), "status": "PASS" if ok else "FAIL"}
    log = (run / "log.txt").read_text(encoding="utf-8") if (run / "log.txt").exists() else ""
    opens: list[dict[str, Any]] = []
    for ln in log.splitlines():
        m = _G20_OPEN.search(ln)
        if m:
            opens.append({"name": m.group(1), "shown": []})
            continue
        m = _G20_SHOWN.search(ln)
        if m and opens and m.group(2) == opens[-1]["name"]:
            opens[-1]["shown"].append([m.group(1), int(m.group(3))])
    want = [user[0], None]  # the default view's first cell is the newest user capture; the full view's, any tied
    views = []
    for i, (key, w) in enumerate(zip(("viewer", "viewer-all"), want)):
        o = opens[i] if i < len(opens) else None
        vd = load(key)
        name_ok = o is not None and (o["name"] == w if w else o["name"] in tied)
        fast = o is not None and bool(o["shown"]) and o["shown"][0][1] <= G20_OPEN_MS
        on_screen = bool(vd) and o is not None and any(n.text.startswith(o["name"]) for n in vd[0])
        views.append({"open": o, "name_ok": name_ok, "fast": fast, "on_screen": on_screen})
    res["newest"] = {"views": views, "status": "PASS" if all(v["name_ok"] and v["fast"] and v["on_screen"]
                                                             for v in views) else "FAIL"}
    gone = sorted(set(before) - set(after))
    res["nothing_deleted"] = {"gone": gone[:20], "status": "PASS" if not gone else "FAIL"}
    labs: dict[str, Any] = {}
    lab_ok = grid is not None and grid_all is not None
    for key, d in (("grid", grid), ("grid-all", grid_all)):
        if d is None:
            continue
        png = run / f"{key}.png"
        js = judge_state(d[0], d[1], density, read_screencap(png) if png.exists() else None)
        ok = not js["small_targets"] and not js["unlabeled"] and not js["low_contrast"] and js["contrast_measured"]
        labs[key] = {"small": js["small_targets"], "unlabeled": js["unlabeled"], "low_contrast": js["low_contrast"],
                     "contrast_measured": js["contrast_measured"]}
        lab_ok = lab_ok and ok
    res["labels"] = {**labs, "status": "PASS" if lab_ok else "FAIL"}
    return {"verdicts": {f"G-UX-20-{k}": res[k]["status"] for k in G20_PARTS}, **res}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--orientation", action="store_true", help="judge G-UX-9/10 (an orientation run directory)")
    ap.add_argument("--g11", action="store_true", help="judge G-UX-11 (a g11 run directory)")
    ap.add_argument("--world", nargs=2, type=Path, metavar=("PHOTO", "FIT"),
                    help="judge the G-UX-11 world part: the gravity photo and its calib --pose output")
    ap.add_argument("--p12", action="store_true", help="judge G-UX-12 (a p12 run directory)")
    ap.add_argument("--extra-turn", type=int, default=0, help="world part: turn every screenshot further (control)")
    ap.add_argument("--g13", action="store_true", help="judge G-UX-13 (a run directory with gallery.xml)")
    ap.add_argument("--g14", action="store_true", help="judge G-UX-14 (a g14 run directory)")
    ap.add_argument("--g15", action="store_true", help="judge G-UX-15 (a g15 run directory)")
    ap.add_argument("--g16", action="store_true", help="judge G-UX-16 (a g16 run directory)")
    ap.add_argument("--g17", action="store_true", help="judge G-UX-17 (a g17 run directory)")
    ap.add_argument("--g18", action="store_true", help="judge G-UX-18 (a g18 run directory)")
    ap.add_argument("--g18b", action="store_true", help="judge G-UX-18b's screen parts (a g18b-screen run)")
    ap.add_argument("--g19", action="store_true", help="judge G-UX-19 (a g19 run directory)")
    ap.add_argument("--g20", action="store_true", help="judge G-UX-20 (a g20 run directory)")
    a = ap.parse_args(argv)
    if a.g20:
        res = judge_g20(a.run)
    elif a.g19:
        res = judge_g19(a.run)
    elif a.g18b:
        res = judge_g18b(a.run)
    elif a.g18:
        res = judge_g18(a.run)
    elif a.g16:
        res = judge_g16(a.run)
    elif a.g17:
        res = judge_g17(a.run)
    elif a.g15:
        res = judge_g15(a.run, a.extra_turn)
    elif a.g13:
        res = judge_g13(a.run)
    elif a.g14:
        res = judge_g14(a.run)
    elif a.p12:
        res = judge_p12(a.run, a.extra_turn, *(a.world or (None, None)))
    elif a.world:
        res = judge_world(a.run, *a.world, extra_turn=a.extra_turn)
    else:
        res = judge_g11(a.run) if a.g11 else judge_orientation(a.run) if a.orientation else judge_dir(a.run)
    js = json.dumps(res, indent=1)
    if a.out:
        a.out.write_text(js + "\n")
    print(json.dumps(res["verdicts"], indent=1))
    return 0 if all(v == "PASS" for v in res["verdicts"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
