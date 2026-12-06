"""The focus window (issue #113 part 1): the twin clamps and places the box as CameraController does
(android/app/src/test/.../FocusWindowTest.java holds the same table) and scores only inside it."""
from __future__ import annotations

import json

import numpy as np
import pytest

from holoscope.twin_app import DEFAULT_FOCUS_REGION, clamp_region, focus_box, modified_laplacian_score


@pytest.mark.parametrize("given, want", [
    ((0.5, 0.5, 0.25), (0.5, 0.5, 0.25)),
    ((0.05, 0.95, 0.2), (0.1, 0.9, 0.2)),
    ((0.3, 0.6, 0.01), (0.3, 0.6, 0.05)),
    ((0.0, 1.0, 3.0), (0.5, 0.5, 1.0)),
])
def test_clamp_matches_the_app(given, want):
    assert clamp_region(*given) == pytest.approx(want, abs=1e-6)


@pytest.mark.parametrize("region, box", [
    ((0.5, 0.5, 0.25), (240, 180, 400, 300)),
    ((0.1, 0.9, 0.2), (0, 384, 128, 480)),
    ((0.3, 0.6, 0.05), (176, 276, 208, 300)),
    ((0.5, 0.5, 1.0), (0, 0, 640, 480)),
])
def test_box_matches_the_app(region, box):
    assert focus_box(*region, 640, 480) == box


def test_default_is_the_apps_centre_box():
    assert DEFAULT_FOCUS_REGION == (0.5, 0.5, 0.25)


def test_score_covers_only_the_window():
    y = np.full((480, 640), 128, np.uint8)
    yy, xx = np.mgrid[0:96, 0:128]
    y[384:480, 0:128] = np.where((xx + yy) % 2 == 0, 40, 220).astype(np.uint8)  # texture in the window only
    assert modified_laplacian_score(y, (0.1, 0.9, 0.2)) > 100.0
    assert modified_laplacian_score(y) == 0.0  # the centre box is flat
    assert modified_laplacian_score(y, (0.5, 0.5, 0.25)) == 0.0


def test_score_matches_the_native_definition():
    # core/src/focus.cpp: the mean, over the box, of |2c - l - r| + |2c - u - d| with edges replicated
    rng = np.random.default_rng(1)
    y = rng.integers(0, 256, (48, 64), dtype=np.uint8)
    a = np.pad(y.astype(np.int64), 1, mode="edge")
    c = a[1:-1, 1:-1]
    ml = np.abs(2 * c - a[1:-1, :-2] - a[1:-1, 2:]) + np.abs(2 * c - a[:-2, 1:-1] - a[2:, 1:-1])
    x0, y0, x1, y1 = focus_box(0.1, 0.9, 0.2, 64, 48)
    assert (x0, y0) == (0, 38)  # the box touches the frame's edges, where neighbours are replicated
    assert modified_laplacian_score(y, (0.1, 0.9, 0.2)) == pytest.approx(ml[y0:y1, x0:x1].mean())


def test_focus_search_takes_the_window(tmp_path):
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp
    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)

    def run(run_id, **extras):
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"action": "focus_search", "run_id": run_id, **extras}))
        return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))

    p = run("w1", roi_x=0.0, roi_y=0.3, roi_size=0.2)["params"]
    assert (p["roi_x"], p["roi_y"], p["roi_size"]) == pytest.approx((0.1, 0.3, 0.2))
    p = run("w2")["params"]  # no window: back to the centre box, as the app's intent run does
    assert (p["roi_x"], p["roi_y"], p["roi_size"]) == pytest.approx((0.5, 0.5, 0.25))
