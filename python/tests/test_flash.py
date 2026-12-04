"""LED interleave analysis (flash.py) and the G-LED judges on synthetic captures, with negative controls."""
from __future__ import annotations

import json

import numpy as np

from holoscope import flash
from holoscope.capture import FLAG_LIT_REQUESTED, FLAG_TORCH, PIX_Y8, CaptureWriter, FrameHeader, read_capture
from holoscope.gates import led

W, H = 64, 48


def write(path, n=200, period=4, ambient=60.0, led_gain=40.0, flicker=0.0, drop_flag_at=(), exp_ns=10_000_000,
          beam_edge=False, seed=0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W]
    scene = ambient * (0.8 + 0.4 * (xx / W))
    beam = np.ones((H, W)) if not beam_edge else (xx < W * 0.7).astype(float)
    session = json.dumps({"controls": {"flash": {"period": period}}})
    w = CaptureWriter(path, "test", json.dumps({"cameras": {}}), session, 0, {"run_id": "t"})
    for k in range(n):
        lit = period > 0 and k % period == 0
        img = scene * (1 + flicker * np.sin(2 * np.pi * 100 * k / 30.0))
        if lit:
            img = img + led_gain * beam
        if k > 0 and period > 0 and (k - 1) % period == 0:   # spill: the LED still lights the top rows
            img = img.copy()
            img[: H // 8] += led_gain * beam[: H // 8]
        img = np.clip(img + rng.normal(0, 1.0, img.shape), 0, 255).astype(np.uint8)
        flags = (FLAG_LIT_REQUESTED if lit else 0) | (FLAG_TORCH if lit and k not in drop_flag_at else 0)
        h = FrameHeader(t_sensor_ns=k * 33_333_333, exposure_ns=exp_ns, rolling_shutter_skew_ns=30_000_000,
                        width=W, height=H, row_stride=W, pixel_format=PIX_Y8, flags=flags, payload_bytes=W * H)
        w.write_frame("0", h, img.tobytes(), k)
    w.close("{}", 0)
    return read_capture(path)


def test_alternation_and_g_led_1(tmp_path):
    cap = write(tmp_path / "a.mcap")
    r = led.g_led_1(cap, {"status": "ok"})
    assert r["pass"], r
    assert r["requested_lit"] == 50 and r["agree"] == 200
    # negative control: the HAL drops the LED on 5 of 50 lit frames' results (flag) -> 97.5 % < 99 %
    cap2 = write(tmp_path / "b.mcap", drop_flag_at=tuple(range(0, 20, 4)))
    assert not led.g_led_1(cap2, {"status": "ok"})["pass"]


def test_g_led_2_null_method_and_unlit_region(tmp_path):
    cap = write(tmp_path / "a.mcap")
    r = led.g_led_2(cap)
    assert r["method"] == "null_frames" and r["pass"], r
    cap2 = write(tmp_path / "b.mcap", beam_edge=True)
    r2 = led.g_led_2(cap2)
    assert r2["method"] == "unlit_region" and r2["pass"], r2
    # negative control: ambient that changes between frames (strong flicker) leaks into lit - unlit
    cap3 = write(tmp_path / "c.mcap", flicker=0.2)
    assert not led.g_led_2(cap3)["pass"]


def test_g_led_2b(tmp_path):
    # steady ambient (about 1.5 x the LED there): PASS; the LED spilling everywhere does not count as residual
    r = led.g_led_2b(write(tmp_path / "a.mcap"))
    assert r["verdict"] == "PASS" and r["ambient_rel_median"] > 0.02 and r["null_frames"] >= 40, r
    # negative control: ambient that changes between frames leaks into the subtraction -> FAIL
    r = led.g_led_2b(write(tmp_path / "b.mcap", flicker=0.2))
    assert r["verdict"] == "FAIL", r
    # dark scene: the ambient to remove is below the limit, so the test cannot fail -> UNMEASURED, never PASS
    r = led.g_led_2b(write(tmp_path / "c.mcap", ambient=0.3, flicker=0.2))
    assert r["verdict"] == "UNMEASURED" and not r["pass"], r


def test_g_led_3_flicker(tmp_path):
    steady = write(tmp_path / "s.mcap", n=100, period=0)
    flick = write(tmp_path / "f.mcap", n=100, period=0, flicker=0.05, exp_ns=3_333_333)
    r = led.g_led_3(steady, flick)
    assert r["pass"], r
    assert not led.g_led_3(flick, steady)["pass"]


def test_flashplan_twin():
    assert flash.period(0) == 3 and flash.period(99) == 8 and flash.period(4) == 4
    assert flash.request_flash_mode(0) == flash.FLASH_MODE_TORCH and flash.request_flash_mode(1) == 0
    assert flash.frame_flags(2, 2) == 3 and flash.frame_flags(3, 0) == 2 and flash.frame_flags(3, None) == 2


def test_g_led_4_not_applicable():
    assert led.g_led_4({"cameras": {"0": {"torch_strength_levels": 1}}})["applicable"] is False
