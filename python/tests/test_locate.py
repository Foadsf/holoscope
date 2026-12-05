"""Locating a ruler in a photo with nothing about the bench assumed (holoscope.calib.locate_rulers), and the drags
G-UX-18 plans on it (plan_drags, g18_ruler_problems)."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from holoscope.calib import locate_rulers, plan_drags
from holoscope.gates.ux import g18_ruler_problems
from holoscope.pngio import read_png

DATA = Path(__file__).parent / "data"


def test_card_ruler_in_a_phone_photo_matches_the_hand_fit():
    """A crop of the G-SCALE-4 dry runs' photo (photo_gs4p, rows 1040-1359, columns 1440-3199): the card's 0-50 mm
    scale in 0.5 mm ticks, with an inch scale under it. The scale lead fitted this ruler by hand (99 ticks, pitch about
    15.2 px, 1-D projective rms 0.37 px; docs/evidence/G-SCALE-4/2026-12-05-dry-runs); the locator gets there alone,
    from the photo's prior scale (8.62 D, f 3396 px)."""
    gray = np.asarray(read_png(DATA / "ruler_card_gs4p_crop.png")[0], dtype=float).squeeze()  # numpy-only reader
    found = locate_rulers(gray, 1000.0 / 8.622 / 3396.36)
    assert found, "no ruler"
    r = found[0]
    assert r["pitch_mm"] == 0.5
    assert 97 <= r["ticks"] <= 101
    assert abs(r["pitch_px"] - 15.2) < 0.3
    assert r["fit"]["rms_px"] < 0.6
    # the hand fit's baseline runs at -0.0793 px/px (-4.53 deg); the band runs along it
    assert abs(r["angle_deg"] - math.degrees(math.atan(-0.0793))) < 0.6


def synthetic(ruler: bool, seed: int = 3, drop: float = 0.0) -> tuple[np.ndarray, float]:
    """A 1600 x 1200 frame with wood-like texture; with ``ruler``, 91 ticks of 0.5 mm at 15 px (every tenth longer)
    along a line at 7 deg, all inside the frame, less a share ``drop`` of them at random. Returns the image and a prior
    scale 8 % off the truth."""
    rng = np.random.default_rng(seed)
    h, w = 1200, 1600
    y, x = np.mgrid[0:h, 0:w].astype(float)
    img = 150 + 25 * np.sin(2 * np.pi * (0.8 * x + 0.6 * y) / 55.0 + 3 * np.sin(y / 140.0)) + rng.normal(0, 6, (h, w))
    if ruler:
        ang = math.radians(7.0)
        a, n = np.array([math.cos(ang), math.sin(ang)]), np.array([-math.sin(ang), math.cos(ang)])
        p0 = np.array([150.0, 500.0])
        img[(np.abs((np.stack([x, y], -1) - p0) @ n - 20) < 60)] = 215.0  # the ruler's light face
        rel = np.stack([x, y], -1) - p0
        s, d = rel @ a, rel @ n
        keep = rng.random(91) >= drop
        for i in np.flatnonzero(keep):
            length = 40.0 if i % 10 == 0 else 25.0 if i % 2 == 0 else 15.0
            img -= 130.0 * np.exp(-0.5 * ((s - 15.0 * i) / 1.3) ** 2) * ((d >= 0) & (d <= length))
        img += rng.normal(0, 3, (h, w))
    return img, 0.5 / 15.0 * 1.08


def test_synthetic_tilted_ruler_on_texture():
    img, mpp = synthetic(True)
    found = locate_rulers(img, mpp)
    assert found
    r = found[0]
    assert r["pitch_mm"] == 0.5 and r["ticks"] >= 89
    assert abs(r["angle_deg"] - 7.0) < 0.3
    assert r["fit"]["rms_px"] < 0.3
    plan = plan_drags(r, img.shape[1], img.shape[0], 1440)
    assert g18_ruler_problems(r, plan) == []


def test_texture_alone_gives_no_ruler():
    img, mpp = synthetic(False)
    assert locate_rulers(img, mpp) == []


def test_a_ruler_missing_ticks_is_found_but_refused():
    """Negative control that reaches g18_ruler_problems: a quarter of the ticks gone. The locator still finds the ruler
    (it numbers the ticks across the gaps), and the tick share refuses it."""
    img, mpp = synthetic(True, drop=0.25)
    found = locate_rulers(img, mpp)
    assert found
    for r in found:
        plan = plan_drags(r, img.shape[1], img.shape[0], 1440)
        why = g18_ruler_problems(r, plan)
        assert any("the span implies" in w for w in why), why

def test_plan_lengths_follow_the_fixed_rules():
    """A straight ruler of 0.5 mm ticks, 15 px apart, 49.5 mm long, well inside the frame: S = 49.5 - 2 = 47.5 mm,
    L3 = floor(0.9 S) = 42, L2 = round(8/9 L3) = 37, L1 = round(7/9 L3) = 33, the wrong length 37 + 2 = 39."""
    from holoscope.calib import Ruler

    pts = np.stack([1000.0 + 15.0 * np.arange(100), np.full(100, 1500.0)], 1)
    found = {"ruler": Ruler(pts, np.arange(100.0), 0.5), "pitch_mm": 0.5, "span_mm": 49.5,
             "fit": {"a": 15.0, "b": 0.0, "q": 0.0, "rms_px": 0.0}}
    plan = plan_drags(found, 4032, 3024, 1440)
    assert plan["lengths_mm"] == [33, 37, 42]
    assert plan["wrong_mm"] == 39
    assert plan["usable_span_mm"] == 49.5
    x0 = (1000.0 + 2 * 15.0 + 0.5) / 4032  # 1 mm in from the first tick
    assert abs(plan["start"][0] - x0) < 1e-9
    assert abs(plan["ends"][2][0] - (x0 + 84 * 15.0 / 4032)) < 1e-9  # 42 mm = 84 ticks
    assert abs(plan["preview_px"][0] - 66 * 15.0 * 1440 / 4032) < 1e-6
    assert plan["short_preview_px"] < 300  # the size hint's short drag is under the engine's floor
