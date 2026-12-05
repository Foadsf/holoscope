"""G-CAM judges and the ported bridge pair header."""
from __future__ import annotations

import numpy as np
import pytest

from holoscope import stereo_pair as sp
from holoscope.gates import cam


def test_pair_header_round_trip_and_corruption():
    h = sp.PairHeader(7, 3, 1_000, 1_050, 2_000, 4032, 3024, 4032, 3024, 1296, 972, 1296, 972, 1440, 1080)
    row = np.frombuffer(h.encode() + bytes(100), dtype=np.uint8)
    assert sp.decode_pair_header(row) == h and h.offset_us == 0.05
    bad = bytearray(h.encode())
    bad[20] ^= 1
    assert sp.decode_pair_header(bytes(bad)) is None


def test_split_and_select():
    h = sp.PairHeader(1, 3, 0, 100_000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 3)
    img = np.arange(3 * 8).reshape(3, 8)
    w, t = sp.split_halves(img, h)
    assert w.shape == t.shape == (3, 4) and (w[0] == w[1]).all() and (t == img[:, 4:]).all()
    late = sp.PairHeader(3, 3, 0, 900_000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 3)
    stale = sp.PairHeader(4, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 3)
    sel = sp.select_pairs([h, None, late, stale])
    assert sel.accepted == [0] and sel.no_header == 1 and sel.offset == 1 and sel.stale == 1 and sel.seq_gaps == 1


def test_limiting_resolution_caps_at_nyquist():
    assert cam.limiting_resolution(0.3, 30.0) == pytest.approx(10.0)
    assert cam.limiting_resolution(0.8, 30.0) == pytest.approx(0.5 / 0.03)
    assert cam.limiting_resolution(float("nan"), 30.0) == pytest.approx(0.5 / 0.03)
    assert cam.limiting_resolution(0.3, None) is None


def test_g_cam_2_needs_ten_percent_on_every_common_orientation():
    wide = {"camera": "0", "um_per_px": 30.0, "edges": [{"orientation": "v", "f10_cy_px": 0.30},
                                                        {"orientation": "h", "f10_cy_px": 0.30}]}
    tele = {"camera": "2", "um_per_px": 15.0, "edges": [{"orientation": "v", "f10_cy_px": 0.17},
                                                        {"orientation": "h", "f10_cy_px": 0.17}]}
    r = cam.g_cam_2(wide, tele)
    assert r["ratio"]["v"] == pytest.approx(0.17 * 2 / 0.30) and r["tele_out_resolves"] and r["winner"] == "2"
    tele["edges"][1]["f10_cy_px"] = 0.15        # h: ratio 1.00 < 1.10
    r = cam.g_cam_2(wide, tele)
    assert not r["tele_out_resolves"] and r["winner"] == "0"
    assert not cam.g_cam_2(wide, {"camera": "2", "um_per_px": None, "edges": []})["pass"]


def test_g_cam_1_reports_what_is_missing():
    tele = {"camera": "2", "um_per_px": 15.0, "edges": [{"orientation": "v", "f10_cy_px": 0.2}],
            "focus_sweep": {"focus_d": [0, 1, 2, 3, 4], "measure": [1, 3, 5, 4, 2]}, "in_focus_range": True}
    r = cam.g_cam_1(tele)
    assert r["pass"] and 1.5 < r["focus"]["peak_d"] < 2.5
    tele["in_focus_range"] = None
    assert not cam.g_cam_1(tele)["pass"]


def test_edge_measure_orientation():
    yy, xx = np.mgrid[0:64, 0:64]
    img = np.where(xx > 32 + 0.08 * yy, 200.0, 20.0)
    assert cam.edge_measure(img, (0, 64, 0, 64))["orientation"] == "v"
    assert cam.edge_measure(img.T, (0, 64, 0, 64))["orientation"] == "h"
