"""Regression tests for the PY-1..PY-28 bug hunt (2026-12-10): one test per bug.

Each test first reproduces the reported failure mode (malformed input, degenerate
value, short buffer) and asserts the fixed behaviour: a clear ValueError / domain
error, a finite result, or the corrected verdict. The native library is not built
here, so the ctypes-boundary bugs are exercised with a monkeypatched fake lib.
"""
from __future__ import annotations

import ctypes as C
import json
import math
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from holoscope import calib, capture as cap, dng, flash, mcapio, measure, pngio, rawmerge as rm, sharpen as S
from holoscope.calib import Ruler
from holoscope.capture import Capture, Frame, FrameHeader, PIX_Y8
from holoscope.gates import cam as gcam, led as gled, scale2, shake as gshake, ux
from holoscope.gates.scale import judge_rulers
from holoscope.measure import PlaneModel
from holoscope.nn import hsnn, pipeline, raw3, res2, simraw
from holoscope.topo import dff, rough
from holoscope.topo.led import gloss_map
from holoscope.topo.light import paper_floor


def _png_bytes(w: int = 2, h: int = 2, text: dict[str, str] | None = None) -> bytes:
    """A minimal RGB PNG (filter 0) with optional tEXt chunks."""
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

    raw = b"".join(b"\x00" + bytes([10, 20, 30] * w) for _ in range(h))
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    for k, v in (text or {}).items():
        out += chunk(b"tEXt", k.encode("latin-1") + b"\0" + v.encode("latin-1"))
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


# PY-1: malformed DNG raises ValueError, not struct.error / KeyError
def test_py01_truncated_dng_is_value_error():
    with pytest.raises(ValueError):
        dng.read(b"II*\0\x08\x00\x00\x00\x01\x00")
    px = np.zeros((4, 4), np.uint16)
    b = bytearray(dng.encode(px, dng.DngMeta(width=4, height=4)))
    b[8:10] = (0).to_bytes(2, "little")  # zero tags: no width/height/strip
    with pytest.raises(ValueError, match="missing"):
        dng.read(bytes(b))
    # and a good file still reads
    tags, img = dng.read(dng.encode(px, dng.DngMeta(width=4, height=4)))
    assert tags[256][0] == 4 and img.shape == (4, 4)


def test_py01_huge_strip_offset_is_value_error():
    px = np.zeros((4, 4), np.uint16)
    blob = dng.encode(px, dng.DngMeta(width=4, height=4))
    with pytest.raises(ValueError):
        dng.read(blob[:60])  # the IFD entries run past the truncated file


# PY-2: malformed MCAP raises McapError, not struct.error / UnicodeDecodeError
def test_py02_corrupt_mcap_is_mcap_error(tmp_path):
    p = tmp_path / "c.mcap"
    w = mcapio.McapWriter(p, "holoscope", "t")
    w.add_attachment("device.json", "application/json", 0, 0, b"{}")
    w.close()
    b = bytearray(p.read_bytes())
    i = b.find(b"device.json")
    b[i - 4:i] = struct.pack("<I", 0xFFFFFF00)  # absurd name length
    p.write_bytes(bytes(b))
    with pytest.raises(mcapio.McapError):
        mcapio.read_mcap(p)
    good = tmp_path / "good.mcap"
    w = mcapio.McapWriter(good, "holoscope", "t")
    w.add_attachment("device.json", "application/json", 0, 0, b"{}")
    w.close()
    assert mcapio.read_mcap(good).attachments["device.json"] == b"{}"


# PY-3: malformed JSON attachments do not abort the capture read; Frame.image validates strides
def test_py03_bad_json_attachment_is_tolerated(tmp_path):
    p = tmp_path / "c.mcap"
    w = mcapio.McapWriter(p, "holoscope", "t")
    w.add_attachment("device.json", "application/json", 0, 0, b"{not json")
    w.add_attachment("session.json", "application/json", 0, 0, b"{}")
    w.close()
    c = cap.read_capture(p)
    assert c.device == {} and c.session == {}


def test_py03_frame_image_validates_row_stride():
    h = FrameHeader(width=4, height=4, row_stride=0, pixel_format=PIX_Y8, payload_bytes=16)
    with pytest.raises(ValueError, match="row_stride"):
        Frame("0", h, bytes(16), 0).image()
    h = FrameHeader(width=4, height=4, row_stride=3, pixel_format=PIX_Y8, payload_bytes=16)
    with pytest.raises(ValueError, match="row_stride"):
        Frame("0", h, bytes(16), 0).image()
    h = FrameHeader(width=4, height=4, row_stride=4, pixel_format=PIX_Y8, payload_bytes=16)
    with pytest.raises(ValueError, match="payload"):
        Frame("0", h, bytes(4), 0).image()
    assert Frame("0", h, bytes(16), 0).image().shape == (4, 4)


# PY-4: truncated PNG / malformed text chunks raise ValueError
def test_py04_truncated_png_and_bad_text_are_value_errors(tmp_path):
    good = _png_bytes()
    (tmp_path / "good.png").write_bytes(good)
    assert pngio.read_png(tmp_path / "good.png")[0].shape == (2, 2, 3)
    (tmp_path / "trunc.png").write_bytes(good[:20])
    with pytest.raises(ValueError):
        pngio.read_png(tmp_path / "trunc.png")
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\x00" + bytes([10, 20, 30] * 2) for _ in range(2))
    bad_png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
               + chunk(b"tEXt", b"keyonly") + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    (tmp_path / "bad.png").write_bytes(bad_png)
    with pytest.raises(ValueError, match="tEXt"):
        pngio.read_png(tmp_path / "bad.png")
    no_ihdr = b"\x89PNG\r\n\x1a\n" + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    (tmp_path / "noihdr.png").write_bytes(no_ihdr)
    with pytest.raises(ValueError, match="IHDR"):
        pngio.read_png(tmp_path / "noihdr.png")


# PY-5: hsnn.validate rejects a layer with None parameters as ModelError
def test_py05_validate_rejects_none_parameters():
    for kw in ({"bias": None}, {"mult": None}, {"shift": None}, {"w": None}):
        params = {"w": np.zeros((1, 1, 1, 1), np.int8), "bias": np.zeros(1, np.int32),
                  "mult": np.ones(1, np.int32), "shift": np.full(1, 32, np.uint8)}
        params.update(kw)
        ly = hsnn.Layer(hsnn.CONV, 0, 1, 1, 1, k=1, **params)
        with pytest.raises(hsnn.ModelError, match="parameter sizes"):
            hsnn.validate(hsnn.Model(1, 1, layers=[ly]))


# PY-6: dng_encode raises when the sized native call fails (fake lib)
def test_py06_dng_encode_checks_the_second_call(monkeypatch):
    from holoscope import rawnative

    class Fake:
        def hsp_dng_encode(self, px, w, mc, buf, n, out):
            if buf is None:
                C.cast(out, C.POINTER(C.c_size_t)).contents.value = 10
                return 0
            return 7  # the sized call fails

    monkeypatch.setattr(rawnative, "lib", lambda: Fake())
    with pytest.raises(ValueError, match="hsp_dng_encode failed"):
        rawnative.dng_encode(np.zeros((2, 2), np.uint16), dng.DngMeta(width=2, height=2))


# PY-7: short black / matrix / neutral lists are rejected before any ctypes call
def test_py07_to_c_and_burst_add_validate_lengths(monkeypatch):
    from holoscope import rawnative

    with pytest.raises(ValueError, match="black needs 4"):
        rawnative.to_c(dng.DngMeta(width=2, height=2, black=(1.0, 2.0)))
    with pytest.raises(ValueError, match="color_matrix1 needs 9"):
        rawnative.to_c(dng.DngMeta(width=2, height=2, color_matrix1=(1.0,) * 3))
    with pytest.raises(ValueError, match="as_shot_neutral needs 3"):
        rawnative.to_c(dng.DngMeta(width=2, height=2, as_shot_neutral=(1.0, 1.0)))

    class FakeLib:
        def hsp_burst_new(self, w, h, white):
            return 1

        def hsp_burst_free(self, h):
            pass

    monkeypatch.setattr(rawnative, "lib", lambda: FakeLib())
    with rawnative.Burst(4, 4, 1023) as b:
        with pytest.raises(ValueError, match="black needs 4"):
            b.add(np.zeros((4, 4), np.uint16), (0.0, 0.0), 0.01, 100)


# PY-8: empty burst / mismatched frames / negative search are ValueError
def test_py08_make_plan_validates_its_arguments():
    nm = rm.NoiseModel(0.005, 0.0004, 0.0)
    with pytest.raises(ValueError, match="empty burst"):
        rm.merge_raw([], 1023, nm)
    f = rm.RawFrame(np.zeros((8, 8), np.uint16), (0.0,) * 4, 0.01, 100)
    with pytest.raises(ValueError, match="different shapes"):
        rm.make_plan([f, rm.RawFrame(np.zeros((6, 8), np.uint16), (0.0,) * 4, 0.01, 100)], 1023, nm,
                     rm.MergeParams())
    with pytest.raises(ValueError, match="different dtypes"):
        rm.make_plan([f, rm.RawFrame(np.zeros((8, 8), np.uint32), (0.0,) * 4, 0.01, 100)], 1023, nm,
                     rm.MergeParams())
    for bad in (rm.MergeParams(tile=0), rm.MergeParams(search=-1), rm.MergeParams(coarse_levels=-1)):
        with pytest.raises(ValueError, match="bad merge arguments"):
            rm.make_plan([f], 1023, nm, bad)


# PY-9: ctypes entry points validate shapes/lengths before the native call
def test_py09_native_entry_points_validate_inputs(monkeypatch):
    from holoscope import native

    with pytest.raises(ValueError, match="2-D"):
        native.modified_laplacian(np.zeros((4, 4, 3), np.uint8))
    with pytest.raises(ValueError, match="2-D or 3-D"):
        native.write_png("/tmp/x.png", np.zeros((4,), np.uint8))
    with pytest.raises(ValueError, match="NV21 bytes"):
        native.nv21_to_rgb(bytes(10), 8, 8)
    # a short buffer must not reach the native call at all
    seen = []

    class Fake:
        def hsp_nv21_to_rgb(self, *a):
            seen.append(a)
            return 0

    monkeypatch.setattr(native, "lib", lambda: Fake())
    native.nv21_to_rgb(bytes(96), 8, 8)
    assert len(seen) == 1


# PY-10: MTF50 of a very blurry edge is small and finite, never wrapped to the last bin
def test_py10_mtf50_does_not_wrap_on_a_blurry_edge():
    from scipy import special

    x = np.arange(200)
    esf = 0.5 * (1 + special.erf((x - 100) / (math.sqrt(2) * 8)))
    roi = np.tile(0.2 + 0.6 * esf, (60, 1))
    r = S.slanted_edge(roi)
    assert math.isfinite(r["mtf50_cy_px"]) and 0.0 <= r["mtf50_cy_px"] < 0.05


# PY-11: antipodal rotate_like is a real 180-degree rotation, not -n
def test_py11_rotate_like_antipodal():
    a = measure.unit([0.0, 0.0, 1.0])
    b = measure.unit([0.0, 0.0, -1.0])
    assert measure.rotate_like(a, b, a) == pytest.approx(b, abs=1e-12)
    # about the x axis here: y is kept, x is flipped
    assert measure.rotate_like(a, b, [0.0, 1.0, 0.0]) == pytest.approx([0.0, 1.0, 0.0], abs=1e-12)
    assert measure.rotate_like(a, b, [1.0, 0.0, 0.0]) == pytest.approx([-1.0, 0.0, 0.0], abs=1e-12)
    n = [1 / math.sqrt(2), 1 / math.sqrt(2), 0.0]
    assert measure.rotate_like(a, b, n) == pytest.approx([-1 / math.sqrt(2), 1 / math.sqrt(2), 0.0], abs=1e-12)


# PY-12: sweep_peak clamps the parabola vertex to the fitted interval
def test_py12_sweep_peak_is_clamped_to_the_interval():
    r = gcam.sweep_peak([1.0, 2.0, 3.0, 4.0, 5.0], [0.0, 1.0, 10.0, 9.0, 8.0])
    assert 2.0 <= r["peak_d"] <= 4.0 and r["best_index"] == 2
    # an unsorted sweep: the vertex stays between the neighbouring steps
    r = gcam.sweep_peak([5.0, 1.0, 3.0, 2.0, 4.0], [0.0, 10.0, 9.0, 1.0, 8.0])
    assert 1.0 <= r["peak_d"] <= 5.0


# PY-13: paper_floor raises a clear ValueError when no window has enough valid pixels
def test_py13_paper_floor_no_valid_window_is_value_error():
    with pytest.raises(ValueError, match="no window"):
        paper_floor(np.full((64, 64), np.nan))
    with pytest.raises(ValueError, match="too small"):
        paper_floor(np.full((8, 8), np.nan))


# PY-14: gloss_map on a constant log_q has sd 0 and a zero index, not inf/NaN
def test_py14_gloss_map_constant_q_has_zero_index():
    g = gloss_map(np.full((64, 64), 100.0), np.full((64, 64), 50.0))
    assert g.sd == 0.0
    assert np.isfinite(g.index).all() and (g.index == 0).all()
    assert not g.glossy.any()


# PY-15: an unmeasured axis makes the scale verdict UNMEASURED, not FAIL
def test_py15_unmeasured_axis_is_unmeasured_not_fail():
    pts = np.array([[400.0, 300.0], [900.0, 300.0]])
    r = Ruler(pts, np.array([0.0, 50.0]), 1.0, "x")
    m = PlaneModel.for_image(1200, 800, 3000.0, height_mm=100.0)
    meta = {"plane_model": m.to_dict(), "scale_source": "ruler_calibration"}
    out = judge_rulers([r], meta, (800, 1200), step=1)
    assert out["y"]["verdict"] == "NO TRUTH"
    assert out["verdict"] == "UNMEASURED" and "axis_without_truth" in out["blocked_by"]


# PY-16: a singular scale fit is UNMEASURED; the tolerance comes from the optics when given
def test_py16_singular_fit_is_unmeasured_and_tolerance_uses_optics():
    with pytest.raises(ValueError, match="singular"):
        scale2.fit_curve(np.array([8.0, 8.0, 8.0]), np.array([0.037, 0.037, 0.037]),
                         np.array([0.001, 0.001, 0.001]))

    def thin_lens(D: float) -> float:
        return 1000.0 / D / 3396.0

    def pts(cal, test, err=0.0, u=0.0005):
        return ([{"focus_d": D, "mm_per_px": thin_lens(D), "mm_per_px_u_rel_k2": u, "role": "calibrate",
                  "artefact": "c"} for D in cal]
                + [{"focus_d": D, "mm_per_px": thin_lens(D) * (1 + err), "mm_per_px_u_rel_k2": u,
                    "role": "test", "artefact": "c"} for D in test])

    # calibration at effectively one setting: the fit is degenerate, not a crash
    assert scale2.judge(pts([8.0, 8.0001, 8.0002], [8.5]))["verdict"] == "UNMEASURED"
    # a 1.5 % error fails the 1.0 % constant but passes max(1 %, 0.2 DOF/u) = 2 % on wider-DOF optics
    assert scale2.judge(pts([7.0, 8.0, 9.0], [8.5], err=0.015))["verdict"] == "FAIL"
    r = scale2.judge(pts([7.0, 8.0, 9.0], [8.5], err=0.015), dof_mm=10.0, object_distance_mm=100.0)
    assert r["verdict"] == "PASS" and r["tolerance"] == pytest.approx(0.02)


# PY-17: breathing_scale rejects a focus distance at the focal length
def test_py17_breathing_scale_rejects_focus_at_focal_length():
    with pytest.raises(ValueError, match="focal length"):
        dff.breathing_scale([10.0], 0.1)  # D == 1/f
    with pytest.raises(ValueError, match="focal length"):
        dff.breathing_scale([11.0], 0.1)  # beyond it
    s = dff.breathing_scale([9.0, 10.0, 11.0], 0.05)  # 1/f = 20 D: all three distances are finite
    assert np.isfinite(s).all() and s[1] == pytest.approx(1.0)


# PY-18: sharpen_filter refuses a zero prior amplitude; radial_power refuses an oversized crop
def test_py18_sharpen_filter_zero_prior_and_oversized_crop():
    rng = np.random.default_rng(0)
    y = rng.normal(100, 5, (600, 600))
    with pytest.raises(ValueError, match="no signal"):
        S.sharpen_filter(y, 1000.0)  # sigma so wide the prior band underflows: A == 0
    with pytest.raises(ValueError, match="crop"):
        S.radial_power(np.zeros((64, 64)))


# PY-19: degenerate calib inputs raise ValueError, not NaN / ZeroDivisionError / IndexError
def test_py19_calib_degenerate_inputs():
    m = PlaneModel.for_image(1200, 800, 3000.0, height_mm=100.0)
    r = Ruler(np.array([[500.0, 400.0]] * 3), np.array([0.0, 0.0, 0.0]), 1.0, "t")
    res = calib.known_pitch_residuals(m, r)
    assert np.isfinite(res).all()
    with pytest.raises(ValueError, match="zero length"):
        calib.calibrate_height(m, (100.0, 100.0), (100.0, 100.0), 10.0)
    found = {"ruler": Ruler(np.array([[100.0, 100.0], [102.0, 100.0]]), np.array([0.0, 4.0]), 0.5, "r"),
             "pitch_mm": 0.5}
    assert calib.plan_drags(found, 1200, 800, 100)["lengths_mm"] == []
    with pytest.raises(ValueError, match="four numbers"):
        calib.locate_main(["photo.png", "--preview-width", "100", "--marks", "1,2,3"])


def test_py19_locate_main_rejects_metadata_without_keys(tmp_path):
    p = tmp_path / "photo.png"
    p.write_bytes(_png_bytes(text={"holoscope": json.dumps({"plane_model": {"f": 100.0}})}))
    with pytest.raises(ValueError, match="focus_diopters"):
        calib.locate_main([str(p), "--preview-width", "100"])


# PY-20: PowerLaw / leave_one_out / lobe_width reject invalid inputs
def test_py20_rough_validates_inputs():
    with pytest.raises(ValueError, match="positive"):
        rough.PowerLaw.fit(np.array([0.0, 1.0, 2.0]), np.array([1.0, 2.0, 3.0]))
    with pytest.raises(ValueError, match="positive"):
        rough.PowerLaw(0.0, 1.0)(0.0)
    with pytest.raises(ValueError, match="at least three"):
        rough.leave_one_out(np.array([1.0, 2.0]), np.array([1.0, 2.0]))
    # a plateau at the half-maximum crossing: the denominator is zero, the width stays finite
    peak, fwhm = rough.lobe_width(np.array([0.0, 1.0, 2.0, 3.0, 4.0]), np.array([0.0, 0.0, 5.0, 0.0, 0.0]))
    assert peak == 2.0 and math.isfinite(fwhm) and fwhm == pytest.approx(1.0)


# PY-21: band_limited_square / add_noise / make_burst reject the degenerate values (no hang)
def test_py21_simraw_rejects_degenerate_values():
    with pytest.raises(ValueError, match="positive"):
        simraw.band_limited_square(np.arange(10, dtype=float), 7.75, 0.0, 0.9, 0.1)
    with pytest.raises(ValueError, match="positive"):
        simraw.add_noise(np.random.default_rng(0), np.zeros((4, 4)), simraw.Noise(a=0.0), simraw.Camera())
    with pytest.raises(ValueError, match="at least one frame"):
        simraw.make_burst(np.random.default_rng(0), 16, 0)


# PY-22: flash helpers reject empty input, fix the pair asymmetry, and guard zero mean luma
def test_py22_flash_guards_and_symmetric_pairs():
    with pytest.raises(ValueError, match="non-empty"):
        flash.two_level_split(np.array([]))
    # the only clean frame behind is exactly MAX_PERIOD away: it must be found
    lit = np.zeros(20, bool)
    lit[1:9] = True
    lit[11] = False
    assert (8, 0, 10) in flash.flash_pairs(lit)
    h = FrameHeader(width=4, height=4, row_stride=4, pixel_format=PIX_Y8, payload_bytes=16)
    zero = Capture("holoscope", "t", {}, {}, {}, {}, [Frame("0", h, bytes(16), 0) for _ in range(3)], [], True)
    fb = flash.flicker_bands(zero)
    assert fb["band_amplitude_rel_median"] is None and fb["ambient_luma"] == 0.0
    mixed = Capture("holoscope", "t", {}, {}, {}, {},
                    [Frame("0", h, bytes(16), 0),
                     Frame("0", FrameHeader(width=2, height=2, row_stride=2, pixel_format=PIX_Y8,
                                            payload_bytes=4), bytes(4), 0)], [], True)
    with pytest.raises(ValueError, match="different shapes"):
        flash.images(mixed)


# PY-23: g_led_3 without a control is UNMEASURED, not FAIL
def test_py23_led3_without_control_is_unmeasured():
    h = FrameHeader(width=4, height=4, row_stride=4, pixel_format=PIX_Y8, payload_bytes=16,
                    exposure_ns=10_000_000)
    cap = Capture("holoscope", "t", {}, {}, {}, {},
                  [Frame("0", h, bytes([100]) * 16, 0) for _ in range(120)], [], True)
    r = gled.g_led_3(cap)
    assert r["verdict"] == "UNMEASURED" and "control" in r["why"] and r["pass"] is False


# PY-24: a native merge error surfaces; only a missing library falls back to the python port
def test_py24_host_merge_surfaces_native_errors(monkeypatch):
    from holoscope import rawnative

    bu = gshake.Burst("r", {"raw": {"white_level": 1023}},
                      [{"black": (0.0,) * 4, "exposure_ns": 1000, "iso": 100}],
                      [np.zeros((8, 8), np.uint16)], [], [], [], None, 3000.0, 90, (0, 0, 8, 8), Path("/tmp"))
    nm = rm.NoiseModel(0.005, 0.0004, 0.0)

    class FakeBurst:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def add(self, *a):
            return 0

        def merge(self, *a):
            raise RuntimeError("native merge exploded")

    monkeypatch.setattr(rawnative, "lib", lambda: object())
    monkeypatch.setattr(rawnative, "Burst", FakeBurst)
    with pytest.raises(RuntimeError, match="native merge exploded"):
        gshake._host_merge(bu, [0], nm)

    from holoscope.native import NativeUnavailable
    monkeypatch.setattr(rawnative, "lib", lambda: (_ for _ in ()).throw(NativeUnavailable("no library")))
    out, how = gshake._host_merge(bu, [0], nm)
    assert how == "python port" and out.shape == (8, 8)


# PY-25: parse_dump takes the screen from the app's root node; disabled nodes are not targets
def test_py25_ux_root_screen_and_disabled_targets():
    PKG = ux.PKG
    xml = ('<?xml version="1.0"?><hierarchy rotation="0">'
           '<node class="android.widget.FrameLayout" package="com.android.systemui" bounds="[0,0][100,100]">'
           '<node class="android.widget.TextView" package="com.android.systemui" bounds="[0,0][100,100]"/></node>'
           f'<node class="android.widget.FrameLayout" package="{PKG}" bounds="[0,0][1440,2960]">'
           f'<node class="android.widget.Button" package="{PKG}" content-desc="B" clickable="true" enabled="true" '
           'bounds="[0,0][200,200]"/></node></hierarchy>')
    nodes, screen = ux.parse_dump(xml)
    assert screen == (0, 0, 1440, 2960)
    assert len(nodes) == 2  # the app root node itself plus the button inside it
    disabled = ux.Node("android.widget.Button", "", "D", "", (0, 0, 10, 10), True, False, False)
    r = ux.judge_state([disabled], (0, 0, 1440, 2960), 480, None)
    assert r["small_targets"] == [] and r["unlabeled"] == [] and r["interactive"] == 0


def test_py25_decode_png_average_filter():
    # a 2x1 RGB image stored with filter 3 (average): pixels (10,20,30), (40,50,60)
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

    raw = b"\x03" + bytes([10, 20, 30, 35, 40, 45])  # second pixel stored minus (left+0)//2
    b = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0))
         + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    assert ux.decode_png(b)[0].tolist() == [[10, 20, 30], [40, 50, 60]]


# PY-26: a non-dict provenance record is a ProvenanceError; shipped models are recognised by name, not by resolve()
def _tiny_model_bytes() -> bytes:
    ly = hsnn.Layer(hsnn.CONV, 0, 1, 1, 1, k=1, w=np.zeros((1, 1, 1, 1), np.int8), bias=np.zeros(1, np.int32),
                    mult=np.ones(1, np.int32), shift=np.full(1, 32, np.uint8))
    return hsnn.serialize(hsnn.Model(1, 1, layers=[ly]))


def test_py26_provenance_must_be_a_dict(tmp_path):
    data = _tiny_model_bytes()
    (tmp_path / "m.hsnn").write_bytes(data)
    (tmp_path / "m.json").write_text(json.dumps(["not", "a", "dict"]))
    with pytest.raises(pipeline.ProvenanceError, match="not a JSON object"):
        pipeline.Model(tmp_path / "m.hsnn")


def test_py26_shipped_model_via_symlink_still_needs_provenance(tmp_path, monkeypatch):
    real = tmp_path / "elsewhere"
    real.mkdir()
    (real / "m.hsnn").write_bytes(_tiny_model_bytes())
    shipped = tmp_path / "models"
    shipped.mkdir()
    (shipped / "m.hsnn").symlink_to(real / "m.hsnn")  # the shipped name, pointing outside the directory
    monkeypatch.setattr(pipeline, "MODELS_DIR", shipped)
    with pytest.raises(pipeline.ProvenanceError, match="shipped model without a provenance record"):
        pipeline.Model(shipped / "m.hsnn")
    # the vice versa: the same shipped bytes reached from outside the directory (a symlink whose resolved
    # parent is the shipped directory) is not treated as shipped
    outside = tmp_path / "outside.hsnn"
    outside.symlink_to(shipped / "m.hsnn")
    assert pipeline.Model(outside).provenance is None


# PY-27: res2.evaluate has an overall "pass"; raw3.evaluate guards a zero baseline mean
def test_py27_res2_has_overall_pass_and_raw3_guards_zero_mean(tmp_path):
    models = Path(__file__).resolve().parent.parent / "holoscope" / "nn" / "models"
    sr = pipeline.Model(models / "hs_sr_v1.hsnn")
    rng = np.random.default_rng(0)
    b = simraw.make_burst(rng, 16, 2, scene=simraw.slanted_edge(rng, 128), motion_px=0.5, level_dn=300,
                          defocus_px=0)
    r = res2.evaluate(sr, b.raw, (slice(4, 28), slice(4, 28)), 0.031, 0.0)
    assert "pass" in r and r["pass"] == (r["pass_a"] and r["pass_b"])
    # a zero model output against a zero baseline mean: bias 0, not NaN
    ly = hsnn.Layer(hsnn.CONV, 0, 1, 8, 4, k=1, w=np.zeros((4, 8, 1, 1), np.int8), bias=np.zeros(4, np.int32),
                    mult=np.ones(4, np.int32), shift=np.full(4, 32, np.uint8))
    data = hsnn.serialize(hsnn.Model(8, 4, layers=[ly]))
    (tmp_path / "zero.hsnn").write_bytes(data)
    import hashlib
    (tmp_path / "zero.json").write_text(json.dumps({"sha256": hashlib.sha256(data).hexdigest()}))
    zero_model = pipeline.Model(tmp_path / "zero.hsnn")
    z = np.zeros((16, 32, 32), np.float32)
    r3 = raw3.evaluate(zero_model, z, simraw.Noise(0.5, 4.0))
    assert r3["c_mean_rel_diff"] == [0.0, 0.0, 0.0, 0.0]
    with pytest.raises(ValueError, match="too small"):
        raw3.channel_std(np.zeros((8, 8)))


# PY-28: plane() refuses focus at the focal length; both stale reasons survive; sqrt is guarded
def test_py28_plane_rejects_focus_at_focal_length_and_stale_reasons_combine():
    from holoscope.twin_app import HoloscopeApp, combine_stale

    app = object.__new__(HoloscopeApp)
    app.calibration = {}
    spec = SimpleNamespace(sensor_w_mm=5.0, f_mm=4.3, facing="back", id="0")
    with pytest.raises(ValueError, match="focal length"):
        app.plane(spec, 4032, 3024, 1000.0 / 4.3, [0.0, 0.0, 9.8])
    m = app.plane(spec, 4032, 3024, 10.0, [0.0, 0.0, 9.8])
    assert math.isfinite(m.f) and m.height_mm == pytest.approx(100.0)
    assert combine_stale("pose stale: moved 1.00°", "calibration spread 1.00 % over 0.5 %") == (
        "pose stale: moved 1.00°; calibration spread 1.00 % over 0.5 %")
    assert combine_stale("only one", None) == "only one"
    assert combine_stale(None, None) is None
