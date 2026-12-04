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