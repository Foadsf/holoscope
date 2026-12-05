"""Behaviour model of the Holoscope app on the sim3d digital twin (entry point ``sim3d.twin.apps``).

Same intents, file names and report keys as android/app (MainActivity):

    am start -n io.github.foadsf.holoscope/.MainActivity --es action probe|selftest|photo|live_bench|focus_search \
        --es run_id R [--ef focus_d D] [--ei exposure_us E --ei iso I] [--ez torch true] [--ef zoom Z] \
        [--ez focus_search true] [--ei seconds S] [--ez peaking true] [--ef lo 6 --ef hi 10 --ei n 21] [--es camera 0] \
        [--es stream_size WxH]   (the size of a single-stream camera's one YUV stream; the twin's cameras take every stream set,
                                  so it has no effect here)
    ... --es action record|led_interleave [--ei frames N] [--ei period 4] [--ei exposure_us E --ei iso I] \
        [--ef focus_d D] [--ez torch false] [--es tonemap default|linear] [--ez imu true] [--ez anti_flicker true]
    probe also takes [--es measured "ID=UM[,ID=UM]" --es measured_evidence PATH | --es measured clear] (G-CAM-4)

writes ``report_<run>.json`` (schema holoscope.report/1) plus, per action, ``device_<run>.json``,
``capture_<run>.mcap`` and ``photo_<run>.png``, or ``live_<run>.csv``. ``record`` and ``led_interleave``
(CaptureRecord) write N frames of the analysis stream (640x480 on the SM-N950F; the twin scales its camera's geometry
to that size) with the IMU (gyro, accelerometer, uncalibrated gyro at 500 Hz from the twin's rig) into
``capture_<run>.mcap``. Twin simplifications: the torch lights a whole frame (no switch during readout), and the
linear tonemap inverts the twin's 1/2.2 gamma on 8-bit values, which coarsens the darkest levels. Images come from
sim3d's camera physics (thin lens with focus breathing, defocus and motion blur, shot and read noise, rolling shutter)
at the size of the twin profile's camera, not the phone's 4032x3024. Live-view timing is a model whose stage delays
are the medians measured on
the SM-N950F (run glive-fit2); the twin has no compositor. Every report carries a ``sim3d_twin`` block: twin numbers
check that the pipeline and the gate tools agree, and never count as phone measurements (docs/GATES.md, G-TWIN-1).
"""
from __future__ import annotations

import json
import math
import struct
import zlib
from dataclasses import replace
from typing import Any

import numpy as np

from . import __version__
from .capture import (FLAG_FLASH_FIRED, FLAG_FOCUS_HELD, FLAG_LIT_REQUESTED, FLAG_MANUAL_EXPOSURE, FLAG_OIS_ON,
                      FLAG_TORCH, CaptureWriter, FrameHeader, SensorEvent)
from .measure import PlaneModel, camera_down, rotate_like, tilt_deg, unit

try:  # sim3d is only present where the twin runs; importing this module elsewhere must still work
    from sim3d.twin.camera import Camera, CamSpec, Rig
    from sim3d.twin.device import Intent, VirtualApp
except ImportError:  # pragma: no cover
    VirtualApp = object  # type: ignore[assignment,misc]
    Intent = Any  # type: ignore[assignment,misc]

PACKAGE = "io.github.foadsf.holoscope"
TAG = "holoscope"
REPORT_SCHEMA = "holoscope.report/1"
ACTIONS = ("probe", "selftest", "photo", "live_bench", "focus_search", "focus_check", "calibrate", "record",
           "led_interleave")
ANALYSIS_WIDTH = 640  # CameraController's analysis stream on the SM-N950F (640x480)
FLASH_PERIOD_MIN, FLASH_PERIOD_MAX, FLASH_PERIOD_DEFAULT = 3, 8, 4  # FlashPlan
RECORD_SETTLE_S = 0.5  # CaptureRecord: held controls settle before the first recorded frame
SENSOR_ACCELEROMETER, SENSOR_GYROSCOPE, SENSOR_GYROSCOPE_UNCALIBRATED = 1, 4, 16  # Recorder.IMU
IMU_RATE_HZ = 500.0
LINEAR_LUT = np.clip(np.rint(255.0 * (np.arange(256) / 255.0) ** 2.2), 0, 255).astype(np.uint8)


class ActionFailed(Exception):
    """An action that ends with status "failed" and its message as the last warning (Host.finishRun("failed"))."""


def flag(ex: dict[str, Any], key: str, default: bool) -> bool:
    v = ex.get(key)
    return default if v is None else str(v).lower() == "true"


MIN_FRAME_NS = 33_333_333


def anti_flicker_ns(exposure_ns: int, mains_hz: int, max_ns: int | None = None) -> int:
    """CameraController.antiFlicker: whole flicker half-periods. A request at most 1 % short of the next multiple is
    snapped up to it unless that passes max_ns (default: the frame duration, max(33.3 ms, exposure)); otherwise it is
    rounded down when at least one period fits, and kept when shorter."""
    if mains_hz <= 0:
        return exposure_ns
    if max_ns is None:
        max_ns = max(MIN_FRAME_NS, exposure_ns)
    period = 1_000_000_000 // (2 * mains_hz)
    nxt = (exposure_ns // period + 1) * period
    if exposure_ns * 100 >= nxt * 99 and nxt <= max_ns:
        return nxt
    return (exposure_ns // period) * period if exposure_ns >= period else exposure_ns


def flash_period(requested: int) -> int:
    """FlashPlan.period."""
    return min(max(requested, FLASH_PERIOD_MIN), FLASH_PERIOD_MAX)


def analysis_spec(spec: Any) -> Any:
    """The camera at the analysis stream's size: the same field of view, geometry in pixels scaled."""
    s = ANALYSIS_WIDTH / spec.width
    return replace(spec, width=ANALYSIS_WIDTH, height=int(round(spec.height * s)), fx=spec.fx * s, fy=spec.fy * s,
                   cx=spec.cx * s, cy=spec.cy * s, psf_sigma_px=spec.psf_sigma_px * s)
GRAVITY_WINDOW_MS = 500.0
FOCUS_MATCH_D = 0.02  # Calibration.FOCUS_MATCH_D
THIN_LENS_MARGIN_D = 1.0  # ScaleGate.THIN_LENS_MARGIN_D
POSE_STALE_DEG = 0.5  # Calibration.POSE_STALE_DEG (G-SCALE-3)
AF_PASSIVE_FOCUSED, AF_FOCUSED_LOCKED = 2, 4  # CaptureResult.CONTROL_AF_STATE_*


def focus_matches(a: float, b: float) -> bool:
    """Calibration.focusMatches: a calibrated plane distance at focus a applies at focus b."""
    return abs(a - b) <= FOCUS_MATCH_D


CAL_MIN_DRAGS, CAL_MIN_SEGMENT_PX, CAL_AGREE, CAL_PRIOR = 3, 300.0, 0.010, 0.20  # InAppCalibration


def in_app_calibration(drags: list[tuple[float, float, float, float]], af_manual: bool,
                       thin_height_mm: float) -> dict[str, Any]:
    """InAppCalibration.evaluate (G-SCALE-4): drags as (length_mm, unit_mm, px, focus_d); accepted, reason, the
    median plane distance, the spread and each drag's plane distance."""
    eps = 1e-12
    r: dict[str, Any] = {"accepted": False, "reason": None, "height_mm": math.nan, "spread": math.nan,
                         "focus_d": math.nan, "heights_mm": []}

    def refuse(why: str) -> dict[str, Any]:
        r["reason"] = why
        return r
    if len(drags) < CAL_MIN_DRAGS:
        return refuse(f"needs at least {CAL_MIN_DRAGS} drags, got {len(drags)}")
    if not af_manual:
        return refuse("needs a manual focus (autofocus is on)")
    r["focus_d"] = f0 = drags[0][3]
    h, two = [], False
    for i, (length, unit_mm, px, fd) in enumerate(drags):
        if not focus_matches(fd, f0):
            return refuse(f"drags at more than one focus setting ({f0:.2f} and {fd:.2f} D)")
        if not px >= CAL_MIN_SEGMENT_PX:
            return refuse(f"drag {i + 1} is {px:.0f} px; each needs at least {CAL_MIN_SEGMENT_PX:.0f} px")
        if not (length > 0 and unit_mm > 0):
            return refuse(f"drag {i + 1} has no length on the plane")
        two = two or abs(length - drags[0][0]) > 1e-9 * length
        h.append(length / unit_mm)
    r["heights_mm"] = h
    if not two:
        return refuse("needs at least two different lengths")
    s = sorted(h)
    median = s[len(s) // 2] if len(s) % 2 else 0.5 * (s[len(s) // 2 - 1] + s[len(s) // 2])
    r["spread"], r["height_mm"] = (s[-1] - s[0]) / median, median
    if r["spread"] > CAL_AGREE + eps:
        return refuse(f"the drags disagree by {100 * r['spread']:.2f} % (at most {100 * CAL_AGREE:.1f} %): check the "
                      "lengths entered")
    if not thin_height_mm > 0:
        return refuse("no thin-lens plane distance to check against")
    off = median / thin_height_mm - 1
    if abs(off) > CAL_PRIOR + eps:
        return refuse(f"the plane distance {median:.1f} mm is {100 * off:+.0f} % from the thin lens's "
                      f"{thin_height_mm:.1f} mm (at most {100 * CAL_PRIOR:.0f} %): check the units")
    r["accepted"] = True
    return r


def pose_stale(moved_deg: float) -> str | None:
    """Calibration.poseStale (G-SCALE-3): why a stored pose no longer applies after gravity turned, or None."""
    return f"pose stale: moved {moved_deg:.2f}°" if moved_deg > POSE_STALE_DEG else None


GRAVITY_SPREAD_MAX = 0.005  # Calibration.GRAVITY_SPREAD_MAX (G-SCALE-4)


def gravity_spread_limit(spread: float | None) -> str | None:
    """Calibration.gravitySpreadLimit: why a "gravity" height with this stored spread is not CALIBRATED, or None."""
    if spread is None or not spread > GRAVITY_SPREAD_MAX + 1e-12:
        return None
    return f"calibration spread {100 * spread:.2f} % over {100 * GRAVITY_SPREAD_MAX:.1f} % on the gravity plane"


def scale_gate(focus_d: float, af_manual: bool, af_state: int | None, calibrated_d: list[float], min_focus_d: float,
               focus_uncalibrated: bool, stale: str | None = None) -> tuple[str, str | None]:
    """ScaleGate.decide (G-SCALE-0, docs/GATES.md): (tier, reason); tier CALIBRATED, APPROX or UNKNOWN. A stale pose
    (G-SCALE-3, ``stale`` its reason) takes CALIBRATED down to APPROX with that reason."""
    tier, why = _scale_gate_focus(focus_d, af_manual, af_state, calibrated_d, min_focus_d, focus_uncalibrated)
    if tier == "CALIBRATED" and stale is not None:
        return "APPROX", "approximate only: " + stale
    return tier, why


def _scale_gate_focus(focus_d: float, af_manual: bool, af_state: int | None, calibrated_d: list[float],
                      min_focus_d: float, focus_uncalibrated: bool) -> tuple[str, str | None]:
    if not (focus_d > 0) or math.isinf(focus_d):
        return "UNKNOWN", "focus at infinity or unknown"
    if not af_manual and af_state not in (AF_FOCUSED_LOCKED, AF_PASSIVE_FOCUSED):
        return "UNKNOWN", "autofocus not locked"
    if calibrated_d:
        if any(focus_matches(d, focus_d) for d in calibrated_d):
            return "CALIBRATED", None
        lo, hi = min(calibrated_d), max(calibrated_d)
        if focus_d < lo - THIN_LENS_MARGIN_D or focus_d > hi + THIN_LENS_MARGIN_D:
            return "UNKNOWN", f"focus {focus_d:.2f} D is outside the calibrated {lo:.2f}–{hi:.2f} D"
        return "APPROX", f"approximate only: no calibration at {focus_d:.2f} D"
    if focus_uncalibrated:
        return "UNKNOWN", "the lens's focus distances are uncalibrated"
    if min_focus_d > 0 and focus_d > min_focus_d * 1.05:
        return "UNKNOWN", f"focus {focus_d:.2f} D is beyond the lens's closest {min_focus_d:.2f} D"
    return "APPROX", "approximate only: this camera is not calibrated"
LIVE_HEADER = "sensor_ns,draw_ns,swap_ns,frame_id,present_ns,latch_ns,composition_ns"
# Live-view timing measured on the SM-N950F, run glive-fit2 (1803 frames, auto exposure 20 ms, peaking on, surface
# fitted to the camera): sensor timestamp -> GPU done 100.5 ms, SD 5.2 ms, drifting slowly (successive frames differ by
# SD 2.7 ms: AR(1) with rho 0.867), of which the draw starts 91.8 ms after the sensor timestamp. The frame then shows at
# the next display refresh, composition starting 0.4 ms after it. The delay is mostly the camera pipeline (exposure,
# 32 ms readout, ISP, queue), so the model moves it by the difference between the requested exposure and 20 ms.
PHONE_READY_MS, PHONE_READY_SD_MS, PHONE_READY_RHO, PHONE_DRAW_MS = 100.5, 5.2, 0.867, 91.8
PHONE_EXPOSURE_MS, PHONE_COMPOSE_MS, VSYNC_MS = 20.0, 0.4, 1000.0 / 60.0
DISPLAY_PRESENT_SUPPORTED = False  # EGL_ANDROID_get_frame_timestamps mask 447 on the N950F: no DISPLAY_PRESENT
EGL_TIMESTAMP_SUPPORT = 447


def parse_measured(spec: str) -> dict[str, float]:
    """CameraChooser.parseMeasured: "ID=UM[,ID=UM]" to id -> µm; ValueError on anything else."""
    out: dict[str, float] = {}
    if not spec.strip():
        raise ValueError("empty measured table")
    for item in spec.split(","):
        kv = item.strip().split("=")
        if len(kv) != 2 or not kv[0].strip():
            raise ValueError(f"not ID=UM: {item}")
        try:
            v = float(kv[1].strip())
        except ValueError:
            raise ValueError(f"not a number: {item}") from None
        if not v > 0 or math.isinf(v):
            raise ValueError(f"not a positive size: {item}")
        out[kv[0].strip()] = v
    return out


def report_skeleton(run_id: str, action: str) -> dict[str, Any]:
    """The keys every report starts with (Report.java)."""
    return {"schema": REPORT_SCHEMA, "run_id": run_id, "action": action, "status": "running",
            "app_version": __version__, "files": {}, "params": {}, "timings_ms": {}, "warnings": []}


def modified_laplacian_score(y: np.ndarray) -> float:
    """Mean modified Laplacian of the central half of a luma image (the app's focus score, in float)."""
    a = y.astype(np.float64)
    h, w = a.shape
    c = a[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    ml = np.abs(2 * c[1:-1, 1:-1] - c[1:-1, :-2] - c[1:-1, 2:]) + np.abs(2 * c[1:-1, 1:-1] - c[:-2, 1:-1] - c[2:, 1:-1])
    return float(ml.mean())


def parabola_peak(steps: list[float], scores: list[float]) -> float:
    """FocusSearch.peak: vertex of the parabola through the best score and its neighbours; NaN if the curve is flat or
    the best score is at either end of the sweep (G-SCALE-0 (d): an end of the sweep is not a peak)."""
    if len(scores) < 3:
        return math.nan
    i = int(np.argmax(scores))
    lo = min(scores)
    if lo <= 0 or scores[i] < 1.05 * lo:
        return math.nan
    if i == 0 or i == len(scores) - 1:
        return math.nan
    x0, x1, x2 = steps[i - 1], steps[i], steps[i + 1]
    y0, y1, y2 = scores[i - 1], scores[i], scores[i + 1]
    den = (x0 - x1) * (x0 - x2) * (x1 - x2)
    a = (x2 * (y1 - y0) + x1 * (y0 - y2) + x0 * (y2 - y1)) / den
    b = (x2 * x2 * (y0 - y1) + x1 * x1 * (y2 - y0) + x0 * x0 * (y1 - y2)) / den
    if a >= 0:
        return float(x1)
    return float(min(max(-b / (2 * a), x0), x2))


SHARP_TOL, CHECK_HALF_RANGE_D, CHECK_STEPS, CHECK_NOISE_FACTOR = 0.005, 0.30, 11, 3.0  # FocusCheck (G-SCALE-0 (d))
CHECK_MIN_STEPS = 9  # FocusCheck.MIN_STEPS
SAMPLE_TOL, COARSE_STEPS, FINE_STEPS, FINE_HALF_RANGE_D = 0.03, 21, 11, 0.5  # FocusSearch


def fine_range(coarse_peak: float, min_focus_d: float) -> tuple[float, float]:
    """FocusSearch.fineRange: ±FINE_HALF_RANGE_D around the coarse peak, inside [0, min_focus_d]."""
    return max(0.0, coarse_peak - FINE_HALF_RANGE_D), min(min_focus_d, coarse_peak + FINE_HALF_RANGE_D)


def at_range_end(xs: list[float], scores: list[float], lo: float, hi: float, min_focus_d: float) -> bool:
    """FocusSearch.atRangeEnd: the pass's best sample is its first or last kept step at an end of the lens's range."""
    if not xs:
        return False
    best = int(np.argmax(scores))
    return (best == 0 and lo <= 0) or (best == len(xs) - 1 and hi >= min_focus_d)


def focus_check_fit(steps: list[float], scores: list[float]) -> tuple[float, float, float]:
    """FocusCheck.fit: least-squares parabola over all samples, x centred on the mean step; (vertex, a, residual
    RMS), NaNs with fewer than three samples."""
    if len(steps) < 3:
        return math.nan, math.nan, math.nan
    d, y = np.asarray(steps, dtype=float), np.asarray(scores, dtype=float)
    m = float(d.mean())
    a, b, c = np.polyfit(d - m, y, 2)
    rms = float(np.sqrt(np.mean((y - np.polyval([a, b, c], d - m)) ** 2)))
    return (m - b / (2 * a) if a != 0 else math.nan), float(a), rms


def focus_check_bracket(d_cal: float) -> list[float]:
    """FocusCheck.bracket: CHECK_STEPS focus steps across d_cal ± CHECK_HALF_RANGE_D."""
    lo, hi = d_cal - CHECK_HALF_RANGE_D, d_cal + CHECK_HALF_RANGE_D
    return [lo + (hi - lo) * i / (CHECK_STEPS - 1) for i in range(CHECK_STEPS)]


def focus_check(d_cal: float, focus_d: float, steps: list[float], scores: list[float]) -> dict[str, Any]:
    """FocusCheck.evaluate: at least CHECK_MIN_STEPS kept steps, and the least-squares peak must be a peak, inside the
    bracket and within SHARP_TOL · d_cal (the report's "focus_check" block)."""
    peak, a, rms = focus_check_fit(steps, scores)
    tol, why = SHARP_TOL * d_cal, None
    if (len(steps) < CHECK_MIN_STEPS or not a < 0 or not steps[0] < peak < steps[-1]
            or -a * CHECK_HALF_RANGE_D ** 2 < CHECK_NOISE_FACTOR * rms):
        why = f"no focus peak within ±{CHECK_HALF_RANGE_D:.2f} D of {d_cal:.2f} D"
        if not a < 0:
            peak = math.nan
    elif abs(peak - d_cal) > tol + 1e-12:
        off = peak - d_cal
        why = (f"not sharp at {d_cal:.2f} D: best focus {peak:.2f} D ({'−' if off < 0 else '+'}{abs(off):.3f} D, "
               f"at most ±{tol:.3f} D)")
    nan = math.isnan(peak)
    return {"d_cal": d_cal, "focus_d": focus_d, "peak_d": None if nan else peak,
            "offset_d": None if nan else peak - d_cal, "tol_d": tol, "fit_a": None if math.isnan(a) else a,
            "fit_rms": None if math.isnan(rms) else rms, "steps": list(steps), "scores": list(scores),
            "pass": why is None, "reason": why}


def focus_check_limit(check: dict[str, Any] | None, camera_id: str, d_cal: float, focus_d: float, af_manual: bool,
                      accel) -> str | None:
    """FocusCheck.limit: why a calibrated height at d_cal is not CALIBRATED for want of a check, or None. ``check``
    is {"camera", "accel", "json"} as the twin stores it."""
    if not af_manual:
        return None
    none = f"focus not checked at {d_cal:.2f} D"
    if (check is None or check["camera"] != camera_id or not focus_matches(check["json"]["d_cal"], d_cal)
            or not focus_matches(check["json"]["focus_d"], focus_d)):
        return none
    if check["accel"] is not None and accel is not None:
        moved = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(unit(check["accel"]), unit(accel)))))))
        if moved > POSE_STALE_DEG:
            return f"focus check stale: moved {moved:.2f}° since"
    return None if check["json"]["pass"] else check["json"]["reason"]


def png_gray(y: np.ndarray, pixels_per_metre: float, text: dict[str, str]) -> bytes:
    """8-bit greyscale PNG with pHYs (scale) and iTXt (metadata), the chunks the app writes."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    h, w = y.shape
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
    if pixels_per_metre > 0:
        ppm = int(round(pixels_per_metre))
        out += chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    for k, v in text.items():
        out += chunk(b"iTXt", k.encode("latin-1") + b"\x00\x00\x00\x00\x00" + v.encode("utf-8"))
    raw = b"".join(b"\x00" + y[r].tobytes() for r in range(h))
    return out + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def object_pixel_um(spec: Any, focus_true_d: float) -> float:
    """Object-side pixel size from the thin lens at the true focus (ScaleModel.objectPixelUm)."""
    u_mm = 1000.0 / focus_true_d if focus_true_d > 0 else math.inf
    if not math.isfinite(u_mm) or u_mm <= spec.f_mm:
        return math.nan
    m = spec.f_mm / (u_mm - spec.f_mm)
    return spec.pitch_mm * 1000.0 / m


def live_rows(n: int, t0_ns: int, frame_ns: int, exposure_ms: float, rng: np.random.Generator) -> list[list[int]]:
    """Per-frame timing rows in the LiveStats CSV layout from the measured delays (AR(1) jitter)."""
    rows, x = [], 0.0
    shift = exposure_ms - PHONE_EXPOSURE_MS
    k = math.sqrt(1.0 - PHONE_READY_RHO ** 2)
    vs = VSYNC_MS * 1e6
    for i in range(n):
        x = PHONE_READY_RHO * x + k * PHONE_READY_SD_MS * float(rng.standard_normal())
        s = t0_ns + i * frame_ns
        sw = s + int((PHONE_READY_MS + shift + x) * 1e6)
        d = sw - int((PHONE_READY_MS - PHONE_DRAW_MS) * 1e6)
        latch = int(math.ceil(sw / vs) * vs)
        rows.append([s, d, sw, i + 1, -1, latch, latch + int(PHONE_COMPOSE_MS * 1e6)])
    return rows


class HoloscopeApp(VirtualApp):
    package = PACKAGE
    label = "Holoscope"

    def __init__(self, device: Any):
        super().__init__(device)
        self.world = device.world
        self.calibration: dict[str, dict] = {}  # SharedPreferences "calibration", per camera id
        self.focus_check_state: dict[str, Any] | None = None  # CameraController.focusCheck
        # SharedPreferences "cameras" measured_<id>: the probe's measured table (G-CAM-4). The twin's characteristics
        # never change, so the app's characteristics fingerprint is not modelled.
        self.measured: dict[str, dict[str, Any]] = {}

    def gravity(self) -> dict[str, Any]:
        """The accelerometer mean the app takes before the shutter: the twin's phone lies level, screen up."""
        return {"accel_device": [0.0, 0.0, 9.80665], "std": [0.01, 0.01, 0.01], "samples": 50,
                "window_ms": GRAVITY_WINDOW_MS}

    def plane(self, spec: Any, width: int, height: int, focus_d: float, accel) -> PlaneModel:
        """PhotoSaver.plane: thin lens at the reported focus, gravity, then the stored calibration."""
        pitch_um = spec.sensor_w_mm * 1000.0 / width
        v = 1.0 / (1.0 / spec.f_mm - focus_d / 1000.0) if focus_d > 0 else spec.f_mm
        g = camera_down(90, spec.facing != "front", accel)
        m = PlaneModel.for_image(width, height, v * 1000.0 / pitch_um, g)
        cal = self.calibration.get(spec.id, {})
        source = "focus_model"
        m.gravity_down, m.from_image, m.pose_moved_deg = g, False, math.nan  # type: ignore[attr-defined]
        m.pose_stale = m.cal_limit = m.height_used = None  # type: ignore[attr-defined]
        if "lens" in cal:
            lens = cal["lens"]
            m.f, m.k1, m.k2 = lens["f_px"] * width / lens["width"], lens["k1"], lens["k2"]
        if "pose" in cal:  # Calibration.applyPose: the image normal, turned as gravity turned, unless stale
            g0, g1 = unit(cal["pose"]["gravity_ref"]), unit(g)
            m.pose_moved_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(g0, g1))))))  # type: ignore
            m.pose_stale = pose_stale(m.pose_moved_deg)  # type: ignore[attr-defined]
            if m.pose_stale is None:  # type: ignore[attr-defined]
                m.down = rotate_like(g0, g1, unit(cal["pose"]["normal"]))
                m.from_image = True  # type: ignore[attr-defined]
        for h in cal.get("heights", []):
            if focus_matches(h["focus_d"], focus_d):
                source = self.apply_height(m, h, g)
        if source == "focus_model":
            m.height_mm = 1000.0 / focus_d * m.down[2] if focus_d > 0 else math.nan
        m.source = source  # type: ignore[attr-defined]
        return m

    @staticmethod
    def apply_height(m: PlaneModel, h: dict[str, Any], g) -> str:
        """Calibration.applyHeight (G-SCALE-4): a height applies only on the plane model it was measured on; returns
        the scale source."""
        m.height_mm = h["height_mm"]
        frm, spread = h.get("plane_from"), h.get("spread")
        m.height_used = {"run_id": h.get("run_id"), "focus_d": h["focus_d"], "plane_from": frm,  # type: ignore
                         "spread": spread}

        def height_stale() -> None:  # Calibration.heightStale: an in-app height belongs to the pose it was made at
            moved = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(unit(h["gravity_ref"]), unit(g)))))))
            if math.isnan(m.pose_moved_deg):  # type: ignore[attr-defined]
                m.pose_moved_deg = moved  # type: ignore[attr-defined]
            if m.pose_stale is None:  # type: ignore[attr-defined]
                m.pose_stale = pose_stale(moved)  # type: ignore[attr-defined]
        if frm == "gravity":  # the gravity-normal plane, whatever image pose is stored
            m.from_image, m.pose_stale, m.pose_moved_deg = False, None, math.nan  # type: ignore[attr-defined]
            m.down = g  # the twin always has gravity at capture
            if "gravity_ref" in h:
                height_stale()
            m.cal_limit = gravity_spread_limit(spread)  # type: ignore[attr-defined]
            return "ruler_calibration"
        if frm == "image" and not m.from_image and m.pose_stale is None:  # type: ignore[attr-defined]
            m.cal_limit = "calibrated on the image plane, and no image pose applies"  # type: ignore[attr-defined]
        if "gravity_ref" in h:
            height_stale()
        return "image_calibration" if m.from_image else "ruler_calibration"  # type: ignore[attr-defined]

    # -- helpers -------------------------------------------------------------------------------
    def provenance(self) -> dict[str, Any]:
        return {"twin": True, "profile": self.device.profile.root.name, "world": self.world.to_dict(),
                "generator": "holoscope.twin_app", "counts_as_phone_measurement": False}

    def path(self, name: str) -> str:
        return self.files_dir.rstrip("/") + "/" + name

    def write_json(self, name: str, obj: dict[str, Any]) -> None:
        text = json.dumps(obj, separators=(",", ":"), default=float)
        self.device.vfs.write(self.path(name) + ".tmp", text.encode())
        self.device.vfs.rename(self.path(name) + ".tmp", self.path(name))

    def camera(self, ex: dict[str, Any]) -> tuple[Any, Any]:
        cam_id = str(ex.get("camera", "0"))
        spec = CamSpec.from_profile(self.device.profile, cam_id)
        return spec, Camera(spec, self.world, Rig(self.world))

    def controls(self, ex: dict[str, Any]) -> dict[str, Any]:
        focus_d = float(ex.get("focus_d", -1))
        exposure_us = int(ex.get("exposure_us", -1))
        iso = int(ex.get("iso", -1))
        manual_exposure = exposure_us > 0 and iso > 0
        return {"focus_d": focus_d, "af_auto": focus_d < 0, "exposure_us": exposure_us if manual_exposure else -1,
                "iso": iso if manual_exposure else -1, "torch": str(ex.get("torch", "false")).lower() == "true",
                "zoom": float(ex.get("zoom", 1.0)), "flicker_hz": 50}

    def expose(self, cam: Any, c: dict[str, Any], t: float) -> tuple[int, int]:
        if c["exposure_us"] > 0:
            return c["exposure_us"] * 1000, c["iso"]
        exp_ns, iso = cam.auto_exposure(cam.illuminance(t, c["torch"]))
        if exp_ns >= 10_000_000:  # anti-flicker (CameraController): whole 10 ms mains half-periods when long enough
            exp_ns = int(round(exp_ns / 10_000_000)) * 10_000_000
        return exp_ns, iso

    def camera_json(self, spec: Any) -> dict[str, Any]:
        size = f"{spec.width}x{spec.height}"
        choice: dict[str, Any] = {}
        for i, r in enumerate(self.ranking()):  # CameraController.choice
            if r["id"] == spec.id:
                choice = {"source": r["source"], "object_pixel_um": r["object_pixel_um"], "evidence": r["evidence"],
                          "rank": i}
        return {"id": spec.id, "preview": size, "photo": size, "photo_jpeg": False, "config_level": 0, "notes": [],
                "choice": choice}

    def ranking(self) -> list[dict[str, Any]]:
        """CameraChooser.rank with the measured table: tier, then the measured object pixel where the table has the
        camera, else the one its characteristics give at its closest focus."""
        out = []
        for cid in self.device.camera_ids():
            try:
                s = CamSpec.from_profile(self.device.profile, cid)
            except KeyError:
                continue
            closest = object_pixel_um(s, s.min_focus_true_d - s.focus_bias_d)
            closest_v = None if math.isnan(closest) else closest
            m = self.measured.get(cid)
            out.append({"id": cid, "tier": 0 if s.facing == "back" else 3, "closest_object_pixel_um": closest_v,
                        "object_pixel_um": m["object_pixel_um"] if m else closest_v,
                        "source": "measured" if m else "characteristics", "evidence": m["evidence"] if m else None})
        out.sort(key=lambda r: (r["tier"], math.inf if r["object_pixel_um"] is None else r["object_pixel_um"]))
        return out

    # -- entry point ---------------------------------------------------------------------------
    def run(self, intent: Intent) -> None:
        ex = intent.extras
        action = str(ex.get("action", ""))
        run_id = str(ex.get("run_id", "interactive"))
        self.log("I", TAG, f"run {run_id} action={action}")
        rep = report_skeleton(run_id, action)
        rep["sim3d_twin"] = self.provenance()
        self.device.vfs.mkdir(self.files_dir, parents=True)
        try:
            if action not in ACTIONS:
                rep["status"] = "failed"
                rep["warnings"].append("unknown action")
            else:
                getattr(self, "do_" + action)(ex, rep)
                rep["status"] = "ok"
        except ActionFailed as e:
            rep["status"] = "failed"
            rep["warnings"].append(str(e))
        except Exception as e:  # MainActivity: a failed action still writes its report
            rep["status"] = "failed"
            rep["warnings"].append(f"{type(e).__name__}: {e}")
            self.log("E", TAG, f"run {run_id} failed: {e!r}")
        self.write_json(f"report_{run_id}.json", rep)

    # -- actions -------------------------------------------------------------------------------
    def do_probe(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        spec = ex.get("measured")
        if spec is not None:  # MainActivity.runProbe: store the measured table before ranking
            evidence = ex.get("measured_evidence")
            rep["params"].update({"measured": spec, "measured_evidence": evidence})
            if str(spec).strip() == "clear":
                self.measured = {}
            else:
                if not evidence or not str(evidence).strip():
                    raise ValueError("measured needs measured_evidence")
                table = parse_measured(str(spec))
                cams = self.device_info()[0]["cameras"]
                unknown = [k for k in table if k not in cams]
                if unknown:
                    raise ValueError(f"no camera {unknown[0]}")
                ev = str(evidence).strip().replace("|", "/")
                self.measured = {k: {"object_pixel_um": v, "evidence": ev} for k, v in table.items()}
        dev, ranking = self.device_info()
        name = f"device_{rep['run_id']}.json"
        self.write_json(name, dev)
        rep["files"]["device"] = name
        # The activity opens the best camera at launch; probe does not wait for it, so a cold start reports {}.
        rep["camera"] = self.camera_json(CamSpec.from_profile(self.device.profile, ranking[0]["id"])) if ranking else {}
        rep["camera_ranking"] = ranking
        rep["native"] = False
        rep["png_compressed"] = True

    def device_info(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """DeviceInfo.device and CameraChooser's ranking (with the measured table)."""
        cams = {}
        for cid in self.device.camera_ids():
            try:
                s = CamSpec.from_profile(self.device.profile, cid)
            except KeyError:
                continue
            cams[cid] = {"id": cid, "facing": s.facing, "focal_length_mm": s.f_mm, "aperture": s.f_number,
                         "min_focus_diopters": s.min_focus_true_d - s.focus_bias_d,
                         "pixel_array": [s.width, s.height], "pixel_pitch_um": s.pitch_mm * 1000.0,
                         "ois": s.ois, "flash": s.facing == "back", "manual_sensor": True, "raw": False}
        ranking = self.ranking()
        dev = {"schema": "holoscope.device/1", "manufacturer": "sim3d", "model": self.device.profile.model,
               "sdk": 28, "cameras": cams, "chosen_camera": ranking[0]["id"] if ranking else None}
        return dev, ranking

    def do_record(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        self.record(ex, rep, led=False)

    def do_led_interleave(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        self.record(ex, rep, led=True)

    def record(self, ex: dict[str, Any], rep: dict[str, Any], led: bool) -> None:
        """CaptureRecord: N analysis frames at held controls with the IMU; led lights request 0 of each period."""
        spec0, _ = self.camera(ex)
        spec = analysis_spec(spec0)
        cam = Camera(spec, self.world, Rig(self.world))
        frames = max(1, int(ex.get("frames", 200 if led else 100)))
        period = flash_period(int(ex.get("period", FLASH_PERIOD_DEFAULT))) if led else 0
        imu = flag(ex, "imu", True)
        anti_flicker = flag(ex, "anti_flicker", True)
        tm = ex.get("tonemap")
        linear = led if tm is None else str(tm).lower() == "linear"
        torch = not led and flag(ex, "torch", False)
        c = self.controls(ex)
        dist_mm = float(self.world["distance_m"]) * 1000.0
        # held: the requested exposure, else the live view's last (auto, anti-flicker) one; the requested focus, else
        # where autofocus left it
        true_d, reported_d = cam.af_focus(dist_mm, None if c["focus_d"] < 0 else c["focus_d"])
        t0 = self.device.boottime_s()
        exp_ns, iso = self.expose(cam, {**c, "torch": False}, t0)
        applied_ns = min(anti_flicker_ns(exp_ns, 50 if anti_flicker else 0), spec.exposure_max_ns)
        us = exp_ns / 1000.0
        rep["params"].update({"frames": frames, "period": period, "imu": imu,
                              "tonemap": "linear" if linear else "default", "tonemap_supported": True,
                              "exposure_us": int(us) if us.is_integer() else us,
                              "applied_exposure_us": applied_ns / 1000.0, "iso": iso, "focus_d": reported_d,
                              "anti_flicker": anti_flicker, "torch": torch})
        rep["camera"] = self.camera_json(spec0)
        if led and spec0.facing != "back":
            raise ActionFailed("led interleave refused: this camera has no flash unit")
        run = rep["run_id"]
        name = f"capture_{run}.mcap"
        mode = "interleave" if led else "torch" if torch else "off"
        session = {"schema": "holoscope.session/1", "mode": rep["action"], "run_id": run,
                   "controls": {"flash": {"mode": mode, "period": period}, "exposure_ns": applied_ns, "iso": iso,
                                "focus_d": reported_d, "tonemap": "linear" if linear else "default",
                                "flicker_hz": 50 if anti_flicker else 0},
                   "size": f"{spec.width}x{spec.height}"}
        frame_ns = max(cam.frame_duration_ns(applied_ns), int(1e9 / spec.stream_fps_cap))
        settle = int(round(RECORD_SETTLE_S * 1e9 / frame_ns)) if led else 0  # interleave frames before the first
        t_first = t0 + RECORD_SETTLE_S
        t_end = t_first + frames * frame_ns / 1e9
        events: list[tuple[int, SensorEvent]] = []
        if imu:
            ts, gyro, acc = cam.rig.imu(t0, t_end, IMU_RATE_HZ)
            for t, g, a in zip(ts, gyro, acc):
                tn = int(t * 1e9)
                events += [(tn, SensorEvent(tn, SENSOR_GYROSCOPE, 3, tuple(g))),
                           (tn, SensorEvent(tn, SENSOR_ACCELEROMETER, 3, tuple(a))),
                           (tn, SensorEvent(tn, SENSOR_GYROSCOPE_UNCALIBRATED, 3, (*g, 0.0, 0.0, 0.0)))]
        w = CaptureWriter(self.device.vfs.host(self.path(name)), f"holoscope-twin {__version__}",
                          json.dumps(self.device_info()[0]), json.dumps(session), int(t0 * 1e9), {"run_id": run})
        lit_total = sum(1 for j in range(settle) if j % period == 0) if led else 0
        e = 0
        for k in range(frames):
            t_ns = int(t_first * 1e9) + k * frame_ns
            lit = led and (settle + k) % period == 0
            lit_total += lit
            on = torch or lit
            while e < len(events) and events[e][0] <= t_ns:
                w.write_sensor(events[e][1], events[e][0])
                e += 1
            y = cam.capture(t_ns / 1e9, applied_ns, iso, true_d, on)
            if linear:
                y = LINEAR_LUT[y]
            flags = FLAG_MANUAL_EXPOSURE | (FLAG_FOCUS_HELD if spec.af else 0) | (FLAG_OIS_ON if spec.ois else 0)
            if on:
                flags |= FLAG_TORCH | FLAG_FLASH_FIRED | FLAG_LIT_REQUESTED
            h = FrameHeader(t_sensor_ns=t_ns, exposure_ns=applied_ns, frame_duration_ns=frame_ns,
                            rolling_shutter_skew_ns=spec.skew_ns, frame_number=settle + k + 1, iso=iso,
                            focus_distance_diopters=reported_d, focal_length_mm=spec.f_mm, aperture=spec.f_number,
                            width=spec.width, height=spec.height, row_stride=spec.width, pixel_format=1, cfa=255,
                            lens_state=0, white_level=255, flags=flags, payload_bytes=spec.width * spec.height,
                            timestamp_source=1)
            w.write_frame(spec.id, h, y.tobytes(), t_ns)
        for tn, ev in events[e:]:
            w.write_sensor(ev, tn)
        w.close(json.dumps({"frames": frames, "dropped": 0}), int(t_end * 1e9))
        self.sleep(t_end - t0)
        r: dict[str, Any] = {"file": name, "frames_written": frames, "frames_wanted": frames,
                             "sensor_events": len(events), "write_errors": 0, "close_rc": 0, "dropped": 0}
        if led:
            r["led"] = {"period": period, "tally_during_run": {
                "frames": settle + frames, "lit_requested": lit_total, "lit_reported": lit_total,
                "fired_on_lit": lit_total, "fired_on_unlit": 0, "mismatch": 0}, "note": None}
        rep["record"] = r
        rep["files"]["capture"] = name
        rep["timings_ms"]["record_ms"] = (self.device.boottime_s() - t0) * 1000.0

    def do_selftest(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        spec, _ = self.camera(ex)
        rep["camera"] = self.camera_json(spec)
        rep["vulkan"] = {"vulkan": False, "reason": "the twin has no Vulkan device; lavapipe CI covers G-DET-1"}

    def do_photo(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        spec, cam = self.camera(ex)
        c = self.controls(ex)
        if (int(ex.get("exposure_us", -1)) > 0) != (int(ex.get("iso", -1)) > 0):
            rep["warnings"].append("exposure_us and iso go together; auto exposure kept")
        rep["params"].update(c)
        search = str(ex.get("focus_search", "false")).lower() == "true"
        rep["params"]["focus_search"] = search
        rep["camera"] = self.camera_json(spec)
        if not search and not c["af_auto"] and str(ex.get("focus_check", "true")).lower() == "true":
            d_cal = self.calibrated_setting_at(spec.id, self.reported_focus(cam, c))
            if not math.isnan(d_cal):  # G-SCALE-0 (d): checked sharp just before the shot
                self.run_focus_check(spec, cam, c, d_cal)
        self.take_photo(spec, cam, c, search, rep)

    def do_calibrate(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        """MainActivity.runCalibrate: reset, a host-fitted lens, or a truth length on a new photo."""
        spec, cam = self.camera(ex)
        rep["camera"] = self.camera_json(spec)
        cal = self.calibration.setdefault(spec.id, {})
        if str(ex.get("reset", "false")).lower() == "true":
            cal.clear()
            rep["params"]["reset"] = True
        if float(ex.get("f_px", -1)) > 0:
            lens = {"f_px": float(ex["f_px"]), "width": int(ex.get("width", spec.width)),
                    "k1": float(ex.get("k1", 0)), "k2": float(ex.get("k2", 0)), "run_id": rep["run_id"]}
            cal["lens"] = lens
            rep["params"].update({k: lens[k] for k in ("f_px", "width", "k1", "k2")})
        if "nz" in ex:
            if "gz" not in ex:
                raise ValueError("a plane normal needs its gravity gx gy gz")
            n = [float(ex.get(k, 0)) for k in ("nx", "ny", "nz")]
            g = [float(ex.get(k, 0)) for k in ("gx", "gy", "gz")]
            cal["pose"] = {"normal": unit(n), "gravity_ref": unit(g), "run_id": rep["run_id"]}
            rep["params"].update({"normal": n, "gravity_ref": g})
        hmm = float(ex.get("height_mm", -1))
        if hmm > 0:
            fd = float(ex.get("focus_d", -1))
            if fd < 0:
                raise ValueError("height_mm needs the focus setting focus_d it applies at")
            cal["heights"] = [x for x in cal.get("heights", []) if not focus_matches(x["focus_d"], fd)]
            cal["heights"].append({"focus_d": fd, "height_mm": hmm, "run_id": rep["run_id"]})
            rep["params"].update({"height_mm": hmm, "focus_d": fd})
        segs = ex.get("segments")
        if segs is not None:  # G-SCALE-4: drags on the live preview, normalised over its buffer
            dry = str(ex.get("dry_run", "false")).lower() == "true"
            rep["params"].update({"segments": segs, "dry_run": dry})
            c = self.controls(ex)
            dist_mm = float(self.world["distance_m"]) * 1000.0
            _, reported_d = cam.af_focus(dist_mm, None if c["focus_d"] < 0 else c["focus_d"])
            grav = self.gravity()
            m = self.plane(spec, spec.width, spec.height, reported_d, grav["accel_device"])
            unit_model = PlaneModel.from_dict({**m.to_dict(), "height_mm": 1.0})
            drags, px = [], []
            for i, part in enumerate(str(segs).split(";")):
                v = [x.strip() for x in part.split(",")]
                if len(v) != 5:
                    raise ValueError(f"segment {i + 1}: u0,v0,u1,v1,L")
                u0, v0, u1, v1, length_i = (float(x) for x in v)
                a = (u0 * spec.width - 0.5, v0 * spec.height - 0.5)
                b = (u1 * spec.width - 0.5, v1 * spec.height - 0.5)
                px.append(math.hypot(b[0] - a[0], b[1] - a[1]))
                drags.append((length_i, unit_model.distance(a, b), px[-1], reported_d))
            thin = 1000.0 / reported_d * m.down[2] if reported_d > 0 else math.nan
            r = in_app_calibration(drags, not c["af_auto"], thin)
            j = {"accepted": r["accepted"], "dry_run": dry, "reason": r["reason"],
                 "height_mm": None if math.isnan(r["height_mm"]) else r["height_mm"],
                 "spread": None if math.isnan(r["spread"]) else r["spread"],
                 "focus_d": None if math.isnan(r["focus_d"]) else r["focus_d"],
                 "thin_height_mm": None if math.isnan(thin) else thin, "heights_mm": r["heights_mm"],
                 "segment_px": px, "drags": len(drags), "saved": False,
                 "plane_from": "image" if m.from_image else "gravity"}  # type: ignore[attr-defined]
            if r["accepted"] and not dry:
                g = list(m.gravity_down)  # type: ignore[attr-defined]
                cal["heights"] = [x for x in cal.get("heights", []) if not focus_matches(x["focus_d"], r["focus_d"])]
                cal["heights"].append({"focus_d": r["focus_d"], "height_mm": r["height_mm"], "run_id": rep["run_id"],
                                       "gravity_ref": g, "source": "in_app", "drags": len(drags),
                                       "spread": r["spread"], "plane_from": j["plane_from"]})
                j.update({"saved": True, "gravity_ref": g})
            rep["in_app"] = j
            rep["calibration"] = {**cal, "camera": spec.id}
            if not r["accepted"]:  # MainActivity: status failed with the reason, numbers kept under "in_app"
                raise ActionFailed("in-app calibration refused: " + r["reason"])
            return
        length = float(ex.get("length_mm", -1))
        if length > 0:
            pts = [float(ex.get(k, -1)) for k in ("x0", "y0", "x1", "y1")]
            rep["params"].update({"length_mm": length, **dict(zip(("x0", "y0", "x1", "y1"), pts))})
            c = self.controls(ex)
            rep["params"].update({"focus_d": c["focus_d"], "af_auto": c["af_auto"]})
            if c["af_auto"]:
                rep["warnings"].append("calibrating with autofocus: the height applies only at the focus AF chose")
            m, focus_d = self.take_photo(spec, cam, c, False, rep)
            unit_len = PlaneModel.from_dict({**m.to_dict(), "height_mm": 1.0}).distance(pts[:2], pts[2:])
            if not unit_len > 0:
                raise ValueError("segment does not meet the object plane")
            h = length / unit_len
            cal["heights"] = [x for x in cal.get("heights", []) if not focus_matches(x["focus_d"], focus_d)]
            cal["heights"].append({"focus_d": focus_d, "height_mm": h, "run_id": rep["run_id"]})
            rep["calibration"] = {**cal, "camera": spec.id, "new_height_mm": h, "focus_d": focus_d}
            return
        rep["calibration"] = {**cal, "camera": spec.id}

    def take_photo(self, spec: Any, cam: Any, c: dict[str, Any], search: bool, rep: dict[str, Any]):
        t_shutter = self.device.boottime_s()
        dist_mm = float(self.world["distance_m"]) * 1000.0
        if search:
            hi = spec.min_focus_true_d - spec.focus_bias_d  # the camera's LENS_INFO_MINIMUM_FOCUS_DISTANCE
            peak = self.reference_search(cam, c, hi, rep)
            if not math.isnan(peak):
                c["focus_d"] = peak
        true_d, reported_d = cam.af_focus(dist_mm, None if c["focus_d"] < 0 else c["focus_d"])
        t = self.device.boottime_s()
        exp_ns, iso = self.expose(cam, c, t)
        y = cam.capture(t, exp_ns, iso, true_d, c["torch"])
        run = rep["run_id"]
        grav = self.gravity()
        model = self.plane(spec, spec.width, spec.height, reported_d, grav["accel_device"])
        # G-SCALE-0 as ScaleGate decides it; the twin's autofocus always settles, so an AF photo is FOCUSED_LOCKED
        sharp, fc_json = None, None
        if model.height_used is not None:  # type: ignore[attr-defined]  # G-SCALE-0 (d), PhotoSaver.planeFor
            st, d_cal = self.focus_check_state, model.height_used["focus_d"]  # type: ignore[attr-defined]
            sharp = focus_check_limit(st, spec.id, d_cal, reported_d, not c["af_auto"], grav["accel_device"])
            if not c["af_auto"] and st is not None and st["camera"] == spec.id and focus_matches(st["json"]["d_cal"],
                                                                                                   d_cal):
                fc_json = st["json"]
        tier, why = scale_gate(reported_d, not c["af_auto"], AF_FOCUSED_LOCKED,
                               [h["focus_d"] for h in self.calibration.get(spec.id, {}).get("heights", [])],
                               spec.min_focus_true_d - spec.focus_bias_d, False,
                               model.pose_stale or model.cal_limit or sharp)  # type: ignore[attr-defined]
        known = tier == "CALIBRATED"  # a photo records only a measured scale
        umx, umy = ((1000.0 * v for v in model.mm_per_px(model.cx, model.cy)) if known else (math.nan, math.nan))
        um = math.sqrt(umx * umy)
        plane_dict = model.to_dict()
        if not known:
            plane_dict["height_mm"] = None
        flags = (1 if c["torch"] else 0) | (0 if c["af_auto"] else 4) | (64 if c["exposure_us"] > 0 else 0)
        h = FrameHeader(t_sensor_ns=int(t * 1e9), exposure_ns=exp_ns, frame_duration_ns=cam.frame_duration_ns(exp_ns),
                        rolling_shutter_skew_ns=spec.skew_ns, frame_number=1, iso=iso,
                        focus_distance_diopters=reported_d, focal_length_mm=spec.f_mm, aperture=spec.f_number,
                        width=spec.width, height=spec.height, row_stride=spec.width, pixel_format=1, cfa=255,
                        lens_state=0, white_level=255, flags=flags, payload_bytes=spec.width * spec.height,
                        timestamp_source=1)
        meta = {"schema": "holoscope.image/1", "run_id": run, "camera": spec.id, "width": spec.width,
                "height": spec.height, "um_per_px": None if math.isnan(um) else um,
                "um_per_px_x": None if math.isnan(umx) else umx, "um_per_px_y": None if math.isnan(umy) else umy,
                "scale_source": model.source if known else "approx_thin_lens" if tier == "APPROX" else "none",
                "scale_approximate": tier == "APPROX", "scale_unknown_reason": why,
                "tilt_deg": tilt_deg(model.down), "plane_from": "image" if model.from_image else "gravity",
                "pose_moved_deg": None if math.isnan(model.pose_moved_deg) else model.pose_moved_deg,
                "pose_stale_reason": model.pose_stale,  # type: ignore[attr-defined]
                "calibration_height": model.height_used,  # type: ignore[attr-defined]
                "focus_check": fc_json,
                "gravity_down": model.gravity_down, "gravity": grav, "plane_model": plane_dict,
                "focus_diopters": reported_d, "exposure_ns": exp_ns, "iso": iso,
                "focal_length_mm": spec.f_mm, "aperture": spec.f_number, "flags": h.flags,
                "t_sensor_ns": h.t_sensor_ns, "model": self.device.profile.model, "app_version": __version__}
        cap_name, png_name = f"capture_{run}.mcap", f"photo_{run}.png"
        session = {"schema": "holoscope.session/1", "mode": "photo", "run_id": run, "params": c, "image": meta}
        w = CaptureWriter(self.device.vfs.host(self.path(cap_name)), f"holoscope-twin {__version__}",
                          json.dumps({"model": self.device.profile.model}), json.dumps(session), h.t_sensor_ns,
                          {"run_id": run})
        w.write_frame(spec.id, h, y.tobytes(), h.t_sensor_ns)
        w.close(json.dumps({"frames": 1}), h.t_sensor_ns)
        rep["files"]["capture"] = cap_name
        ppm = 1e6 / um if um and not math.isnan(um) else 0.0
        self.device.vfs.write(self.path(png_name), png_gray(y, ppm, {"holoscope": json.dumps(meta)}))
        rep["files"]["png"] = png_name
        rep["image"] = meta
        saved = self.device.boottime_s()
        rep["timings_ms"]["shutter_to_saved_ms"] = (saved - t_shutter) * 1000.0
        return model, reported_d

    def do_focus_search(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        spec, cam = self.camera(ex)
        c = self.controls(ex)
        explicit = "lo" in ex or "hi" in ex  # one pass; without, the reference search over the lens's own range
        hi = float(ex.get("hi", spec.min_focus_true_d - spec.focus_bias_d)) if explicit else \
            spec.min_focus_true_d - spec.focus_bias_d
        lo = float(ex.get("lo", 0.0)) if explicit else 0.0
        n = int(ex.get("n", COARSE_STEPS)) if explicit else COARSE_STEPS
        rep["params"].update({"lo": lo, "hi": hi, "n": n, "fine_steps": 0 if explicit else FINE_STEPS})
        rep["camera"] = self.camera_json(spec)
        t0 = self.device.boottime_s()
        if explicit:
            self.search(cam, c, lo, hi, n, spec.min_focus_true_d - spec.focus_bias_d, rep)
        else:
            self.reference_search(cam, c, hi, rep)
        rep["timings_ms"]["search_ms"] = (self.device.boottime_s() - t0) * 1000.0

    def start_offset(self, cam: Any, c: dict[str, Any]) -> float:
        """CameraController.focusSearch: reported minus requested focus at a manual setting, 0 from autofocus."""
        return 0.0 if c["af_auto"] or c["focus_d"] < 0 else self.reported_focus(cam, c) - c["focus_d"]

    def score_steps(self, cam: Any, c: dict[str, Any], steps: list[float],
                    offset: float) -> tuple[list[float], list[float], int]:
        """CameraController's focus search (G-SCALE-0 (d)): a frame at each step counts only if its reported focus is
        within SAMPLE_TOL of the step plus the start offset (FocusSearch.settled); x is that reported focus. The twin's
        lens does not move, so every frame is STATIONARY and later than its request; one frame per step, and a step
        whose frame is not settled is dropped. Returns (reported focus, score) of each kept step, and the dropped
        count."""
        dist_mm = float(self.world["distance_m"]) * 1000.0
        xs, scores, dropped = [], [], 0
        for d in steps:
            true_d, reported_d = cam.af_focus(dist_mm, d)
            t = self.device.boottime_s()
            exp_ns, iso = self.expose(cam, c, t)
            score = modified_laplacian_score(cam.capture(t, exp_ns, iso, true_d, c["torch"]))
            if abs(reported_d - (d + offset)) <= SAMPLE_TOL + 1e-6:
                xs.append(reported_d)
                scores.append(score)
            else:
                dropped += 1
        return xs, scores, dropped

    def calibrated_setting_at(self, camera_id: str, d: float) -> float:
        """MainActivity.calibratedSettingAt: the calibrated focus setting within FOCUS_MATCH_D of d, or NaN."""
        for h in self.calibration.get(camera_id, {}).get("heights", []):
            if focus_matches(h["focus_d"], d):
                return h["focus_d"]
        return math.nan

    def reported_focus(self, cam: Any, c: dict[str, Any]) -> float:
        """MainActivity.reportedFocus: the focus distance the lens reports at the manual setting."""
        return float(cam.af_focus(float(self.world["distance_m"]) * 1000.0, c["focus_d"])[1])

    def run_focus_check(self, spec: Any, cam: Any, c: dict[str, Any], d_cal: float) -> dict[str, Any]:
        """MainActivity.runFocusCheck (G-SCALE-0 (d)): bracket, judge, store where the plane model reads it."""
        at = self.reported_focus(cam, c)
        bias = at - c["focus_d"]  # the lens is driven by requested settings, d_cal is a reported distance
        xs, scores, _ = self.score_steps(cam, c, focus_check_bracket(d_cal - bias), bias)
        j = focus_check(d_cal, at, xs, scores)
        self.focus_check_state = {"camera": spec.id, "accel": self.gravity()["accel_device"], "json": j}
        return j

    def do_focus_check(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        spec, cam = self.camera(ex)
        c = self.controls(ex)
        rep["camera"] = self.camera_json(spec)
        if c["af_auto"]:
            raise ActionFailed("a focus check needs a manual focus: give focus_d")
        d, rd = c["focus_d"], self.reported_focus(cam, c)
        given, at = float(ex.get("d_cal", math.nan)), self.calibrated_setting_at(spec.id, rd)
        d_cal = given if not math.isnan(given) else at if not math.isnan(at) else rd
        rep["params"].update({"focus_d": d, "d_cal": d_cal})
        rep["focus_check"] = self.run_focus_check(spec, cam, c, d_cal)

    def sweep(self, cam: Any, c: dict[str, Any], lo: float, hi: float, n: int,
              offset: float) -> tuple[float, list, list, int]:
        """CameraController.focusSearch: steps [lo, hi] from a start offset, fits the peak of the kept steps."""
        n = max(2, n)
        steps = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
        xs, scores, dropped = self.score_steps(cam, c, steps, offset)
        return parabola_peak(xs, scores), xs, scores, dropped

    @staticmethod
    def search_json(peak: float, xs: list, scores: list, dropped: int, at_end: bool,
                    coarse: tuple | None = None) -> dict[str, Any]:
        o = {"peak_diopters": None if math.isnan(peak) else peak, "steps": xs, "scores": scores,
             "dropped_steps": dropped, "at_range_end": at_end}
        if coarse is not None:
            o.update({"coarse_steps": coarse[0], "coarse_scores": coarse[1]})
        return o

    def search(self, cam: Any, c: dict[str, Any], lo: float, hi: float, n: int, min_focus_d: float,
               rep: dict[str, Any]) -> float:
        peak, xs, scores, dropped = self.sweep(cam, c, lo, hi, n, self.start_offset(cam, c))
        at_end = at_range_end(xs, scores, lo, hi, min_focus_d)
        rep["focus_search"] = self.search_json(peak, xs, scores, dropped, at_end)
        if at_end:
            rep["warnings"].append("best focus at the end of the lens's range: no focus peak")
        return peak

    def reference_search(self, cam: Any, c: dict[str, Any], hi: float, rep: dict[str, Any]) -> float:
        """MainActivity.referenceSearch (G-SCALE-0 (d)): COARSE_STEPS over the lens's range [0, hi], then FINE_STEPS
        across fine_range of the best coarse step; the peak is the fine pass's."""
        cp, cx, cs, cdrop = self.sweep(cam, c, 0.0, hi, COARSE_STEPS, self.start_offset(cam, c))
        if math.isnan(cp):
            at_end = at_range_end(cx, cs, 0.0, hi, hi)
            rep["focus_search"] = self.search_json(cp, cx, cs, cdrop, at_end, (cx, cs))
            if at_end:
                rep["warnings"].append("best focus at the end of the lens's range: no focus peak")
            return cp
        lo2, hi2 = fine_range(cx[int(np.argmax(cs))], hi)  # around the best coarse step
        # the fine pass starts from the manual setting the coarse pass parked the lens at
        park = cam.af_focus(float(self.world["distance_m"]) * 1000.0, cp)[1] - cp
        peak, xs, scores, dropped = self.sweep(cam, c, lo2, hi2, FINE_STEPS, park)
        at_end = at_range_end(xs, scores, lo2, hi2, hi)
        rep["focus_search"] = self.search_json(peak, xs, scores, dropped, at_end, (cx, cs))
        if at_end:
            rep["warnings"].append("best focus at the end of the lens's range: no focus peak")
        return peak

    def do_live_bench(self, ex: dict[str, Any], rep: dict[str, Any]) -> None:
        from .gates.live import summarize, read_rows_text

        spec, cam = self.camera(ex)
        c = self.controls(ex)
        seconds = int(ex.get("seconds", 60))
        peaking = str(ex.get("peaking", "true")).lower() == "true"
        fit = str(ex.get("fit_surface", "true")).lower() == "true"
        rep["params"].update({"pacing": False, "exposure_us": c["exposure_us"], "fit_surface": fit, "seconds": seconds,
                              "peaking": peaking, "preview": f"{spec.width}x{spec.height}",
                              "present_timestamps": True, "egl_timestamp_support": EGL_TIMESTAMP_SUPPORT})
        rep["camera"] = self.camera_json(spec)
        exp_ns, _ = self.expose(cam, c, self.device.boottime_s())
        frame_ns = max(cam.frame_duration_ns(exp_ns), int(1e9 / spec.stream_fps_cap))
        n = int(seconds * 1e9 / frame_ns)
        seed = int(self.world.get("seed", 1))
        rows = live_rows(n, int(self.device.boottime_s() * 1e9), frame_ns, exp_ns / 1e6,
                         np.random.default_rng([seed, n]))
        text = LIVE_HEADER + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows)
        name = f"live_{rep['run_id']}.csv"
        self.device.vfs.write(self.path(name), text.encode())
        rep["files"]["live_csv"] = name
        rep["live"] = {**summarize(read_rows_text(text)), "surface": f"{spec.height}x{spec.width}" if fit else ""}
        self.sleep(min(seconds, 2))
