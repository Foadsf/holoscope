"""The G-RAW / G-HDR judges on synthetic runs written the way the app writes them, with negative controls."""
from __future__ import annotations

import copy
import json

import numpy as np
import pytest

from holoscope import dng, rawmerge as rm
from holoscope.gates import raw as gr

W, H, WHITE, BLACK = 128, 96, 1023, 64.0


def flat(rng, level, gain=1.0):
    m = np.full((H, W), level * gain)
    r = np.floor(BLACK + m + np.sqrt(0.5 * m + 4) * rng.standard_normal((H, W)) + 0.5)
    return np.clip(r, 0, WHITE).astype(np.uint16)


def write_run(d, run, frames_px, exps, groups, refs, nm):
    rep = {"status": "ok", "params": {"focus_d": 0.0}, "raw": {
        "size": [W, H], "full_size": [W, H], "cfa": 1, "white_level": WHITE, "min_frame_duration_ns": 33_333_333,
        "orientation": 6, "frames": [], "timestamp_steps_ns": []}, "merge": []}
    meta = dng.DngMeta(width=W, height=H, cfa=1, black=(BLACK,) * 4, white=WHITE, orientation=6,
                       as_shot_neutral=(0.5, 1.0, 0.6), iso=100)
    for i, (px, e) in enumerate(zip(frames_px, exps)):
        name = f"raw_{run}_{i:02d}.dng"
        m = copy.copy(meta)
        m.exposure_s = e / 1e9
        dng.write(d / name, px, m)
        rep["raw"]["frames"].append({"index": i, "t_ns": 1000 + i * 33_400_000, "exposure_ns": e,
                                     "requested_exposure_ns": e, "iso": 100, "requested_iso": 100,
                                     "black": [BLACK] * 4, "dng": name})
        if i:
            rep["raw"]["timestamp_steps_ns"].append(33_400_000)
    for g, (idx, ref) in enumerate(zip(groups, refs)):
        fr = [rm.RawFrame(frames_px[k], (BLACK,) * 4, exps[k] / 1e9, 100) for k in idx]
        out, clip, _ = rm.merge_raw(fr, WHITE, nm, rm.MergeParams(ref=ref))
        gmin = min(exps[k] for k in idx) / exps[idx[ref]]
        clip_level = (WHITE - BLACK) / gmin
        offset, scale = 256.0, min(16.0, (65535 - 256) / clip_level)
        px = np.clip(np.floor(out * scale + offset + 0.5), 0, 65535).astype(np.uint16)
        name = f"merged_{run}_g{g}.dng"
        m = copy.copy(meta)
        m.black, m.white = (offset,) * 4, min(65535.0, np.floor(clip_level * scale + offset + 0.5))
        dng.write(d / name, px, m)
        rep["merge"].append({"group": g, "frames": list(idx), "ref": idx[ref], "dng": name, "scale": scale,
                             "offset": offset, "clip_level": clip_level})
    (d / f"report_{run}.json").write_text(json.dumps(rep))
    return rep


def test_raw1_pass_and_negative(tmp_path):
    rng = np.random.default_rng(1)
    rep = write_run(tmp_path, "r1", [flat(rng, 300) for _ in range(8)], [10_000_000] * 8, [], [],
                    rm.NoiseModel(0.005, 4e-4, 0))
    assert gr.g_raw_1(rep)["pass"]
    bad = copy.deepcopy(rep)
    bad["raw"]["timestamp_steps_ns"][3] = 66_800_000  # a dropped frame
    assert not gr.g_raw_1(bad)["pass"]
    bad = copy.deepcopy(rep)
    bad["raw"]["frames"][2]["exposure_ns"] = 9_000_000
    assert not gr.g_raw_1(bad)["pass"]


def test_raw2_libraw(tmp_path):
    pytest.importorskip("rawpy")
    rng = np.random.default_rng(2)
    rep = write_run(tmp_path, "r2", [flat(rng, 300) for _ in range(2)], [10_000_000] * 2, [], [],
                    rm.NoiseModel(0.005, 4e-4, 0))
    res = gr.g_raw_2(tmp_path, rep)
    assert res["pass"], res
    rep["raw"]["cfa"] = 0  # negative control: the report says RGGB, the file says GRBG
    assert not gr.g_raw_2(tmp_path, rep)["pass"]


def test_raw3_merge_gain(tmp_path):
    rng = np.random.default_rng(3)
    px = [flat(rng, 400) for _ in range(16)]
    nm = rm.NoiseModel(0.005, 4e-4, 0)
    rep = write_run(tmp_path, "r3", px, [10_000_000] * 16, [list(range(8)), list(range(8, 16))], [0, 0], nm)
    res = gr.g_raw_3(tmp_path, rep)
    assert res["pass"], res
    assert res["snr_gain"] == pytest.approx(np.sqrt(8), rel=0.1)
    # negative control: "merges" that are single frames have no gain
    rep2 = write_run(tmp_path, "r3n", px, [10_000_000] * 16, [[0], [8]], [0, 0], nm)
    assert not gr.g_raw_3(tmp_path, rep2)["pass"]


def test_hdr_gain(tmp_path):
    rng = np.random.default_rng(4)
    yy, xx = np.mgrid[0:H, 0:W]
    scene = 2.0 * np.exp(xx / W * np.log(4000))  # 2 .. 8000 DN at the middle exposure: glare and shadow
    exps = [2_500_000, 10_000_000, 40_000_000] * 2
    px = []
    for e in exps:
        m = scene * e / 10_000_000
        r = np.floor(BLACK + m + np.sqrt(0.5 * m + 4) * rng.standard_normal((H, W)) + 0.5)
        px.append(np.clip(r, 0, WHITE).astype(np.uint16))
    nm = rm.NoiseModel(0.005, 4e-4, 0)
    rep = write_run(tmp_path, "h", px, exps, [[0, 1, 2], [3, 4, 5]], [1, 1], nm)
    res = gr.g_hdr_1(tmp_path, rep)
    assert res["pass"], res
    assert res["clipped_where_an_input_was_not"] == 0
    # negative control: a "bracket" of three equal exposures gains no range
    rep2 = write_run(tmp_path, "hn", [px[1]] * 3 + [px[4]] * 3, [10_000_000] * 6, [[0, 1, 2], [3, 4, 5]], [1, 1], nm)
    assert not gr.g_hdr_1(tmp_path, rep2)["pass"]


def test_g_time_4_bounds():
    from holoscope.gates.raw import g_time_4

    def rep(cap, res, n=8):
        return {"run_id": "t", "timings_ms": {"shutter_to_last_frame_ms": cap, "shutter_to_saved_ms": res},
                "raw": {"frames": [{}] * n, "size": [4032, 3024], "full_size": [4032, 3024]}, "params": {"dng": True}}
    assert g_time_4([rep(500, 5000), rep(300, 1400)])["pass"]
    assert not g_time_4([rep(300, 1400), rep(501, 1400)])["pass"]
    assert not g_time_4([rep(300, 5001)])["pass"]
    assert not g_time_4([rep(300, 1400, n=7)])["pass"]
    assert not g_time_4([])["pass"]