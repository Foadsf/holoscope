"""G-TWIN-1: the twin model writes the same file names, report keys and default parameters as the app.

The reference reports in tests/data were written by the app on the test phone (debug build of this branch). The
helpers run everywhere; the end-to-end tests need sim3d (`pip install -e <sim3d>`) and are skipped without it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from holoscope.pngio import read_png
from holoscope.twin_app import LIVE_HEADER, live_rows, parabola_peak, png_gray

DATA = Path(__file__).parent / "data"


def phone(action: str) -> dict:
    return json.loads((DATA / f"phone_report_{action}.json").read_text(encoding="utf-8"))


def test_parabola_peak_finds_vertex():
    steps = [6.0 + 0.5 * i for i in range(9)]
    scores = [100.0 - (s - 8.3) ** 2 for s in steps]
    assert parabola_peak(steps, scores) == pytest.approx(8.3, abs=1e-9)


def test_parabola_peak_flat_curve_is_nan():
    assert math.isnan(parabola_peak([1.0, 2.0, 3.0], [100.0, 102.0, 101.0]))


def test_png_gray_round_trip(tmp_path):
    y = (np.arange(48 * 64) % 251).astype(np.uint8).reshape(48, 64)
    p = tmp_path / "g.png"
    p.write_bytes(png_gray(y, 27152.0, {"holoscope": '{"um_per_px": 36.8}'}))
    img, ppm, text = read_png(p)
    assert (img.reshape(48, 64) == y).all() and ppm == 27152.0 and json.loads(text["holoscope"])["um_per_px"] == 36.8


def test_live_rows_follow_csv_layout():
    rows = live_rows(30, 10**12, 33_333_333, 20.0, np.random.default_rng(1))
    assert LIVE_HEADER.count(",") + 1 == len(rows[0]) == 7
    assert all(r[4] == -1 for r in rows)  # no DISPLAY_PRESENT on the modelled phone
    assert all(r[0] < r[1] < r[2] <= r[5] < r[6] for r in rows)


# -- end to end on a sim3d device ------------------------------------------------------------
@pytest.fixture(scope="module")
def reports(tmp_path_factory):
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp

    dev = sim3d_device.Device("SM-N950F", tmp_path_factory.mktemp("twin") / "state", time_scale=50.0)
    app = HoloscopeApp(dev)
    out = {}
    for action, extras in [("probe", {}), ("selftest", {}), ("photo", {}), ("live_bench", {"seconds": 5}),
                           ("calibrate", {"f_px": 1150.0, "width": 1440, "k1": 0.0, "k2": 0.0}),
                           ("calibrate", {"length_mm": 10.0, "x0": 600.0, "y0": 540.0, "x1": 900.0, "y1": 540.0,
                                          "focus_d": 9.0}),
                           ("raw_burst", {})]:
        run_id = "g" + action + ("_len" if "length_mm" in extras else "")
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"action": action, "run_id": run_id, **extras}))
        rep = json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))
        out[run_id[1:]] = (rep, {n: dev.vfs.host(f"{app.files_dir}/{n}") for n in rep["files"].values()})
    return out


@pytest.mark.parametrize("action", ["probe", "selftest", "photo", "live_bench", "calibrate_len"])
def test_report_keys_match_phone(reports, action):
    twin, _ = reports[action]
    ref = phone(action.removesuffix("_len"))
    assert twin["status"] == "ok", twin["warnings"]
    assert twin["sim3d_twin"]["twin"] is True and twin["sim3d_twin"]["counts_as_phone_measurement"] is False
    assert set(twin) - {"sim3d_twin"} == set(ref)
    for block in ("files", "params", "camera", "image", "live", "calibration"):
        if block in ref and isinstance(ref[block], dict) and ref[block]:
            assert set(twin[block]) == set(ref[block]), block
    assert set(twin["timings_ms"]) <= set(ref["timings_ms"])


@pytest.mark.parametrize("action", ["photo", "live_bench"])
def test_default_parameters_match_phone(reports, action):
    twin, ref = reports[action][0]["params"], phone(action)["params"]
    differ = {k for k in ref if k not in ("preview", "seconds", "egl_timestamp_support") and twin[k] != ref[k]}
    assert not differ, {k: (twin[k], ref[k]) for k in differ}


def test_raw_burst_without_raw_fails_like_the_app(reports):
    """The twin's cameras have no RAW stream: the same parameters as a phone burst, and the app's failure."""
    twin, ref = reports["raw_burst"][0], phone("raw_burst")
    assert twin["status"] == "failed" and twin["files"] == {}
    assert twin["params"] == ref["params"]  # defaults, key for key
    warning = twin["warnings"][-1]
    src = (Path(__file__).parents[2] / "android/app/src/main/java/io/github/foadsf/holoscope/MainActivity.java")
    assert '"' + warning + '"' in src.read_text(encoding="utf-8")


def test_file_names_follow_run_id(reports):
    for action, (rep, files) in reports.items():
        if action in ("calibrate", "raw_burst"):
            continue  # the lens-only run and a RAW-less burst write no files
        ref = phone(action.removesuffix("_len"))
        for key, name in rep["files"].items():
            assert name == ref["files"][key].replace(ref["run_id"], rep["run_id"])
            assert Path(files[name]).is_file()


def test_photo_files_are_readable(reports):
    from holoscope.capture import read_capture

    rep, files = reports["photo"]
    img, ppm, text = read_png(files[rep["files"]["png"]])
    cap = read_capture(files[rep["files"]["capture"]])
    assert len(cap.frames) == 1 and (cap.frames[0].image() == img).all()
    assert ppm == pytest.approx(1e6 / rep["image"]["um_per_px"], abs=1)
    assert json.loads(text["holoscope"])["schema"] == "holoscope.image/1"
