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
from holoscope.twin_app import LIVE_HEADER, anti_flicker_ns, live_rows, parabola_peak, png_gray


def test_anti_flicker_matches_the_app():
    # the cases of LogicTest.antiFlicker and antiFlickerSnapsWithinOnePercentBelowAMultiple, value for value
    cases = [((33_000_000, 50), 30_000_000), ((20_000_000, 60), 16_666_666), ((4_000_000, 50), 4_000_000),
             ((33_000_000, 0), 33_000_000), ((19_790_000, 50), 10_000_000), ((19_800_000, 50), 20_000_000),
             ((19_990_000, 50), 20_000_000), ((20_000_000, 50), 20_000_000), ((20_010_000, 50), 20_000_000),
             ((15_000_000, 50), 10_000_000), ((9_900_000, 50), 10_000_000), ((9_890_000, 50), 9_890_000),
             ((39_700_000, 50), 30_000_000), ((19_990_000, 50, 19_990_000), 10_000_000),
             ((19_990_000, 50, 33_333_333), 20_000_000)]
    for args, want in cases:
        assert anti_flicker_ns(*args) == want, args

DATA = Path(__file__).parent / "data"


def phone(action: str) -> dict:
    return json.loads((DATA / f"phone_report_{action}.json").read_text(encoding="utf-8"))


def test_scale_gate_mirrors_the_app():
    # the same cases as LogicTest.scaleGateGivesATierAndNoScaleWithoutAValidFocus
    from holoscope.twin_app import focus_matches
    from holoscope.twin_app import scale_gate as g
    cal, locked, passive = [8.5], 4, 2
    assert g(0.03, False, 6, cal, 10, False)[0] == "UNKNOWN"  # the dark screencap
    assert g(0.0, True, None, cal, 10, False) == ("UNKNOWN", "focus at infinity or unknown")
    assert g(math.nan, True, None, cal, 10, False)[0] == "UNKNOWN"
    for s in (None, 0, 1, 3, 5, 6):
        assert g(8.5, False, s, cal, 10, False) == ("UNKNOWN", "autofocus not locked")
    assert g(0.03, False, locked, cal, 10, False)[1] == "focus 0.03 D is outside the calibrated 8.50\u20138.50 D"
    assert g(8.5, False, locked, cal, 10, False) == ("CALIBRATED", None)
    assert g(8.5, False, passive, cal, 10, False)[0] == "CALIBRATED"
    assert g(8.5, True, None, cal, 10, False) == ("CALIBRATED", None)
    for d, tier in ((8.52, "CALIBRATED"), (8.48, "CALIBRATED"), (8.53, "APPROX"), (8.47, "APPROX"),
                    (9.5, "APPROX"), (9.51, "UNKNOWN"), (7.5, "APPROX"), (7.49, "UNKNOWN")):
        assert g(d, True, None, cal, 10, False)[0] == tier, d
    assert g(7.0, True, None, [6.0, 8.5], 10, False)[0] == "APPROX"
    assert g(6.0, True, None, [6.0, 8.5], 10, False)[0] == "CALIBRATED"
    assert g(0.03, False, locked, [], 10, False)[0] == "APPROX"
    assert g(8.5, True, None, [], 10, True)[0] == "UNKNOWN"
    assert g(11, True, None, [], 10, False)[0] == "UNKNOWN"
    assert focus_matches(8.5, 8.52) and not focus_matches(8.5, 8.53)
    # G-SCALE-3, as LogicTest.storedPoseGoesStaleBeyondHalfADegreeOfTilt
    from holoscope.twin_app import pose_stale
    assert pose_stale(0.49) is None and pose_stale(0.5) is None
    assert pose_stale(0.51) == "pose stale: moved 0.51°" and pose_stale(0.72) == "pose stale: moved 0.72°"
    assert g(8.5, True, None, cal, 10, False, None) == ("CALIBRATED", None)
    stale = pose_stale(0.51)
    assert g(8.5, True, None, cal, 10, False, stale) == ("APPROX", "approximate only: pose stale: moved 0.51°")
    assert g(8.0, True, None, cal, 10, False, stale) == ("APPROX", "approximate only: no calibration at 8.00 D")
    assert g(0.0, True, None, cal, 10, False, stale)[0] == "UNKNOWN"


def test_parabola_peak_finds_vertex():
    steps = [6.0 + 0.5 * i for i in range(9)]
    scores = [100.0 - (s - 8.3) ** 2 for s in steps]
    assert parabola_peak(steps, scores) == pytest.approx(8.3, abs=1e-9)


def test_parabola_peak_flat_curve_is_nan():
    assert math.isnan(parabola_peak([1.0, 2.0, 3.0], [100.0, 102.0, 101.0]))


def test_parabola_peak_at_a_sweep_end_is_no_peak():
    """A best score at either end of the sweep is not a peak; at an end of the lens's range it is flagged."""
    from holoscope.twin_app import at_range_end, fine_range

    steps = [6.0 + 0.5 * i for i in range(9)]
    rising = [1.0 + s for s in steps]
    assert math.isnan(parabola_peak(steps, rising)) and math.isnan(parabola_peak(steps, rising[::-1]))
    assert at_range_end(steps, rising, 6.0, 10.0, 10.0) and not at_range_end(steps, rising[::-1], 6.0, 10.0, 10.0)
    assert fine_range(7.2, 10.0) == pytest.approx((6.45, 7.95)) and fine_range(9.8, 10.0) == pytest.approx((9.05, 10.0))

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
                           # lens and pose, as the phone holds them (its fixture's calibration block has both)
                           ("calibrate", {"f_px": 1150.0, "width": 1440, "k1": 0.0, "k2": 0.0, "nx": 0.0, "ny": 0.0,
                                          "nz": 1.0, "gx": 0.0, "gy": 0.0, "gz": 1.0}),
                           ("calibrate", {"length_mm": 10.0, "x0": 600.0, "y0": 540.0, "x1": 900.0, "y1": 540.0,
                                          "focus_d": 9.0}),
                           ("record", {"frames": 30}), ("led_interleave", {}), ("stitch", {"drive": "crop"})]:
        run_id = "g" + action + ("_len" if "length_mm" in extras else "")
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"action": action, "run_id": run_id, **extras}))
        rep = json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))
        out[run_id[1:]] = (rep, {n: dev.vfs.host(f"{app.files_dir}/{n}") for n in rep["files"].values()})
    return out


def test_probe_measured_table_decides_and_clears(tmp_path):
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp

    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)

    def probe(run_id, **extras):
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"action": "probe", "run_id": run_id, **extras}))
        return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))

    base = probe("m0")
    order = [r["id"] for r in base["camera_ranking"]]
    back = [r["id"] for r in base["camera_ranking"] if r["tier"] == 0]
    assert all(r["source"] == "characteristics" for r in base["camera_ranking"])
    assert base["camera"]["choice"]["source"] == "characteristics" and base["camera"]["choice"]["rank"] == 0
    if len(back) < 2:
        pytest.skip("the twin profile has fewer than two back cameras")
    last = back[-1]
    rep = probe("m1", measured=f"{last}=0.5", measured_evidence="docs/evidence/G-CAM/x")
    assert rep["status"] == "ok", rep["warnings"]
    top = rep["camera_ranking"][0]
    assert (top["id"], top["source"], top["object_pixel_um"], top["evidence"]) == (last, "measured", 0.5,
                                                                                   "docs/evidence/G-CAM/x")
    assert rep["camera"]["choice"] == {"source": "measured", "object_pixel_um": 0.5,
                                       "evidence": "docs/evidence/G-CAM/x", "rank": 0}
    # refused: no evidence path, unknown camera, malformed; the stored table is kept
    for run_id, extras in [("m2", {"measured": f"{last}=0.5"}),
                           ("m3", {"measured": "99=1", "measured_evidence": "e"}),
                           ("m4", {"measured": f"{last}=x", "measured_evidence": "e"})]:
        assert probe(run_id, **extras)["status"] == "failed"
    assert probe("m5")["camera_ranking"][0]["id"] == last
    cleared = probe("m6", measured="clear")
    assert [r["id"] for r in cleared["camera_ranking"]] == order
    assert all(r["source"] == "characteristics" for r in cleared["camera_ranking"])


# Keys the app and the twin added together after some fixtures were recorded on the phone. A fixture that predates the
# key may lack it; a fixture that has it must match exactly. FRESH lists the fixtures recorded with the key, which
# prove the app writes it.
# "report" is the report's top level. "source" (user or automated) came with Stitch mode; the stitch fixture has it, in
# the report and in the image block.
ADDED_SINCE_FIXTURE = {"report": {"source"}, "camera": {"choice"},
                       # CaptureRecord's params since #98 (the twin lacked them); no phone fixture has them yet
                       "params": {"ois", "max_exposure_us", "gyro_offset_ns", "focal_px", "sensor_orientation"},
                       "image": {"pose_stale_reason", "calibration_height", "source"}}
FRESH = {"choice": ("probe", "calibrate"), "pose_stale_reason": ("photo", "calibrate"),
         "calibration_height": ("photo", "calibrate"), "source": ("stitch",)}
# phone_report_photo and phone_report_calibrate were recaptured on 2026-12-05 with the owner's go-ahead (G-SCALE-4,
# docs/evidence/G-SCALE-4/2026-12-05-save-and-tiers/); the calibration was restored byte for byte afterwards.


@pytest.mark.parametrize("action", ["probe", "selftest", "photo", "live_bench", "calibrate_len", "record",
                                    "led_interleave", "stitch"])
def test_report_keys_match_phone(reports, action):
    twin, _ = reports[action]
    ref = phone(action.removesuffix("_len"))
    assert twin["status"] == "ok", twin["warnings"]
    assert twin["sim3d_twin"]["twin"] is True and twin["sim3d_twin"]["counts_as_phone_measurement"] is False
    assert set(twin) - {"sim3d_twin"} - (ADDED_SINCE_FIXTURE["report"] - set(ref)) == set(ref)
    assert twin["source"] == "automated"
    if "record" in ref:
        assert set(twin["record"]) == set(ref["record"])
        if "led" in ref["record"]:
            led_t, led_r = twin["record"]["led"], ref["record"]["led"]
            assert set(led_t) == set(led_r) and set(led_t["tally_during_run"]) == set(led_r["tally_during_run"])
    for block in ("files", "params", "camera", "image", "live", "calibration", "stitch"):
        if block in ref and isinstance(ref[block], dict) and ref[block]:
            lag = ADDED_SINCE_FIXTURE.get(block, set()) - set(ref[block])
            assert set(twin[block]) - lag == set(ref[block]), block
    assert set(twin["timings_ms"]) <= set(ref["timings_ms"])


def test_fresh_fixtures_carry_the_added_keys():
    for key, actions in FRESH.items():
        for block in (b for b, keys in ADDED_SINCE_FIXTURE.items() if key in keys):
            for action in actions:
                ref = phone(action)
                assert key in (ref if block == "report" else ref[block]), (action, block, key)


@pytest.mark.parametrize("action", ["photo", "live_bench"])
def test_default_parameters_match_phone(reports, action):
    twin, ref = reports[action][0]["params"], phone(action)["params"]
    differ = {k for k in ref if k not in ("preview", "seconds", "egl_timestamp_support") and twin[k] != ref[k]}
    assert not differ, {k: (twin[k], ref[k]) for k in differ}


def test_led_interleave_defaults_match_phone(reports):
    # the phone run (ledA1) gave exposure, ISO and tonemap explicitly; frames, period and the switches are defaults
    twin, ref = reports["led_interleave"][0]["params"], phone("led_interleave")["params"]
    for k in ("frames", "period", "imu", "tonemap", "anti_flicker", "torch"):
        assert twin[k] == ref[k], k
    assert reports["record"][0]["params"]["tonemap"] == "default" and reports["record"][0]["params"]["period"] == 0


def test_led_interleave_twin_passes_g_led_1_and_carries_imu(reports):
    """Pipeline check on the twin (never a phone measurement): the judge reads the twin's capture as the phone's."""
    from holoscope.capture import read_capture
    from holoscope.gates import led

    rep, files = reports["led_interleave"]
    cap = read_capture(files[rep["files"]["capture"]])
    assert len(cap.frames) == 200 and (cap.frames[0].image().shape == (480, 640))
    r = led.g_led_1(cap, rep)
    assert r["pass"] and r["requested_lit"] == 50, r
    tally = rep["record"]["led"]["tally_during_run"]
    assert tally["frames"] > 200 and tally["lit_requested"] == tally["fired_on_lit"] and tally["mismatch"] == 0
    assert rep["record"]["sensor_events"] > 0 and rep["record"]["sensor_events"] % 3 == 0
    assert {e.type for e in cap.sensors} == {1, 4, 16}


def test_led_interleave_refused_without_flash(tmp_path):
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp

    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)
    front = next((c for c in dev.camera_ids() if facing_of(dev, c) == "front"), None)
    if front is None:
        pytest.skip("profile has no front camera")
    app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                extras={"action": "led_interleave", "run_id": "lf", "camera": front, "frames": 8}))
    rep = json.loads(dev.vfs.read(f"{app.files_dir}/report_lf.json"))
    assert rep["status"] == "failed" and rep["warnings"][-1].startswith("led interleave refused")
    assert "capture" not in rep["files"]


def facing_of(dev, cam_id):
    from sim3d.twin.camera import CamSpec
    try:
        return CamSpec.from_profile(dev.profile, cam_id).facing
    except KeyError:
        return None


def test_file_names_follow_run_id(reports):
    for action, (rep, files) in reports.items():
        if action == "calibrate":
            continue  # the lens-only run writes no files
        ref = phone(action.removesuffix("_len"))
        for key, name in rep["files"].items():
            assert name == ref["files"][key].replace(ref["run_id"], rep["run_id"])
            assert Path(files[name]).is_file()


def test_image_pose_calibration_sets_the_plane(tmp_path):
    """calibrate with a host-fitted image normal and height (holoscope.calib --pose): later photos at that focus use the
    normal, turned with gravity, and say so; the twin lies level, so the normal comes back unturned."""
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.calib import angle_deg
    from holoscope.twin_app import HoloscopeApp

    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)
    n = [0.02, -0.01, 0.9997]

    def run(run_id: str, **extras):
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"run_id": run_id, **extras}))
        return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))

    bad = run("p0", action="calibrate", nx=n[0], ny=n[1], nz=n[2])
    assert bad["status"] == "failed" and "gravity" in bad["warnings"][-1]
    fd = run("p1a", action="photo", focus_d=9.0)["image"]["focus_diopters"]  # the focus the camera reports
    cal = run("p1", action="calibrate", nx=n[0], ny=n[1], nz=n[2], gx=0.0, gy=0.0, gz=1.0, height_mm=107.4,
              focus_d=fd)
    assert cal["status"] == "ok" and cal["calibration"]["pose"]["normal"] == pytest.approx(n, abs=1e-3)
    img = run("p2", action="photo", focus_d=9.0)["image"]
    assert img["plane_from"] == "image" and img["scale_source"] == "image_calibration"
    assert not img["scale_approximate"] and img["pose_moved_deg"] == pytest.approx(0.0, abs=1e-6)
    assert angle_deg(img["plane_model"]["down"], n) < 1e-6 and img["plane_model"]["height_mm"] == 107.4
    # no height here but within the margin: APPROX, which a photo records as a tier with no number (G-SCALE-0)
    near = run("p3", action="photo", focus_d=8.5)["image"]
    assert near["plane_from"] == "image" and near["scale_source"] == "approx_thin_lens" and near["scale_approximate"]
    assert near["um_per_px"] is None and near["plane_model"]["height_mm"] is None and near["scale_unknown_reason"]
    # G-SCALE-0: farther than the thin-lens margin from the calibrated setting, no scale is recorded at all
    far = run("p4", action="photo", focus_d=7.0)["image"]
    assert far["scale_source"] == "none" and far["um_per_px"] is None and far["plane_model"]["height_mm"] is None
    assert "outside the calibrated" in far["scale_unknown_reason"]
    assert img["pose_stale_reason"] is None
    # G-SCALE-3: the same pose fitted with gravity 0.49 degrees away from the twin's level gravity still applies ...
    a = math.radians(0.49)
    run("p5", action="calibrate", nx=n[0], ny=n[1], nz=n[2], gx=math.sin(a), gy=0.0, gz=math.cos(a), height_mm=107.4,
        focus_d=fd)
    fresh = run("p6", action="photo", focus_d=9.0)["image"]
    assert fresh["plane_from"] == "image" and fresh["scale_source"] == "image_calibration"
    assert fresh["pose_moved_deg"] == pytest.approx(0.49, abs=1e-6) and fresh["pose_stale_reason"] is None
    # ... and at 0.51 degrees it is stale: gravity-normal plane, the reason, APPROX with no number
    b = math.radians(0.51)
    run("p7", action="calibrate", nx=n[0], ny=n[1], nz=n[2], gx=math.sin(b), gy=0.0, gz=math.cos(b), height_mm=107.4,
        focus_d=fd)
    stale = run("p8", action="photo", focus_d=9.0)["image"]
    assert stale["plane_from"] == "gravity" and stale["pose_stale_reason"] == "pose stale: moved 0.51°"
    assert stale["scale_source"] == "approx_thin_lens" and stale["scale_approximate"] and stale["um_per_px"] is None
    assert stale["scale_unknown_reason"] == "approximate only: pose stale: moved 0.51°"
    assert angle_deg(stale["plane_model"]["down"], stale["gravity_down"]) < 1e-9


def test_in_app_calibration_from_drags(tmp_path):
    """G-SCALE-4 on the twin: drags made consistent with the twin's own plane model are accepted at the thin-lens
    distance; one length 5 % wrong is refused; a dry run writes nothing; a saved one gives CALIBRATED at its focus and
    goes stale when gravity turns 0.51 degrees."""
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp

    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)

    def run(run_id: str, **extras):
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"run_id": run_id, **extras}))
        return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))

    ends = [(0.2, 0.5, 0.6, 0.5), (0.3, 0.3, 0.3, 0.8), (0.25, 0.25, 0.7, 0.7)]

    def segs(lengths):
        return ";".join(",".join(f"{x}" for x in (*e, L)) for e, L in zip(ends, lengths))
    probe = run("c0", action="calibrate", focus_d=9.0, segments=segs([30, 40, 45]), dry_run="true")["in_app"]
    unit_mm = [L / h for L, h in zip([30, 40, 45], probe["heights_mm"])]
    thin = probe["thin_height_mm"]
    good = [u * thin for u in unit_mm]
    ok = run("c1", action="calibrate", focus_d=9.0, segments=segs(good), dry_run="true")
    assert ok["status"] == "ok" and ok["in_app"]["accepted"] and not ok["in_app"]["saved"]
    assert ok["in_app"]["height_mm"] == pytest.approx(thin, rel=1e-9) and "heights" not in ok["calibration"]
    assert min(ok["in_app"]["segment_px"]) >= 300
    wrong = run("c2", action="calibrate", focus_d=9.0, segments=segs([good[0], good[1] * 1.05, good[2]]),
                dry_run="true")
    assert wrong["status"] == "failed" and not wrong["in_app"]["accepted"]
    assert wrong["in_app"]["reason"].startswith("the drags disagree by")
    auto = run("c3", action="calibrate", segments=segs(good), dry_run="true")
    assert auto["in_app"]["reason"] == "needs a manual focus (autofocus is on)"
    saved = run("c4", action="calibrate", focus_d=9.0, segments=segs(good))
    assert saved["status"] == "ok" and saved["in_app"]["saved"]
    h = saved["calibration"]["heights"][-1]
    assert h["source"] == "in_app" and h["gravity_ref"] == pytest.approx(saved["in_app"]["gravity_ref"])
    img = run("c5", action="photo", focus_d=9.0)["image"]
    assert img["scale_source"] == "ruler_calibration" and img["um_per_px"] is not None
    assert img["pose_stale_reason"] is None and img["plane_model"]["height_mm"] == pytest.approx(thin)
    near = run("c6", action="photo", focus_d=8.5)["image"]
    assert near["scale_approximate"] and near["um_per_px"] is None
    # G-SCALE-4's plane-model clause: the height records the plane it was measured on, and photos the height used
    assert saved["in_app"]["plane_from"] == "gravity" and h["plane_from"] == "gravity"
    assert img["calibration_height"] == {"run_id": "c4", "focus_d": h["focus_d"], "plane_from": "gravity",
                                         "spread": h["spread"]}
    # an image pose stored since, fitted 16 degrees of gravity away (stale), does not demote the "gravity" height
    run("c8", action="calibrate", nx=0.278, ny=0.0135, nz=0.960, gx=0.273, gy=0.0416, gz=0.961)
    kept = run("c9", action="photo", focus_d=9.0)["image"]
    assert kept["plane_from"] == "gravity" and kept["pose_stale_reason"] is None and kept["um_per_px"] is not None
    # an "image" height with that stale pose: APPROX with the pose's reason
    hs = app.calibration[saved["calibration"]["camera"]]["heights"]
    hs[-1]["plane_from"] = "image"
    as_image = run("c10", action="photo", focus_d=9.0)["image"]
    assert as_image["scale_unknown_reason"].startswith("approximate only: pose stale: moved 16.")
    # the spread bound on the gravity plane: 0.5 % passes, 0.51 % does not
    hs[-1]["plane_from"] = "gravity"
    hs[-1]["spread"] = 0.005
    assert run("c11", action="photo", focus_d=9.0)["image"]["um_per_px"] is not None
    hs[-1]["spread"] = 0.0051
    over = run("c12", action="photo", focus_d=9.0)["image"]
    assert over["scale_unknown_reason"] == "approximate only: calibration spread 0.51 % over 0.5 % on the gravity plane"
    hs[-1]["spread"] = h["spread"]
    b = math.radians(0.51)  # the phone tilts 0.51 degrees after the calibration
    level = app.gravity

    def tilted():
        g = level()
        return {**g, "accel_device": [9.80665 * math.sin(b), 0.0, 9.80665 * math.cos(b)]}
    app.gravity = tilted  # type: ignore[method-assign]
    stale = run("c7", action="photo", focus_d=9.0)["image"]
    assert stale["pose_stale_reason"] == "pose stale: moved 0.51°" and stale["um_per_px"] is None
    assert stale["scale_unknown_reason"] == "approximate only: pose stale: moved 0.51°"


def test_photo_files_are_readable(reports):
    from holoscope.capture import read_capture

    rep, files = reports["photo"]
    img, ppm, text = read_png(files[rep["files"]["png"]])
    cap = read_capture(files[rep["files"]["capture"]])
    assert len(cap.frames) == 1 and (cap.frames[0].image() == img).all()
    um = rep["image"]["um_per_px"]
    # the PNG's physical size claims exactly the recorded scale, and none when no scale is recorded (G-SCALE-0)
    if um is None:
        assert not ppm  # read_png gives None for a zero pHYs: no physical size
    else:
        assert ppm == pytest.approx(1e6 / um, abs=1)
    assert json.loads(text["holoscope"])["schema"] == "holoscope.image/1"


def test_stitch_joins_a_crop_driven_grid(tmp_path):
    """Stitch mode on the twin, driven by the crop: nine halved crops in a spiral, joined into stitch_RUN.png with the
    report blocks of the app; armed, it only sets the next shutter press; by hand it refuses (the twin has no hand)."""
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp, stitch_spiral

    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)

    def run(run_id: str, **extras):
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"run_id": run_id, "action": "stitch", **extras}))
        return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))

    assert stitch_spiral(3, 3)[0] == (0, 0) and len(set(stitch_spiral(3, 3))) == 9
    armed = run("s0", arm="true", drive="crop")
    assert armed["status"] == "ok" and armed["params"] == {"arm": True, "drive": "crop"} and not armed["files"]
    rep = run("s1", drive="crop")
    assert rep["status"] == "ok", rep["warnings"]
    st = rep["stitch"]
    assert len(st["tiles"]) == 9 and st["pairs_used"] == 20 and st["pairs_rejected"] == 0
    tw, th = st["tile_width"], st["tile_height"]
    assert st["width"] == pytest.approx(tw * (1 + 2 * 0.7), abs=4) and st["height"] == pytest.approx(th * 2.4, abs=4)
    png = dev.vfs.host(f"{app.files_dir}/{rep['files']['png']}")
    img, _, text = read_png(png)
    meta = json.loads(text["holoscope"])
    assert img.shape[:2] == (st["height"], st["width"])
    assert meta["mode"] == "stitch" and meta["tiles"] == 9 and meta["um_per_px"] is None
    assert {"capture_ms", "join_ms", "result_ms"} <= set(rep["timings_ms"])
    assert run("s2")["status"] == "failed"


def test_parabola_peak_matches_focus_search_edge_cases():
    """Issue #98: FocusSearch.peak accepts a zero score elsewhere in the sweep, returns the middle step when the steps
    repeat, and clamps the vertex to the neighbours whichever way the sweep runs."""
    assert parabola_peak([1.0, 2.0, 3.0], [0.0, 10.0, 2.0]) == pytest.approx(2 + 1 / 18)
    assert parabola_peak([2.0, 2.0, 3.0], [1.0, 10.0, 2.0]) == 2.0
    descending = parabola_peak([3.0, 2.0, 1.0], [2.0, 10.0, 5.0])
    assert 1.0 <= descending <= 3.0 and descending == pytest.approx(2 - 3 / 26)
    assert math.isnan(parabola_peak([1.0, 2.0, 3.0], [0.0, 0.0, 0.0]))


def _twin(tmp_path):
    sim3d_device = pytest.importorskip("sim3d.twin.device", reason="sim3d not installed")
    from holoscope.twin_app import HoloscopeApp
    dev = sim3d_device.Device("SM-N950F", tmp_path / "state", time_scale=50.0)
    app = HoloscopeApp(dev)

    def run(action, **extras):
        run_id = "t" + action
        app.run(sim3d_device.Intent(component="io.github.foadsf.holoscope/.MainActivity",
                                    extras={"action": action, "run_id": run_id, **extras}))
        return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))
    return run


def test_twin_follows_the_app_on_search_pacing_record_and_stitch(tmp_path):
    """Issue #98: a photo after a focus search holds the focus (FLAG_FOCUS_HELD, as CameraController.focusSearch takes
    the focus off autofocus); focus_search with no peak fails with the app's warning; live_bench takes pacing;
    record writes CaptureRecord's params; a stitch crop past the frame is clamped as cropRegion does."""
    run = _twin(tmp_path)
    photo = run("photo", focus_search="true")
    assert photo["status"] == "ok" and photo["focus_search"]["peak_diopters"] is not None
    assert photo["image"]["flags"] & 4 and photo["params"]["af_auto"] is True  # the param is the request
    fs = run("focus_search", n=2)
    assert fs["status"] == "failed"
    assert "no focus peak between lo and hi (too little texture, or out of range)" in fs["warnings"]
    assert run("live_bench", seconds=2, pacing="true")["params"]["pacing"] is True
    rec = run("record", frames=5)["params"]
    assert {"ois", "max_exposure_us", "gyro_offset_ns", "focal_px", "sensor_orientation"} <= set(rec)
    assert rec["ois"] is False and rec["max_exposure_us"] == -1 and rec["sensor_orientation"] == 90
    st = run("stitch", drive="crop", zoom=1.5, cols=4, rows=4)
    assert st["status"] == "ok", st["warnings"]
