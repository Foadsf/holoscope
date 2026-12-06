"""G-UX judge (holoscope.gates.ux) on synthetic dumps and screenshots."""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

from holoscope.gates import ux

PKG = ux.PKG


def node(desc: str, b: tuple[int, int, int, int], clickable: bool = True, text: str = "", selected: bool = False,
         cls: str = "android.widget.TextView") -> str:
    return (f'<node text="{text}" resource-id="" class="{cls}" package="{PKG}" content-desc="{desc}" '
            f'clickable="{str(clickable).lower()}" long-clickable="false" checkable="false" scrollable="false" '
            f'enabled="true" selected="{str(selected).lower()}" bounds="[{b[0]},{b[1]}][{b[2]},{b[3]}]" />')


def dump(nodes: list[str], w: int = 1440, h: int = 2960) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?><hierarchy rotation="0">'
            f'<node class="android.widget.FrameLayout" package="{PKG}" bounds="[0,0][{w},{h}]">'
            + "".join(nodes) + "</node></hierarchy>")


def png(img: np.ndarray) -> bytes:
    """Minimal RGB PNG writer (filter 0) for the tests."""
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def live_nodes(tab_h: int = 168) -> list[str]:
    out = []
    x = 0
    for m in ux.MODES:
        out.append(node(f"{m} mode", (x, 2500, x + 200, 2500 + tab_h), selected=(m == "Live")))
        x += 205
    out.append(node("Shutter, take photo", (606, 2700, 834, 2928)))
    out.append(node("Camera settings, show", (1100, 2740, 1268, 2908)))
    return out


def test_parse_and_small_targets() -> None:
    nodes, screen = ux.parse_dump(dump([node("Tiny", (0, 0, 100, 100)), node("Big", (0, 200, 200, 400))]))
    assert screen == (0, 0, 1440, 2960)
    r = ux.judge_state(nodes, screen, 480, None)
    assert [s["node"] for s in r["small_targets"]] == ["Tiny"]  # 100 px = 33 dp at 480 dpi
    assert r["unlabeled"] == []


def test_overlap_and_offscreen_and_unlabeled() -> None:
    nodes, screen = ux.parse_dump(dump([node("A", (0, 0, 300, 300)), node("B", (200, 200, 500, 500)),
                                        node("", (1300, 0, 1500, 200))]))
    r = ux.judge_state(nodes, screen, 480, None)
    assert ["A", "B"] in r["overlaps"]
    assert len(r["offscreen"]) == 1 and len(r["unlabeled"]) == 1


def test_contrast_on_screenshot() -> None:
    img = np.full((400, 400, 3), 20, np.uint8)
    img[50:70, 50:150] = 240  # light text on dark: high contrast
    img[250:270, 50:150] = 40  # dark grey on dark: low contrast
    nodes, screen = ux.parse_dump(dump([node("", (40, 40, 160, 80), False, text="good"),
                                        node("", (40, 240, 160, 280), False, text="bad")], 400, 400))
    r = ux.judge_state(nodes, screen, 160, img)
    assert [x["node"] for x in r["low_contrast"]] == ["bad"]


def test_png_decoder_matches_opencv() -> None:
    cv2 = pytest.importorskip("cv2")
    rng = np.random.default_rng(1)
    img = rng.integers(0, 256, (37, 53, 3), dtype=np.uint8)
    img[:, :20] = 128  # flat areas make the encoder choose Sub/Up/Avg/Paeth filters
    ok, enc = cv2.imencode(".png", img[:, :, ::-1])
    assert ok
    assert np.array_equal(ux.decode_png(enc.tobytes()), img)
    assert np.array_equal(ux.decode_png(png(img)), img)


def test_judge_dir_modes_and_reach(tmp_path: Path) -> None:
    (tmp_path / "meta.json").write_text(json.dumps({"density": 480}))
    (tmp_path / "live_portrait.xml").write_text(dump(live_nodes()))
    for m in ux.MODES:
        nodes = [n.replace('selected="true"', 'selected="false"') for n in live_nodes()]
        nodes = [n.replace(f'content-desc="{m} mode" clickable="true" long-clickable="false" checkable="false" '
                           f'scrollable="false" enabled="true" selected="false"',
                           f'content-desc="{m} mode" clickable="true" long-clickable="false" checkable="false" '
                           f'scrollable="false" enabled="true" selected="true"') for n in nodes]
        (tmp_path / f"mode-{m.lower()}_portrait.xml").write_text(dump(nodes))
    res = ux.judge_dir(tmp_path)
    assert res["verdicts"]["G-UX-1"] == "PASS"
    assert res["verdicts"]["G-UX-2"] == "PASS"
    assert res["thumb_reach"]["portrait"]["pass"] is True
    # No landscape and no screenshots: those gates cannot pass.
    assert res["verdicts"]["G-UX-4-geometry"] == "FAIL"
    assert res["verdicts"]["G-UX-3-contrast-on-screen"] == "FAIL"


def test_mode_tab_too_small_fails(tmp_path: Path) -> None:
    (tmp_path / "meta.json").write_text(json.dumps({"density": 480}))
    (tmp_path / "live_portrait.xml").write_text(dump(live_nodes(tab_h=120)))  # 40 dp tall
    assert ux.judge_dir(tmp_path)["verdicts"]["G-UX-1"] == "FAIL"


def test_orientation_helpers() -> None:
    rng = np.random.default_rng(2)
    phone = rng.integers(0, 256, (90, 60, 3), dtype=np.uint8)
    for r in (0, 90, 180, 270):
        shown = np.rot90(phone, k=r // 90)  # what the display shows when the graphics turn by r
        assert np.array_equal(ux.to_phone(shown, r), phone)
    assert ux.ncc(phone, phone) > 0.999
    assert ux.ncc(phone, np.rot90(phone, 2)) < 0.5
    assert ux.ncc(phone, np.rot90(phone)) != ux.ncc(phone, np.rot90(phone))  # NaN: aspect differs
    assert ux.dump_rotation('<hierarchy rotation="3"><node/></hierarchy>') == 270


G13 = Path(__file__).resolve().parents[2] / "docs/evidence/G-UX/2026-12-04-gallery-a11y-g13"


def test_g13_lattice_on_phone_dumps() -> None:
    """Wire-captured dumps of the same 51 photos: main 5cb56bf drops the newest cell, the fix keeps it."""
    ctl = ux.grid_lattice((G13 / "control-main-5cb56bf/gallery.xml").read_text(encoding="utf-8"))
    fix = ux.grid_lattice((G13 / "fix/gallery.xml").read_text(encoding="utf-8"))
    assert not ctl["pass"] and not ctl["first_at_top_left"] and ctl["slots"][0] == 1
    assert fix["pass"] and fix["cells"] == ctl["cells"] + 1 and fix["columns"] == 4


G15_BG = Path(__file__).resolve().parent / "data" / "g15_level_bg"


def _level_crop(bg: np.ndarray, turn: int, alpha: float, text: str = "16.0") -> np.ndarray:
    """The level's text as LevelView draws it since 172a59f, white on a Style.SURFACE pill (alpha 0.9) at the
    square's bottom-left, the square turned clockwise about its centre by `turn`, over a real background; returns the
    text box crop as the judge cuts it from a screenshot."""
    cv2 = pytest.importorskip("cv2")
    s = bg.shape[0]
    pad, size = 12, 30  # 4 dp at 480 dpi; LevelView's 30 px text
    scale = cv2.getFontScaleFromHeight(cv2.FONT_HERSHEY_SIMPLEX, size - 8, 2)
    (tw, _), base_d = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
    x0, x1, y1 = 2, 2 + pad + tw + pad, s - 2
    y0 = y1 - pad - base_d - size - pad
    layer = np.zeros((s, s, 3), np.float64)
    mask = np.zeros((s, s), np.float64)
    layer[y0:y1, x0:x1] = (0x16, 0x10, 0x0B)  # Style.SURFACE 0xE60B1016 as BGR
    mask[y0:y1, x0:x1] = alpha
    txt = np.zeros((s, s), np.uint8)
    cv2.putText(txt, text, (x0 + pad, y1 - pad - base_d), cv2.FONT_HERSHEY_SIMPLEX, scale, 255, 2, cv2.LINE_AA)
    box = np.zeros((s, s), np.uint8)
    box[y0:y1, x0:x1] = 1
    k = -(turn // 90)
    layer, mask, txt, box = (np.rot90(a, k) for a in (layer, mask, txt, box))
    out = bg.astype(np.float64) * (1 - mask[..., None]) + layer * mask[..., None]
    t = txt[..., None] / 255.0
    out = out * (1 - t) + 255 * t
    ys, xs = np.nonzero(box)
    return out[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def test_g15_level_pill_same_upright_judgement_at_every_pin() -> None:
    """Off-phone check for G-UX-15's level part. Backgrounds: the phone's scene behind the level's box at each pin
    (run 2 screenshots, taken where no overlay covered it). The same text on the pill is upright at all four pins,
    near NCC 1, and fails at every pin when judged 90° further. (Other digits on the pill still score about 0.75, so\n    pairing the right text, as the capture markers now do, matters.)"""
    cv2 = pytest.importorskip("cv2")
    bg = {p: cv2.imread(str(G15_BG / f"bg_{p}.png")) for p in (0, 90, 180, 270)}
    ref = _level_crop(bg[0], 0, 0.9)
    same = {p: ux.upright4(_level_crop(bg[p], p, 0.9), ref, p) for p in (0, 90, 180, 270)}
    assert all(r["pass"] and r["ncc"]["0"] >= 0.95 for r in same.values()), same
    # the gate's control: the same crops judged 90° further must fail at every pin
    turned = {p: ux.upright4(_level_crop(bg[p], p, 0.9), ref, (p + 90) % 360) for p in (0, 90, 180, 270)}
    assert not any(r["pass"] for r in turned.values()), turned


def test_g15_level_text_read_between_capture_markers() -> None:
    line = "12-04 20:48:3{0}.000 I/holoscope.ui(1): level turn={1} text={2} text_rect=1,2,3,4 view=5,6,7,8\n"
    mark = "12-04 20:48:3{0}.500 I/holoscope.ui(1): capture {1} live-pin90\n"
    log = line.format(1, 90, "16.0°") + line.format(2, 90, "16.1°") + mark.format(3, "begin") + mark.format(4, "end") \
        + line.format(5, 90, "16.0°")
    m, src = ux._level_at_shot(log, "live-pin90", 90)
    assert src == "at the shot" and m is not None and m.group(2) == "16.1°"  # not the later 16.0°
    during = mark.format(3, "begin") + line.format(3, 90, "16.0°") + mark.format(4, "end")
    assert ux._level_at_shot(line.format(1, 90, "16.1°") + during, "live-pin90", 90)[1] == "changed"
    m, src = ux._level_at_shot(line.format(1, 90, "16.1°") + line.format(2, 90, "16.0°"), "live-pin90", 90)
    assert src == "last line" and m.group(2) == "16.0°"

def test_g17_returns_its_verdicts(tmp_path):
    """judge_g17 built its verdicts and fell off the end (issue #96): it returned None, and the CLI's res["verdicts"]
    raised TypeError. An empty run still judges every G-UX-17 part (each FAIL or NOT MEASURED, none missing)."""
    (tmp_path / "marks.json").write_text("[]", encoding="utf-8")
    res = ux.judge_g17(tmp_path)
    assert isinstance(res, dict)
    parts = ("intents", "background", "screen_off", "labels", "taken_while_paused", "camera_refused")
    assert set(res["verdicts"]) == {f"G-UX-17-{p}" for p in parts}
    assert all(res["verdicts"][f"G-UX-17-{p}"] in ("FAIL", "NOT MEASURED") for p in parts)
    assert all(p in res for p in parts)


SCALE_LINE = ("scale_bar um=1000.0 px=200.0 image_long_px=4000 view=1080x2220 turn=0 view_at=0,0 "
              "pill=1.0,2.0,3.0,4.0")


def test_scale_log_reads_the_field_of_view():
    """G-UX-15's regex rebound _SCALE_LOG at import (issue #97), so G-UX-9/11 read view_w / view_h * turn (0 at
    turn 0) as the field of view, or nothing from an older line."""
    m = ux._SCALE_LOG.search(SCALE_LINE)
    assert m and float(m.group(1)) / float(m.group(2)) * float(m.group(3)) == 20000.0
    old = ux._SCALE_LOG.search("scale_bar um=500.0 px=100.0 image_long_px=4032")
    assert old and old.group(3) == "4032"
    g = ux._SCALE_G15_LOG.search(SCALE_LINE)
    assert g and g.group(1, 2, 3) == ("1080", "2220", "0")


def _cell(desc: str, b: tuple[int, int, int, int]) -> ux.Node:
    return ux.Node("android.widget.ImageView", "", desc, "", b, True, False, True)


def test_first_grid_cell_counts_every_capture_kind():
    """first_grid_cell placed the newest cell from photo_ cells only (issue #97), so a stitch_ or sr_ capture there
    gave no cell, or the next one."""
    nodes = [_cell("stitch_a", (0, 100, 300, 400)), _cell("photo_b", (310, 100, 610, 400))]
    assert ux.first_grid_cell(nodes) == (0, 100, 300, 400)
    nodes = [_cell("sr_c", (0, 100, 300, 400)), _cell("photo_d", (310, 100, 610, 400)),
             _cell("photo_e", (620, 100, 920, 400))]
    assert ux.first_grid_cell(nodes) == (0, 100, 300, 400)


def test_g18b_not_measured_run(tmp_path):
    """judge_g18 answers a run without a usable ruler with NOT MEASURED and no part results; judge_g18b then read
    base["entry"] and raised KeyError (issue #97). Every G-UX-18b part is NOT MEASURED, with the reason."""
    (tmp_path / "g18.json").write_text(json.dumps({"not_measured": "no ruler in view"}), encoding="utf-8")
    res = ux.judge_g18b(tmp_path)
    assert res["not_measured"] == "no ruler in view"
    assert res["verdicts"] and set(res["verdicts"].values()) == {"NOT MEASURED"}
    assert "G-UX-18b-entry" in res["verdicts"] and "G-UX-18b-rotation" in res["verdicts"]


def test_upright4_with_an_empty_crop_or_reference_fails_without_raising():
    """judge_g15 raised ZeroDivisionError when the pin-0 reference crop was empty (its box off the screenshot)."""
    full = np.ones((20, 30))
    for crop, ref in ((full, np.zeros((0, 30))), (np.zeros((0, 30)), full), (full, np.zeros((20, 0)))):
        r = ux.upright4(crop, ref, 90)
        assert r["pass"] is False and r["best"] is None and "error" in r
