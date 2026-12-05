#!/usr/bin/env python3
"""Capture the G-UX evidence (docs/gates/UX.md) from a phone: for portrait and landscape, start the app, then dump the
window hierarchy and take a screenshot in each audited state (live, sheet expanded, each mode selected), finding the
controls to tap by their content descriptions. The phone's rotation setting is read first and restored at the end.

    python android/ci/ux_audit.py OUT_DIR [-s SERIAL] [--states live,sheet,modes] [--orientations portrait,landscape]

Then judge with ``python -m holoscope.gates.ux OUT_DIR``. Needs adb on PATH; touches nothing outside the app except
the rotation lock, which it restores.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from holoscope.gates.ux import MODES, SHEET_HANDLE_DESC, first_grid_cell, grid_lattice, parse_dump  # noqa: E402

PKG = "io.github.foadsf.holoscope"
ROT = {"portrait": 0, "landscape": 1}


class Adb:
    def __init__(self, serial: str | None):
        self.base = ["adb"] + (["-s", serial] if serial else [])

    def sh(self, cmd: str, check: bool = True) -> str:
        r = subprocess.run(self.base + ["shell", cmd], capture_output=True, text=True, timeout=60)
        if check and r.returncode != 0:
            raise RuntimeError(f"{cmd}: {r.stderr or r.stdout}")
        return r.stdout.strip()

    def out(self, cmd: str) -> bytes:
        return subprocess.run(self.base + ["exec-out", cmd], capture_output=True, timeout=60, check=True).stdout


def dump(adb: Adb, out: Path, key: str, tries: int = 4) -> str:
    xml = ""
    for _ in range(tries):
        adb.sh("rm -f /sdcard/hs_ux_dump.xml", check=False)
        msg = adb.sh("uiautomator dump /sdcard/hs_ux_dump.xml", check=False)
        xml = adb.out("cat /sdcard/hs_ux_dump.xml").decode("utf-8", "replace")
        if xml.startswith("<?xml"):
            break
        print(f"  dump retry ({msg})")
        time.sleep(1)
    adb.sh("rm -f /sdcard/hs_ux_dump.xml", check=False)
    (out / f"{key}.xml").write_text(xml, encoding="utf-8")
    # markers in the app's log tag around the screenshot, so a judge can tell what a logged view showed in it
    adb.sh(f'log -p i -t holoscope.ui "capture begin {key}"', check=False)
    (out / f"{key}.png").write_bytes(adb.out("screencap -p"))
    adb.sh(f'log -p i -t holoscope.ui "capture end {key}"', check=False)
    print(f"  {key}: {len(xml)} B xml")
    return xml


def tap_desc(adb: Adb, xml: str, prefix: str) -> bool:
    if not xml.startswith("<?xml"):
        print(f"  no dump to find '{prefix}' in")
        return False
    nodes, _ = parse_dump(xml)
    hit = [n for n in nodes if n.interactive and n.desc.startswith(prefix)]
    if not hit:
        print(f"  no control '{prefix}'")
        return False
    b = hit[0].bounds
    adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(1.2)
    return True


def vibrations(adb: Adb) -> list[str]:
    """Lines of `dumpsys vibrator_manager` that name the app (recent vibrations carry the requesting package)."""
    out = adb.sh("dumpsys vibrator_manager", check=False)
    return [ln.strip() for ln in out.splitlines() if PKG in ln]


def phone_time(adb: Adb) -> datetime.datetime:
    return datetime.datetime.strptime(adb.sh("date +%Y-%m-%dT%H:%M:%S.%N")[:26], "%Y-%m-%dT%H:%M:%S.%f")


def created(entry: str, year: int) -> datetime.datetime | None:
    m = re.search(r"createTime: (\d\d-\d\d \d\d:\d\d:\d\d\.\d+)", entry)
    return datetime.datetime.strptime(f"{year}-{m.group(1)}", "%Y-%m-%d %H:%M:%S.%f") if m else None


def haptic_after(adb: Adb, before: list[str], t0: datetime.datetime, wait_s: float) -> dict[str, object]:
    """Wait up to wait_s for a new vibration entry of the app; its delay from t0 on the phone's clock."""
    end = time.time() + wait_s
    new: list[str] = []
    while time.time() < end and not new:
        time.sleep(0.5)
        new = [x for x in vibrations(adb) if x not in before]
    delays = [(created(x, t0.year) - t0).total_seconds() for x in new if created(x, t0.year)]
    return {"t0_phone": t0.isoformat(), "new_entries": new, "delay_s": delays}


def haptics(adb: Adb, out: Path) -> None:
    """G-UX-8: shutter tap, manual-focus lock (AF -> MF) and focus-search lock; one app vibration entry each."""
    log: dict[str, object] = {"haptic_feedback_enabled": adb.sh("settings get system haptic_feedback_enabled",
                                                                 check=False)}
    xml = dump(adb, out, "haptics-live_portrait")
    before, t0 = vibrations(adb), phone_time(adb)
    tap_desc(adb, xml, "Shutter")
    log["shutter"] = haptic_after(adb, before, t0, 3)
    time.sleep(3)  # let the photo finish saving
    tap_desc(adb, xml, "Camera settings")
    sheet = dump(adb, out, "haptics-sheet_portrait")
    before, t0 = vibrations(adb), phone_time(adb)
    tap_desc(adb, sheet, "Focus mode: auto")  # locks manual focus where the lens is
    log["focus_lock_manual"] = haptic_after(adb, before, t0, 3)
    sheet = dump(adb, out, "haptics-sheet-mf_portrait")
    tap_desc(adb, sheet, "Focus mode: manual")  # back to AF
    time.sleep(1)
    before, t0 = vibrations(adb), phone_time(adb)
    tap_desc(adb, sheet, "Find focus")
    log["focus_lock_search"] = haptic_after(adb, before, t0, 40)
    log["focus_lock_search"]["note"] = "delay counts from the tap; the lock comes at the end of the search"  # type: ignore[index]
    tap_desc(adb, sheet, "Hide camera settings")
    (out / "haptics.json").write_text(json.dumps(log, indent=1) + "\n")
    for k in ("shutter", "focus_lock_manual", "focus_lock_search"):
        print(f"  haptics {k}: {log[k]['delay_s']}")  # type: ignore[index]

def sensor_rotation(adb: Adb) -> tuple[int | None, list[str]]:
    """Rotation the platform's orientation sensor proposes (dumpsys window), with the lines it came from."""
    out = adb.sh("dumpsys window", check=False)
    lines = [ln.strip() for ln in out.splitlines()
             if re.search(r"mLastSensorRotation|mProposedRotation|mCurrentRotation|mSensorRotation", ln)]
    for pat in (r"mLastSensorRotation=(-?\d)", r"mProposedRotation=(-?\d)", r"mSensorRotation=(-?\d)"):
        m = re.search(pat, out)
        if m and int(m.group(1)) >= 0:
            return int(m.group(1)) * 90, lines
    return None, lines


def phone_stamp(adb: Adb) -> str:
    """Phone time in logcat -T format."""
    return adb.sh("date '+%m-%d %H:%M:%S.000'")


def last_line(adb: Adb, needle: str) -> str | None:
    lines = [ln.strip() for ln in adb.sh("logcat -d -s holoscope.ui", check=False).splitlines() if needle in ln]
    return lines[-1] if lines else None


def orientation_run(adb: Adb, out: Path, bench_s: int) -> None:
    """G-UX-9: real gravity with the lock on and off, then four forced rotations; settings restored in finally."""
    before = {"accelerometer_rotation": adb.sh("settings get system accelerometer_rotation", check=False),
              "user_rotation": adb.sh("settings get system user_rotation", check=False),
              "fixed_to_user_rotation": adb.sh("cmd window fixed-to-user-rotation", check=False)}
    log: dict[str, object] = {"settings_before": before, "sensor_rotation": {}, "sensor_lines": {}, "scale_bar": {}}
    print("  settings before:", before)
    try:
        # A: lock on (portrait), real gravity.
        adb.sh("cmd window user-rotation lock 0")
        adb.sh(f"am force-stop {PKG}")
        log["persisted_before"] = adb.sh(f"run-as {PKG} cat shared_prefs/ui.xml", check=False)
        t_start = phone_stamp(adb)
        adb.sh(f"am start -W -n {PKG}/.MainActivity")
        # Baseline for C only once the camera has opened for the first time (it can take > 10 s).
        for _ in range(60):
            if "opened" in adb.sh(f"logcat -d -s holoscope -T '{t_start}'", check=False):
                break
            time.sleep(1)
        time.sleep(3)
        t_base = phone_stamp(adb)
        log["t_base"] = t_base
        rot, lines = sensor_rotation(adb)
        log["sensor_rotation"]["phys-lockon"], log["sensor_lines"]["phys-lockon"] = rot, lines  # type: ignore[index]
        log.setdefault("orient_line", {})["phys-lockon"] = last_line(adb, "orient g=")  # type: ignore[index]
        dump(adb, out, "phys-lockon")
        if bench_s > 0:  # D: live rate in the stand's orientation, lock on
            adb.sh(f"am start -n {PKG}/.MainActivity --es action live_bench --es run_id ux9-bench "
                   f"--ei seconds {bench_s}")
            time.sleep(bench_s + 6)
            d = f"/sdcard/Android/data/{PKG}/files"
            (out / "report_ux9-bench.json").write_bytes(adb.out(f"cat {d}/report_ux9-bench.json"))
            (out / "live_ux9-bench.csv").write_bytes(adb.out(f"cat {d}/live_ux9-bench.csv"))
        # A: lock off.
        adb.sh("cmd window user-rotation free")
        time.sleep(4)
        rot, lines = sensor_rotation(adb)
        log["sensor_rotation"]["phys-lockoff"], log["sensor_lines"]["phys-lockoff"] = rot, lines  # type: ignore[index]
        log["orient_line"]["phys-lockoff"] = last_line(adb, "orient g=")  # type: ignore[index]
        dump(adb, out, "phys-lockoff")
        # B: four forced rotations.
        adb.sh("cmd window fixed-to-user-rotation enabled")
        for r in (0, 90, 180, 270):
            adb.sh(f"cmd window user-rotation lock {r // 90}")
            time.sleep(5)
            dump(adb, out, f"rot-{r}")
            # The app logs a line only when the drawn bar changes, so the latest line is the bar on screen now.
            log["scale_bar"][f"rot-{r}"] = last_line(adb, "scale_bar")  # type: ignore[index]
        # C: no activity recreate, no camera reopen since the app started.
        ev = adb.sh(f"logcat -b events -d -T '{t_base}'", check=False)
        log["new_activity_creates"] = sum(1 for ln in ev.splitlines() if "am_create_activity" in ln and PKG in ln)
        app = adb.sh(f"logcat -d -s holoscope -T '{t_base}'", check=False)
        log["new_camera_opens"] = sum(1 for ln in app.splitlines() if " opened " in ln or ln.rstrip().endswith("opened"))
        log["opened_lines"] = [ln for ln in app.splitlines() if "opened" in ln]
    finally:
        fixed = before["fixed_to_user_rotation"].strip().lower()
        adb.sh(f"cmd window fixed-to-user-rotation {'enabled' if 'enabled' in fixed else 'disabled' if 'disabled' in fixed else 'default'}",
               check=False)
        # Put user_rotation back first, then free rotation if it was free: "free" alone leaves the last locked value.
        adb.sh(f"cmd window user-rotation lock {before['user_rotation'].strip() or 0}", check=False)
        if before["accelerometer_rotation"].strip() == "1":
            adb.sh("cmd window user-rotation free", check=False)
        log["settings_after"] = {"accelerometer_rotation": adb.sh("settings get system accelerometer_rotation", check=False),
                                 "user_rotation": adb.sh("settings get system user_rotation", check=False),
                                 "fixed_to_user_rotation": adb.sh("cmd window fixed-to-user-rotation", check=False)}
        print("  settings after:", log["settings_after"])
        (out / "orient.json").write_text(json.dumps(log, indent=1) + "\n")


def opened_lines(adb: Adb) -> list[str]:
    """The app's camera-open log lines in the whole buffer, oldest first."""
    return [ln.strip() for ln in adb.sh("logcat -d -s holoscope", check=False).splitlines() if ": opened " in ln]


def creates(adb: Adb) -> list[str]:
    return [ln.strip() for ln in adb.sh("logcat -b events -d", check=False).splitlines()
            if "am_create_activity" in ln and PKG in ln]


class LogStream:
    """`adb logcat` followed live into a file, so nothing is lost when the phone's ring buffer wraps."""

    def __init__(self, adb: Adb, args: list[str], path: Path):
        self.path = path
        self.fh = open(path, "wb")
        self.p = subprocess.Popen(adb.base + ["logcat", "-T", "1"] + args, stdout=self.fh,
                                  stderr=subprocess.DEVNULL)

    def lines(self) -> list[str]:
        self.fh.flush()
        return self.path.read_text(encoding="utf-8", errors="replace").splitlines()

    def last(self, needle: str) -> str | None:
        hit = [ln.strip() for ln in self.lines() if needle in ln]
        return hit[-1] if hit else None

    def stop(self) -> None:
        self.p.terminate()
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()
        self.fh.close()


def g11_run(adb: Adb, out: Path, bench_s: int, on_start=None) -> None:
    """G-UX-11: pin states (lock on, lock off), Auto with gravity, Auto with the system lock (user_rotation 3 and 1),
    persistence across a restart and a live bench; every setting restored in finally, the pin left on Auto."""
    before = {"accelerometer_rotation": adb.sh("settings get system accelerometer_rotation", check=False),
              "user_rotation": adb.sh("settings get system user_rotation", check=False),
              "fixed_to_user_rotation": adb.sh("cmd window fixed-to-user-rotation", check=False)}
    log: dict[str, object] = {"settings_before": before, "states": {}}
    states: dict[str, dict[str, object]] = log["states"]  # type: ignore[assignment]
    print("  settings before:", before)
    pin_desc = "Screen orientation"

    app_log = LogStream(adb, ["-s", "holoscope:I", "holoscope.ui:I"], out / "logcat_app.txt")
    ev_log = LogStream(adb, ["-b", "events"], out / "logcat_events.txt")

    def shot(key: str) -> str:
        time.sleep(3)
        xml = dump(adb, out, key)
        states[key] = {"scale_bar": app_log.last("scale_bar"), "orient": app_log.last("orient g="),
                       "source": app_log.last("orient source=")}
        return xml

    def opens() -> list[str]:
        return [ln.strip() for ln in app_log.lines() if ": opened " in ln]

    def creates() -> list[str]:
        return [ln.strip() for ln in ev_log.lines() if "am_create_activity" in ln and PKG in ln]

    def tap_pin(xml: str) -> None:
        tap_desc(adb, xml, pin_desc)

    try:
        log["persisted_before"] = adb.sh(f"run-as {PKG} cat shared_prefs/ui.xml", check=False)
        adb.sh("cmd window user-rotation lock 0")
        adb.sh(f"am force-stop {PKG}")
        time.sleep(1)
        n_open0 = len(opens())  # a stale line from before the restart may lead the stream
        adb.sh(f"am start -W -n {PKG}/.MainActivity")
        for _ in range(60):  # the first camera open can take more than 10 s
            if len(opens()) > n_open0:
                break
            time.sleep(1)
        time.sleep(2)
        if on_start:
            on_start()
        base_opens, base_creates = opens(), creates()
        log["first_open"] = base_opens[n_open0:]
        log["t_base"] = phone_stamp(adb)
        xml = shot("auto-lock0")
        for lock in ("lockon", "lockoff"):
            if lock == "lockoff":
                adb.sh("cmd window user-rotation free")
                xml = shot("auto-lockoff-pre")
            for p in (0, 90, 180, 270):
                tap_pin(xml)
                xml = shot(f"pin{p}-{lock}")
            tap_pin(xml)  # back to Auto
            if lock == "lockoff":
                xml = shot("gravity-auto-lockoff")
        for ur in (3, 1):
            adb.sh(f"cmd window user-rotation lock {ur}")
            xml = shot(f"lock{ur}")
        if bench_s > 0:
            adb.sh("cmd window user-rotation lock 3")
            time.sleep(3)
            adb.sh(f"am start -n {PKG}/.MainActivity --es action live_bench --es run_id ux11-bench "
                   f"--ei seconds {bench_s}")
            time.sleep(bench_s + 6)
            d = f"/sdcard/Android/data/{PKG}/files"
            (out / "report_ux11-bench.json").write_bytes(adb.out(f"cat {d}/report_ux11-bench.json"))
            (out / "live_ux11-bench.csv").write_bytes(adb.out(f"cat {d}/live_ux11-bench.csv"))
        now_opens, now_creates = opens(), creates()
        log["opened_after_base"] = now_opens[len(base_opens):]
        log["new_camera_opens"] = len(now_opens) - len(base_opens)
        log["creates_after_base"] = now_creates[len(base_creates):]
        log["new_activity_creates"] = len(now_creates) - len(base_creates)
        # Persistence: pin 90, restart, first dump.
        xml = (out / "lock1.xml").read_text(encoding="utf-8")
        adb.sh("cmd window user-rotation lock 0")
        xml = shot("auto-before-persist")
        tap_pin(xml)
        xml = shot("persist-pin0")
        tap_pin(xml)
        time.sleep(2)
        adb.sh(f"am force-stop {PKG}")
        adb.sh(f"am start -W -n {PKG}/.MainActivity")
        time.sleep(4)
        if on_start:
            on_start()
        xml = shot("persist-pin90")
        for _ in range(3):  # 180, 270, Auto
            tap_pin(xml)
            xml = shot("persist-cleanup")
    finally:
        app_log.stop()
        ev_log.stop()
        fixed = before["fixed_to_user_rotation"].strip().lower()
        adb.sh(f"cmd window fixed-to-user-rotation {'enabled' if 'enabled' in fixed else 'disabled' if 'disabled' in fixed else 'default'}",
               check=False)
        # Put user_rotation back first, then free rotation if it was free: "free" alone leaves the last locked value.
        adb.sh(f"cmd window user-rotation lock {before['user_rotation'].strip() or 0}", check=False)
        if before["accelerometer_rotation"].strip() == "1":
            adb.sh("cmd window user-rotation free", check=False)
        log["persisted_after"] = adb.sh(f"run-as {PKG} cat shared_prefs/ui.xml", check=False)
        log["settings_after"] = {"accelerometer_rotation": adb.sh("settings get system accelerometer_rotation", check=False),
                                 "user_rotation": adb.sh("settings get system user_rotation", check=False),
                                 "fixed_to_user_rotation": adb.sh("cmd window fixed-to-user-rotation", check=False)}
        print("  settings after:", log["settings_after"])
        (out / "g11.json").write_text(json.dumps(log, indent=1) + "\n")


def tap_any(adb: Adb, xml: str, prefix: str) -> bool:
    """Taps the first node whose content description starts with prefix, interactive or not (grid cells)."""
    if not xml.startswith("<?xml"):
        return False
    nodes, _ = parse_dump(xml)
    hit = [n for n in nodes if n.desc.startswith(prefix)]
    if not hit:
        print(f"  no node '{prefix}'")
        return False
    b = hit[0].bounds
    adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(2)
    return True


def light_on(adb: Adb, out: Path) -> None:
    """Turns the app's own light (the flash LED as a torch) on through the settings sheet, for a dark bench."""
    xml = dump(adb, out, "light-sheet")
    if tap_desc(adb, xml, "Camera settings"):
        xml = dump(adb, out, "light-sheet")
        tap_desc(adb, xml, "Light, off")
        # Focus peaking and zebra paint over a torch-lit bench; the image comparisons need the plain picture.
        for overlay in ("Peaking, on", "Zebra, on"):
            xml = dump(adb, out, "light-sheet")
            tap_desc(adb, xml, overlay)
        xml = dump(adb, out, "light-sheet")
        tap_desc(adb, xml, "Hide camera settings")
        time.sleep(1)


def p12_run(adb: Adb, out: Path, light: bool = False) -> None:
    """G-UX-12: one photo of the bench through the app (so the gallery button shows it), G-UX-11's states, then the
    gallery grid and that photo full screen. Settings are read and restored inside g11_run."""
    d = f"/sdcard/Android/data/{PKG}/files"
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(8)
    adb.sh(f"rm -f {d}/report_ux12-photo.json", check=False)
    adb.sh(f"am start -n {PKG}/.MainActivity --es action photo --es run_id ux12-photo"
           + (" --ez torch true --ez focus_search true" if light else ""))
    for _ in range(90):  # a focus search first takes up to about 15 s
        if adb.sh(f"ls {d}/report_ux12-photo.json", check=False).endswith("report_ux12-photo.json"):
            break
        time.sleep(1)
    time.sleep(2)
    (out / "report_ux12-photo.json").write_bytes(adb.out(f"cat {d}/report_ux12-photo.json"))
    g11_run(adb, out, 0, on_start=(lambda: light_on(adb, out)) if light else None)
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(4)
    xml = dump(adb, out, "live-gallery")
    if tap_desc(adb, xml, "Gallery"):
        time.sleep(2)
        xml = dump(adb, out, "gallery")
        nodes, _ = parse_dump(xml)
        cell = first_grid_cell(nodes)  # the photo just taken is the newest, the grid's first cell
        if cell:
            adb.sh(f"input tap {(cell[0] + cell[2]) // 2} {(cell[1] + cell[3]) // 2}")
            time.sleep(4)
            dump(adb, out, "gallery-viewer")
            adb.sh("input keyevent 4")
            time.sleep(1)
        adb.sh("input keyevent 4")
        time.sleep(1)


def g20_listing(adb: Adb) -> dict[str, list[int]]:
    """Every file in the app's folder: name -> [mtime s, size]."""
    d = f"/sdcard/Android/data/{PKG}/files"
    txt = adb.sh(f"cd {d} && stat -c '%Y %s %n' *", check=False)
    out = {}
    for ln in txt.splitlines():
        p = ln.split(" ", 2)
        if len(p) == 3 and p[0].isdigit():
            out[p[2]] = [int(p[0]), int(p[1])]
    return out


def g20_super_res(n: str) -> bool:
    """G-UX-20c: a super-res result (#71) is a capture; its single-frame comparison is not."""
    return n.startswith("sr_") and n.endswith(".png") and not n.endswith("_single.png")


def g20_run(adb: Adb, out: Path) -> None:
    """G-UX-20: the folder and each photo's report, then the gallery by its button (grid, first cell), the test
    toggle (grid-all, first cell), the app's log and the folder again. Nothing on the phone is changed."""
    d = f"/sdcard/Android/data/{PKG}/files"
    before = g20_listing(adb)
    reports: dict[str, str | None] = {}
    for n in sorted(before):
        if (n.startswith(("photo_", "stitch_")) and n.endswith((".png", ".jpg"))) or g20_super_res(n):
            # G-UX-20b: the run id, then with trailing _parts removed, longest first: a derived image
            # (photo_<run>_hdr.png) follows the report of the run that made it
            run, r = n[n.index("_") + 1:n.rindex(".")], None
            while run:
                if f"report_{run}.json" in before:
                    r = f"report_{run}.json"
                    break
                run = run[:run.rindex("_")] if "_" in run else ""
            reports[n] = adb.sh(f"cat {d}/{r}", check=False) if r else None
    adb.sh(f"am force-stop {PKG}")
    adb.sh("logcat -c", check=False)
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(6)
    xml = dump(adb, out, "live", tries=10)
    if tap_desc(adb, xml, "Gallery"):
        for key, toggle in (("grid", None), ("grid-all", "Show test captures")):
            if toggle:
                if not tap_any(adb, xml, toggle):
                    break
            else:
                time.sleep(3)
            xml = dump(adb, out, key, tries=10)
            cell = first_grid_cell(parse_dump(xml)[0]) if xml.startswith("<?xml") else None
            if cell:
                adb.sh(f"input tap {(cell[0] + cell[2]) // 2} {(cell[1] + cell[3]) // 2}")
                time.sleep(3)
                dump(adb, out, key.replace("grid", "viewer"), tries=10)
                adb.sh("input keyevent 4")
                time.sleep(1.5)
                xml = dump(adb, out, f"{key}-back", tries=10)
        adb.sh("input keyevent 4")
        time.sleep(1)
    (out / "log.txt").write_text(adb.sh("logcat -d -v time -s holoscope.ui:I", check=False), encoding="utf-8")
    after = g20_listing(adb)
    (out / "g20.json").write_text(json.dumps({"before": before, "after": after, "reports": reports}, indent=1)
                                  + "\n", encoding="utf-8")


def g13_run(adb: Adb, out: Path) -> None:
    """G-UX-13: the gallery from Live by its button, then the first cell node in tree order tapped. No inferred
    bounds: a cell missing from the tree is not tapped in its place. No system setting is changed."""
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(6)
    xml = dump(adb, out, "live")
    if not tap_desc(adb, xml, "Gallery"):
        return
    time.sleep(2)
    lat = grid_lattice(dump(adb, out, "gallery"))
    b = lat.get("first_bounds")
    if b:
        adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
        time.sleep(4)
        dump(adb, out, "gallery-viewer")
        adb.sh("input keyevent 4")
        time.sleep(1)
    adb.sh("input keyevent 4")
    time.sleep(1)
_FOCUS_D = re.compile(r"(\d+\.\d\d) D")


def focus_readout_d(xml: str) -> float | None:
    """The reported focus in diopters from the screen's focus readout ("118 mm · 8.50 D")."""
    if not xml.startswith("<?xml"):
        return None
    for n in parse_dump(xml)[0]:
        m = _FOCUS_D.search(n.text)
        if m and "/px" not in n.text:
            return float(m.group(1))
    return None


def set_focus_d(adb: Adb, out: Path, target: float, tol: float = 0.02, steps: int = 8) -> dict[str, object]:
    """G-UX-14 (amended before run 4): manual focus at 	arget diopters with the sheet's Focus slider (which turns
    AF off), read back from the focus readout until within 	ol. The sheet is left closed."""
    log: list[list[float]] = []
    xml = dump(adb, out, "focus-set", tries=10)
    if not tap_desc(adb, xml, SHEET_HANDLE_DESC):
        return {"ok": False, "error": "no sheet", "steps": log}
    xml = dump(adb, out, "focus-set", tries=10)
    bar = [n for n in parse_dump(xml)[0] if n.cls == "android.widget.SeekBar" and n.desc.startswith("Focus")] \
        if xml.startswith("<?xml") else []
    if not bar:
        return {"ok": False, "error": "no Focus slider", "steps": log}
    b = bar[0].bounds
    y = (b[1] + b[3]) // 2
    x = (b[0] + b[2]) // 2
    ok = False
    for _ in range(steps):
        adb.sh(f"input tap {x} {y}")
        time.sleep(1.5)
        xml = dump(adb, out, "focus-set", tries=10)
        d = focus_readout_d(xml)
        log.append([x, d if d is not None else float("nan")])
        if d is None:
            break
        if abs(d - target) <= tol:
            ok = True
            break
        pts = [p for p in log if p[1] == p[1]]
        if len(pts) >= 2 and pts[-1][1] != pts[-2][1]:
            (x0, d0), (x1, d1) = pts[-2], pts[-1]
            x = round(x1 + (target - d1) * (x1 - x0) / (d1 - d0))
        else:  # one point: focus is roughly proportional to the slider position from its left end
            x = round(b[0] + (x - b[0]) * target / d) if d > 0 else x
        x = max(b[0] + 1, min(b[2] - 1, x))
    tap_desc(adb, xml, "Hide camera settings")
    return {"ok": ok, "target_d": target, "tol_d": tol, "steps": log}


def g14_run(adb: Adb, out: Path, light: bool = False, focus_d: float | None = None) -> None:
    """G-UX-14: focus search (or, from run 4, the calibrated focus set by hand), Measure, then a zoom change by the
    sheet's slider; no measure handle is touched."""
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(6)
    if light:
        light_on(adb, out)
    if focus_d is not None:
        res = set_focus_d(adb, out, focus_d)
        (out / "focus_set.json").write_text(json.dumps(res, indent=1) + "\n")
        if not res["ok"]:
            print(f"  focus not set: {res}")
            return
    else:
        xml = dump(adb, out, "focus-sheet", tries=10)
        if tap_desc(adb, xml, SHEET_HANDLE_DESC):
            xml = dump(adb, out, "focus-sheet", tries=10)
            tap_any(adb, xml, "Find focus")
            time.sleep(20)  # a focus search takes up to about 15 s
            xml = dump(adb, out, "focus-sheet", tries=10)
            tap_desc(adb, xml, "Hide camera settings")
    xml = dump(adb, out, "live", tries=10)
    if not tap_desc(adb, xml, "Measure"):
        return
    time.sleep(3 - 1.2)  # tap_desc already waited 1.2 s
    dump(adb, out, "measure", tries=10)
    for key in ("sheet-z1", "sheet-z2"):
        xml = dump(adb, out, "pre-" + key, tries=10)
        if not tap_desc(adb, xml, SHEET_HANDLE_DESC):
            return
        xml = dump(adb, out, key, tries=10)
        if key == "sheet-z2":
            nodes, _ = parse_dump(xml)
            bar = [n for n in nodes if n.cls == "android.widget.SeekBar" and n.desc.startswith("Zoom")]
            if not bar:
                print("  no Zoom slider")
                return
            b = bar[0].bounds
            y = (b[1] + b[3]) // 2
            adb.sh(f"input swipe {b[0] + 2} {y} {(b[0] + b[2]) // 2} {y} 600")
            time.sleep(1)
            xml = dump(adb, out, key, tries=10)
        tap_desc(adb, xml, "Hide camera settings")
        time.sleep(2 - 1.2)
        dump(adb, out, "zoom1" if key == "sheet-z1" else "zoom2", tries=10)


def set_pin(adb: Adb, out: Path, want: str) -> bool:
    """Cycles the pin chip (Auto, 0, 90, 180, 270) until its content description names `want`."""
    for _ in range(6):
        xml = dump(adb, out, "pin", tries=6)
        if not xml.startswith("<?xml"):
            return False
        nodes, _ = parse_dump(xml)
        chip = [n for n in nodes if n.desc.startswith("Screen orientation")]
        if not chip:
            return False
        if want in chip[0].desc:
            return True
        b = chip[0].bounds
        adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
        time.sleep(1.5)
    return False


def g15_run(adb: Adb, out: Path) -> None:
    """G-UX-15: at pins 0/90/180/270, Live (scale bar, level) and the open sheet; the Peaking toggle tapped twice.
    The app's light and overlays are restored at the end, and the pin goes back to Auto."""
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(6)
    adb.sh("logcat -c", check=False)
    light_on(adb, out)
    xml = dump(adb, out, "focus-sheet", tries=6)
    if tap_desc(adb, xml, SHEET_HANDLE_DESC):
        xml = dump(adb, out, "focus-sheet", tries=6)
        tap_any(adb, xml, "Find focus")
        time.sleep(20)  # a focus search takes up to about 15 s
        xml = dump(adb, out, "focus-sheet", tries=10)
        tap_desc(adb, xml, "Hide camera settings")
    for pin in (0, 90, 180, 270):
        if not set_pin(adb, out, f"pinned at {pin} degrees"):
            print(f"  pin {pin} not set")
            continue
        time.sleep(2)
        xml = dump(adb, out, f"live-pin{pin}", tries=10)
        (out / f"log-pin{pin}.txt").write_bytes(adb.out("logcat -d -v time -s holoscope.ui:I"))
        if not tap_desc(adb, xml, SHEET_HANDLE_DESC):
            continue
        time.sleep(1)
        xml = dump(adb, out, f"sheet-pin{pin}", tries=10)
        for k in (1, 2):
            if not tap_any(adb, xml, "Peaking"):
                break
            xml = dump(adb, out, f"peak{k}-pin{pin}", tries=10)
        tap_desc(adb, xml, "Hide camera settings")
    set_pin(adb, out, "automatic")
    # light_on switched the light on and peaking and zebra off: put them back
    xml = dump(adb, out, "restore", tries=6)
    if tap_desc(adb, xml, SHEET_HANDLE_DESC):
        for ctl in ("Light, on", "Peaking, off", "Zebra, off"):
            xml = dump(adb, out, "restore", tries=6)
            tap_desc(adb, xml, ctl)
        xml = dump(adb, out, "restore", tries=6)
        tap_desc(adb, xml, "Hide camera settings")


def set_focus_inf(adb: Adb, out: Path) -> dict[str, object]:
    """G-UX-16: manual focus at infinity (the Focus slider's left end), read back as "Focus ∞" on the readout."""
    xml = dump(adb, out, "focus-set", tries=10)
    if not tap_desc(adb, xml, SHEET_HANDLE_DESC):
        return {"ok": False, "error": "no sheet"}
    xml = dump(adb, out, "focus-set", tries=10)
    bar = [n for n in parse_dump(xml)[0] if n.cls == "android.widget.SeekBar" and n.desc.startswith("Focus")] \
        if xml.startswith("<?xml") else []
    if not bar:
        return {"ok": False, "error": "no Focus slider"}
    b = bar[0].bounds
    y = (b[1] + b[3]) // 2
    adb.sh(f"input swipe {(b[0] + b[2]) // 2} {y} {b[0] + 1} {y} 600")
    time.sleep(1.5)
    xml = dump(adb, out, "focus-set", tries=10)
    texts = [n.text for n in parse_dump(xml)[0]] if xml.startswith("<?xml") else []
    ok = any(t.startswith("Focus ∞") for t in texts)
    tap_desc(adb, xml, "Hide camera settings")
    return {"ok": ok, "target": "infinity", "readouts": [t for t in texts if "Focus" in t][:3]}


G16_HINT = "Tap for what the scale means"


def g16_run(adb: Adb, out: Path) -> None:
    """G-UX-16: first-run card, its dismissal and a restart; then the card from the readout at infinity, 9.0 D and the
    calibrated 8.5 D. Only the app's own onboarding preference is removed; the calibration is never touched."""
    adb.sh(f"am force-stop {PKG}")
    adb.sh(f"run-as {PKG} rm -f shared_prefs/onboarding.xml", check=False)
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(5)
    xml = dump(adb, out, "first", tries=10)
    if tap_any(adb, xml, "Got it"):
        dump(adb, out, "dismissed", tries=10)
    adb.sh(f"am force-stop {PKG}")
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(6)
    dump(adb, out, "restarted", tries=10)
    try:
        for key, setter in (("inf", lambda: set_focus_inf(adb, out)),
                            ("approx", lambda: set_focus_d(adb, out, 9.0, 0.1)),
                            ("cal", lambda: set_focus_d(adb, out, 8.5))):
            res = setter()
            (out / f"focus_{key}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
            time.sleep(2)
            xml = dump(adb, out, f"pre-{key}", tries=10)
            if tap_hint(adb, xml):
                xml = dump(adb, out, f"card-{key}", tries=10)
                tap_hint(adb, xml)  # close it again
    finally:
        # the manual focus turned autofocus off: switch it back on
        xml = dump(adb, out, "restore-af", tries=10)
        if tap_desc(adb, xml, SHEET_HANDLE_DESC):
            xml = dump(adb, out, "restore-af", tries=10)
            tap_desc(adb, xml, "Focus mode: manual")
            xml = dump(adb, out, "restore-af", tries=10)
            tap_desc(adb, xml, "Hide camera settings")


G19_DRAG = (150, 250)  # view px added to the end point handle


def g19_run(adb: Adb, out: Path) -> None:
    """G-UX-19: Measure after a plain start (autofocus): the readout (m1), then after a drag of the end point (m2).
    The calibration is never touched."""
    adb.sh(f"am force-stop {PKG}")
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(8)
    xml = dump(adb, out, "live", tries=10)
    if not tap_desc(adb, xml, "Measure mode"):
        return
    time.sleep(3)
    xml = dump(adb, out, "m1", tries=10)
    nodes = parse_dump(xml)[0] if xml.startswith("<?xml") else []
    end = [n.bounds for n in nodes if n.desc == "Measure end point"]
    drag = {"from": None, "to": None}
    if end:
        b = end[0]
        x0, y0 = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
        x1, y1 = x0 + G19_DRAG[0], y0 + G19_DRAG[1]
        drag = {"from": [x0, y0], "to": [x1, y1]}
        adb.sh(f"input swipe {x0} {y0} {x1} {y1} 800")
        time.sleep(2)
    (out / "drag.json").write_text(json.dumps(drag) + "\n")
    dump(adb, out, "m2", tries=10)


def tap_hint(adb: Adb, xml: str) -> bool:
    """Taps the scale readout, found by the end of its content description."""
    if not xml.startswith("<?xml"):
        return False
    hit = [n for n in parse_dump(xml)[0] if n.desc.endswith(G16_HINT)]
    if not hit:
        return False
    b = hit[0].bounds
    adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(1.5)
    return True


G17_SENDS = (("probe", ""), ("probe", ""), ("probe", ""), ("live_bench", " --ei seconds 10"), ("probe", ""))


def g17_refused(adb: Adb, out: Path, mark, files: str) -> None:
    """G-UX-17 'camera refused' (amended before its first run): the camera service refuses the app (uid state idle);
    photo, focus_search and a bench are sent one after another, each waiting for its report up to 75 s; the uid state
    is reset in finally, then a bench must stream again. Writes refused.json."""
    log: dict[str, object] = {"sends": []}

    def send_wait(tag: str, action: str, extra: str) -> None:
        rid = f"g17-{datetime.datetime.now():%Y%m%d-%H%M%S}-{tag}"
        mark(f"refused-{tag}")
        t0 = time.monotonic()
        adb.sh(f"am start -n {PKG}/.MainActivity --es action {action} --es run_id {rid}{extra}", check=False)
        rep, after = "", None
        while time.monotonic() - t0 < 75:
            time.sleep(1)
            rep = adb.sh(f"cat {files}/report_{rid}.json", check=False)
            if rep.startswith("{"):
                after = round(time.monotonic() - t0, 1)
                break
        log["sends"].append({"tag": tag, "action": action, "run_id": rid, "report_after_s": after,  # type: ignore
                             "report": rep if rep.startswith("{") else None})
        (out / "refused.json").write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    try:
        mark("refused-start")
        r = subprocess.run(adb.base + ["shell", f"cmd media.camera set-uid-state {PKG} idle"], capture_output=True,
                           text=True, timeout=30)
        log["set_uid_state"] = {"rc": r.returncode, "out": (r.stdout + r.stderr).strip()[:300]}
        time.sleep(2)
        for tag, action, extra in (("ph", "photo", ""), ("fs", "focus_search", ""),
                                   ("lv", "live_bench", " --ei seconds 5")):
            send_wait(tag, action, extra)
    finally:
        r = subprocess.run(adb.base + ["shell", f"cmd media.camera reset-uid-state {PKG}"], capture_output=True,
                           text=True, timeout=30)
        log["reset_uid_state"] = {"rc": r.returncode, "out": (r.stdout + r.stderr).strip()[:300]}
        mark("refused-reset")
        (out / "refused.json").write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    time.sleep(5)
    send_wait("after", "live_bench", " --ei seconds 5")
    mark("refused-end")


def g17_run(adb: Adb, out: Path) -> None:
    """G-UX-17: five intents to the running app, then Home and back, then screen off and on. The app log and the event
    log are streamed; `marks.json` records each stream's line count at every step, so the judge splits the logs there."""
    app_log = LogStream(adb, ["-s", "holoscope:I", "holoscope.ui:I"], out / "logcat_app.txt")
    ev_log = LogStream(adb, ["-b", "events"], out / "logcat_events.txt")
    marks: list[dict[str, object]] = []

    def mark(name: str) -> None:
        marks.append({"step": name, "app": len(app_log.lines()), "events": len(ev_log.lines()), "t": phone_stamp(adb)})
        (out / "marks.json").write_text(json.dumps(marks, indent=1) + "\n")

    def opens() -> int:
        return sum(": opened " in ln for ln in app_log.lines())

    def wait_open(n0: int, limit_s: int) -> None:
        for _ in range(limit_s):
            if opens() > n0:
                return
            time.sleep(1)

    try:
        adb.sh(f"am force-stop {PKG}")
        time.sleep(1)
        mark("start")
        n0 = opens()
        adb.sh(f"am start -W -n {PKG}/.MainActivity")
        wait_open(n0, 60)
        time.sleep(3)
        mark("first-open")
        files = f"/sdcard/Android/data/{PKG}/files"
        ids = []
        for i, (action, extra) in enumerate(G17_SENDS):
            rid = f"g17-{datetime.datetime.now():%Y%m%d-%H%M%S}-{i}"
            ids.append(rid)
            mark(f"send{i}")
            adb.sh(f"am start -n {PKG}/.MainActivity --es action {action} --es run_id {rid}{extra}")
            time.sleep(4)
        time.sleep(15)
        mark("intents-end")
        reports = {rid: adb.sh(f"cat {files}/report_{rid}.json", check=False) for rid in ids}
        (out / "reports.json").write_text(json.dumps(reports, indent=1) + "\n")
        # camera taken while paused (amended before its first run): the phone's camera app over the running app
        res = adb.sh("cmd package resolve-activity --brief -a android.media.action.STILL_IMAGE_CAMERA", check=False)
        cam_act = res.splitlines()[-1].strip() if res else ""
        mark("cam-start")
        adb.sh(f"am start -n {cam_act}" if "/" in cam_act else "am start -a android.media.action.STILL_IMAGE_CAMERA",
               check=False)
        time.sleep(5)
        raw = adb.sh("dumpsys media.camera", check=False)
        (out / "dumpsys_camera.raw").write_text(raw, encoding="utf-8")
        events = [ln.strip() for ln in raw.splitlines() if re.search(r"\b(CONNECT|DISCONNECT|EVICT)\b", ln)]
        (out / "camera_events.json").write_text(json.dumps({"camera_activity": cam_act, "events": events}, indent=1)
                                                + "\n")
        time.sleep(5)
        mark("cam-return")
        adb.sh(f"am start -n {PKG}/.MainActivity")
        time.sleep(5)
        rid = f"g17-{datetime.datetime.now():%Y%m%d-%H%M%S}-cam"
        mark("cam-bench")
        adb.sh(f"am start -n {PKG}/.MainActivity --es action live_bench --ei seconds 5 --es run_id {rid}")
        rep = ""
        for _ in range(30):
            time.sleep(1)
            rep = adb.sh(f"cat {files}/report_{rid}.json", check=False)
            if rep.startswith("{"):
                break
        (out / "report_cam.json").write_text(json.dumps({rid: rep}, indent=1) + "\n")
        mark("cam-end")
        g17_refused(adb, out, mark, files)
        adb.sh("input keyevent KEYCODE_HOME")
        mark("home")
        time.sleep(5)
        mark("return")
        n0 = opens()
        adb.sh(f"am start -n {PKG}/.MainActivity")
        wait_open(n0, 20)
        time.sleep(3)
        mark("return-end")
        mark("sleep")
        adb.sh("input keyevent KEYCODE_SLEEP")
        time.sleep(5)
        mark("wake")
        n0 = opens()
        adb.sh("input keyevent KEYCODE_WAKEUP")
        wait_open(n0, 20)
        time.sleep(3)
        mark("wake-end")
        dump(adb, out, "live", tries=10)
    finally:
        adb.sh("input keyevent KEYCODE_WAKEUP", check=False)
        time.sleep(1)
        app_log.stop()
        ev_log.stop()


def g18_locate(adb: Adb, out: Path, marks: tuple | None = None) -> dict[str, object]:
    """The focus and the drags for G-UX-18, found again on the bench in view: a photo with the app's focus search, the
    rulers in it (holoscope.calib.locate_rulers) and three drags (plan_drags) on the first ruler that meets
    g18_ruler_problems' limits. ``usable`` says whether one did; nothing from an earlier bench is used."""
    from holoscope.calib import locate_rulers, luma, plan_drags, prior_mm_per_px
    from holoscope.gates.ux import g18_ruler_problems
    from holoscope.pngio import read_png

    files = f"/sdcard/Android/data/{PKG}/files"
    res: dict[str, object] = {"usable": False}
    adb.sh(f"rm -f {files}/report_g18loc.json", check=False)
    adb.sh(f"am start -n {PKG}/.MainActivity --es action photo --es run_id g18loc --ez focus_search true")
    for _ in range(90):  # a focus search takes up to about 15 s
        if adb.sh(f"ls {files}/report_g18loc.json", check=False).endswith("report_g18loc.json"):
            break
        time.sleep(1)
    time.sleep(2)
    raw = adb.out(f"cat {files}/report_g18loc.json")
    (out / "report_g18loc.json").write_bytes(raw)
    try:
        rep = json.loads(raw)
        png = rep["files"]["png"]
        peak = float(rep["focus_search"]["peak_diopters"])
        preview_w = int(str(rep["camera"]["preview"]).split("x")[0])
    except (ValueError, KeyError, TypeError) as e:
        res["error"] = f"no photo or focus peak in the report: {e}"
        return res
    photo = out / png
    photo.write_bytes(subprocess.run(adb.base + ["exec-out", f"cat {files}/{png}"], capture_output=True,
                                     timeout=120).stdout)
    img, _, text = read_png(photo)
    meta = json.loads(text["holoscope"])
    mpp = prior_mm_per_px(meta["focus_diopters"], meta["plane_model"]["f"])
    found = locate_rulers(luma(img), mpp, marks=marks)
    res.update({"marks": marks, "photo": png, "focus_peak_d": peak, "preview_width": preview_w, "prior_mm_per_px": mpp,
                "rulers": [{k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in r.items() if k != "ruler"}
                           for r in found]})
    if not found:
        res["error"] = "no ruler found"
        return res
    tried = []
    for r in found:  # the first ruler, in locate_rulers' order, that can serve
        plan = plan_drags(r, img.shape[1], img.shape[0], preview_w)
        why = g18_ruler_problems(r, plan) if plan.get("lengths_mm") else ["no ticks inside the frame margin"]
        tried.append(why)
        if not why:
            res.update({"plan": plan, "ruler": len(tried) - 1, "tried": tried, "usable": True})
            return res
    res["tried"] = tried
    return res


class G18Session:
    """What the G-UX-18 and -18b captures share: the app's log, the run's g18.json, the stored calibration's hash, the
    last report, the buffer-to-screen mapping the overlay logs, moving a Measure handle onto a buffer point, the
    length control, and a set of drags ending in "Check"."""

    def __init__(self, adb: Adb, out: Path) -> None:
        self.adb, self.out = adb, out
        self.files = f"/sdcard/Android/data/{PKG}/files"
        self.app_log = LogStream(adb, ["-s", "holoscope:I", "holoscope.ui:I"], out / "logcat_app.txt")
        self.info: dict[str, object] = {}

    def save_info(self) -> None:
        (self.out / "g18.json").write_text(json.dumps(self.info, indent=1, ensure_ascii=False) + "\n",
                                           encoding="utf-8")

    def cal_hash(self) -> str:
        raw = subprocess.run(self.adb.base + ["exec-out", f"run-as {PKG} cat shared_prefs/calibration.xml"],
                             capture_output=True, timeout=30).stdout
        return hashlib.sha256(raw).hexdigest() + f" ({len(raw)} B)"

    def last_report(self, after: int, action: str = "calibrate") -> dict[str, object] | None:
        for ln in reversed(self.app_log.lines()[after:]):
            m = re.search(r"report_(\S+)\.json written", ln)
            if m:
                txt = self.adb.sh(f"cat {self.files}/report_{m.group(1)}.json", check=False)
                try:
                    d = json.loads(txt)
                except ValueError:
                    return None
                return d if d.get("action") == action else None
        return None

    def geo(self) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]] | None:
        for ln in reversed(self.app_log.lines()):
            m = re.search(r"measure geo o=([-\d.]+),([-\d.]+) ex=([-\d.]+),([-\d.]+) ey=([-\d.]+),([-\d.]+)", ln)
            if m:
                v = [float(x) for x in m.groups()]
                return (v[0], v[1]), (v[2], v[3]), (v[4], v[5])
        return None

    @staticmethod
    def screen(g, u: float, v: float) -> tuple[int, int]:
        (ox, oy), (xx, xy), (yx, yy) = g
        return round(ox + u * (xx - ox) + v * (yx - ox)), round(oy + u * (xy - oy) + v * (yy - oy))

    def move(self, xml: str, desc: str, buf: tuple[float, float]) -> str:
        hit = [n for n in parse_dump(xml)[0] if n.desc == desc] if xml.startswith("<?xml") else []
        if not hit:
            print(f"  no handle '{desc}'")
            return xml
        g = self.geo()  # the latest mapping: the image area moves if the panel's height changes (run 3)
        if g is None:
            print("  no geometry logged")
            return xml
        target = self.screen(g, *buf)
        b = hit[0].bounds
        self.adb.sh(f"input swipe {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2} {target[0]} {target[1]} 900")
        time.sleep(1.2)
        return dump(self.adb, self.out, "move", tries=10)

    def set_length(self, xml: str, mm: int) -> str:
        for _ in range(40):
            nodes = parse_dump(xml)[0] if xml.startswith("<?xml") else []
            cur = next((int(m.group(1)) for n in nodes for m in [re.match(r"Length (\d+) mm$", n.desc)] if m), None)
            if cur is None or cur == mm:
                return xml
            d = mm - cur
            step = ("Length 5 mm longer" if d >= 5 else "Length 1 mm longer" if d > 0 else
                    "Length 5 mm shorter" if d <= -5 else "Length 1 mm shorter")
            tap_desc(self.adb, xml, step)
            xml = dump(self.adb, self.out, "length", tries=10)
        return xml

    def drags_and_check(self, key: str, start: tuple[float, float], ends: list[tuple[float, float]],
                        entered: list[int], named: list[int]) -> None:
        """Drags from ``start`` to each end with its entered length, then "Check"; dumps ``key``-start, -drag1.. and
        ``key``. ``named`` are the drags' planned lengths, recorded with what was entered."""
        if self.geo() is None:
            self.info[key] = {"error": "no geometry logged"}
            return
        xml = dump(self.adb, self.out, f"{key}-start", tries=10)
        xml = self.move(xml, "Measure start point", start)
        for i, (end, mm) in enumerate(zip(ends, entered), 1):
            xml = self.move(xml, "Measure end point", end)
            xml = self.set_length(xml, mm)
            tap_desc(self.adb, xml, "Add drag")
            xml = dump(self.adb, self.out, f"{key}-drag{i}", tries=10)
        n0 = len(self.app_log.lines())
        tap_desc(self.adb, xml, "Check")
        time.sleep(2)
        dump(self.adb, self.out, key, tries=10)
        self.info[key] = {"lengths": {str(L): mm for L, mm in zip(named, entered)}, "report": self.last_report(n0),
                          "ends_logged": [ln for ln in self.app_log.lines() if "measure a=" in ln][-3:]}
        self.save_info()

    def open_panel(self) -> str:
        """From the running app: Measure mode, then "Calibrate scale"; returns the "panel" dump."""
        xml = dump(self.adb, self.out, "live", tries=10)
        tap_desc(self.adb, xml, "Measure mode")
        time.sleep(2)
        xml = dump(self.adb, self.out, "measure", tries=10)
        tap_desc(self.adb, xml, "Calibrate scale")
        time.sleep(1.5)
        return dump(self.adb, self.out, "panel", tries=10)

    def close_and_card(self) -> None:
        """Cancel, Live mode, and the scale card opened and closed by its readout."""
        xml = dump(self.adb, self.out, "close", tries=10)
        tap_desc(self.adb, xml, "Cancel")
        xml = dump(self.adb, self.out, "close", tries=10)
        tap_desc(self.adb, xml, "Live mode")
        time.sleep(1.5)
        xml = dump(self.adb, self.out, "pre-card", tries=10)
        hit = [n for n in parse_dump(xml)[0] if n.desc.endswith("Tap for what the scale means")] \
            if xml.startswith("<?xml") else []
        if hit:
            b = hit[0].bounds
            self.adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
            time.sleep(1.5)
            dump(self.adb, self.out, "card", tries=10)
            self.adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
            time.sleep(1)

    def finish(self, restore_af: bool) -> None:
        self.info["calibration_after"] = self.cal_hash()
        self.save_info()
        xml = dump(self.adb, self.out, "restore-af", tries=10)
        tap_desc(self.adb, xml, "Live mode")
        if restore_af:  # the manual focus turned autofocus off: switch it back on
            xml = dump(self.adb, self.out, "restore-af", tries=10)
            if tap_desc(self.adb, xml, SHEET_HANDLE_DESC):
                xml = dump(self.adb, self.out, "restore-af", tries=10)
                tap_desc(self.adb, xml, "Focus mode: manual")
                xml = dump(self.adb, self.out, "restore-af", tries=10)
                tap_desc(self.adb, xml, "Hide camera settings")
        self.app_log.stop()


def g18_run(adb: Adb, out: Path, marks: tuple | None = None) -> None:
    """G-UX-18: Measure mode's calibration panel, dry runs only. Records the stored calibration's hash before and after,
    the focus and drags found on the bench in view (g18_locate), a reference dry run by intent, the size hint, an
    accepted and a refused check through the panel, and the card."""
    s = G18Session(adb, out)
    info = s.info
    manual = False
    try:
        adb.sh(f"am start -W -n {PKG}/.MainActivity")
        time.sleep(6)
        info["calibration_before"] = s.cal_hash()
        loc = g18_locate(adb, out, marks)
        info["locate"] = loc
        s.save_info()
        if not loc["usable"]:
            info["not_measured"] = "the bench in view gives no usable ruler: " + "; ".join(
                [str(loc.get("error", ""))] + [str(w) for w in loc.get("tried", [])])  # type: ignore[union-attr]
            return
        plan: dict = loc["plan"]  # type: ignore[assignment]
        start, ends = tuple(plan["start"]), [tuple(e) for e in plan["ends"]]
        focus_d = round(float(loc["focus_peak_d"]), 2)  # type: ignore[arg-type]
        manual = True
        info["focus_set"] = set_focus_d(adb, out, focus_d)
        s.save_info()
        # reference: the same drags by intent, a dry run, so the bench's state is on record
        segs = ";".join(f"{start[0]:.6f},{start[1]:.6f},{e[0]:.6f},{e[1]:.6f},{mm}"
                        for e, mm in zip(ends, plan["lengths_mm"]))
        n0 = len(s.app_log.lines())
        adb.sh(f"am start -n {PKG}/.MainActivity --es action calibrate --es run_id g18ref "
               f"--ef focus_d {focus_d} --es segments '{segs}' --ez dry_run true", check=False)  # one shell
        time.sleep(10)
        info["reference"] = s.last_report(n0)
        s.save_info()
        xml = s.open_panel()
        g = s.geo()
        info["geometry"] = g
        if g is not None:  # size hint: a short drag, then the shortest planned one
            xml = s.move(xml, "Measure start point", start)
            xml = s.move(xml, "Measure end point", tuple(plan["short_end"]))
            time.sleep(1)
            dump(adb, out, "hint-short", tries=10)
            xml = s.move(xml, "Measure end point", ends[0])
            time.sleep(1)
            dump(adb, out, "hint-long", tries=10)
        s.save_info()
        s.drags_and_check("check-ok", start, ends, list(plan["lengths_mm"]), list(plan["lengths_mm"]))
        xml = dump(adb, out, "reopen", tries=10)
        tap_desc(adb, xml, "Cancel")
        xml = dump(adb, out, "reopen", tries=10)
        tap_desc(adb, xml, "Calibrate scale")
        time.sleep(1.5)
        L1, _, L3 = plan["lengths_mm"]
        s.drags_and_check("check-refused", start, ends, [L1, plan["wrong_mm"], L3], list(plan["lengths_mm"]))
        s.close_and_card()
    finally:
        s.finish(manual)


# G-UX-18b's screen parts: fixed buffer points, the same on every bench (docs/gates/UX.md)
G18B_START = (0.30, 0.50)
G18B_END = (0.70, 0.50)
G18B_SHORT = ((0.45, 0.50), (0.55, 0.50))
G18B_REFUSED_MM = [10, 10, 12]
G18B_STEPS = ["Length 5 mm longer", "Length 1 mm longer", "Length 1 mm shorter", "Length 5 mm shorter",
              "Length 5 mm shorter", "Length 5 mm shorter", "Length 5 mm shorter"]


def g18b_screen_run(adb: Adb, out: Path) -> None:
    """G-UX-18b's screen parts, dry runs only and no ruler: entry, the length control step by step, the size hint and a
    refusal on fixed buffer points, the panel at pins 90/180/270 and back to Auto, the card, and the stored
    calibration's hash before and after. Autofocus is left as it is."""
    s = G18Session(adb, out)
    info = s.info
    try:
        adb.sh(f"am start -W -n {PKG}/.MainActivity")
        time.sleep(6)
        info["calibration_before"] = s.cal_hash()
        s.save_info()
        xml = s.open_panel()
        info["geometry"] = s.geo()
        # length entry: from the opening value, one step at a time, each read back from the next dump
        steps = []
        for i, d in enumerate(G18B_STEPS, 1):
            tap_desc(adb, xml, d)
            xml = dump(adb, out, f"length{i}", tries=10)
            nodes = parse_dump(xml)[0] if xml.startswith("<?xml") else []
            steps.append([d, next((n.desc for n in nodes if re.match(r"Length \d+ mm$", n.desc)), None)])
        info["length_steps"] = steps
        s.save_info()
        if s.geo() is not None:  # size hint: the short drag, then the long one
            xml = s.move(xml, "Measure start point", G18B_SHORT[0])
            xml = s.move(xml, "Measure end point", G18B_SHORT[1])
            time.sleep(1)
            dump(adb, out, "hint-short", tries=10)
            xml = s.move(xml, "Measure start point", G18B_START)
            xml = s.move(xml, "Measure end point", G18B_END)
            time.sleep(1)
            dump(adb, out, "hint-long", tries=10)
        s.save_info()
        s.drags_and_check("check-refused", G18B_START, [G18B_END] * 3, G18B_REFUSED_MM, G18B_REFUSED_MM)
        # rotation: the panel open with 16 mm set, at pins 90, 180 and 270, then Auto
        xml = dump(adb, out, "rot-pre", tries=10)
        xml = s.set_length(xml, 16)
        for pin in (90, 180, 270):
            ok = set_pin(adb, out, f"pinned at {pin} degrees")
            time.sleep(2)
            dump(adb, out, f"rot-pin{pin}", tries=10)
            info[f"pin{pin}_set"] = ok
        info["pin_auto_set"] = set_pin(adb, out, "automatic")
        time.sleep(2)
        dump(adb, out, "rot-auto", tries=10)
        s.save_info()
        s.close_and_card()
    finally:
        set_pin(adb, out, "automatic")
        s.finish(False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("-s", "--serial")
    ap.add_argument("--states", default="live,sheet,modes")
    ap.add_argument("--orientations", default="portrait,landscape")
    ap.add_argument("--haptics", action="store_true", help="G-UX-8: shutter tap and focus lock, read dumpsys vibrator")
    ap.add_argument("--gallery", action="store_true", help="screenshot of the gallery after the captures")
    ap.add_argument("--orientation", action="store_true", help="G-UX-9 only: lock on/off and four forced rotations")
    ap.add_argument("--bench-s", type=int, default=60, help="G-UX-9 D / G-UX-11 live bench length (0 = skip)")
    ap.add_argument("--g11", action="store_true", help="G-UX-11: orientation pin, system lock and gravity")
    ap.add_argument("--p12", action="store_true", help="G-UX-12: portrait layout, turning labels, thumbnails")
    ap.add_argument("--light", action="store_true", help="G-UX-12/14: light the bench with the app's torch")
    ap.add_argument("--g13", action="store_true", help="G-UX-13: gallery cells in the accessibility tree")
    ap.add_argument("--g14", action="store_true", help="G-UX-14: Measure readout follows the engine untouched")
    ap.add_argument("--focus-d", type=float, help="G-UX-14 from run 4: set this focus (diopters) by hand")
    ap.add_argument("--g15", action="store_true", help="G-UX-15: sheet, scale bar and level turn with the labels")
    ap.add_argument("--g16", action="store_true", help="G-UX-16: first-run scale card and the card at each tier")
    ap.add_argument("--g17", action="store_true", help="G-UX-17: the camera stays open when an intent reaches the app")
    ap.add_argument("--g18", action="store_true", help="G-UX-18: the Measure mode calibration panel (dry runs)")
    ap.add_argument("--g18b-screen", action="store_true",
                    help="G-UX-18b: the calibration panel's screen parts, no ruler (dry runs)")
    ap.add_argument("--g18-marks",
                    help="x0,y0,x1,y1: photo px along a ruler's ticks, when the automatic locate found none")
    ap.add_argument("--g19", action="store_true", help="G-UX-19: Measure shows pixels, the reason and how to calibrate")
    ap.add_argument("--g20", action="store_true", help="G-UX-20: the gallery shows the user's captures, tests behind a toggle")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    adb = Adb(a.serial)
    states = a.states.split(",")
    accel = adb.sh("settings get system accelerometer_rotation", check=False)
    user_rot = adb.sh("settings get system user_rotation", check=False)
    meta = {"density": int(adb.sh("wm density").split()[-1]), "size": adb.sh("wm size").split()[-1],
            "sdk": adb.sh("getprop ro.build.version.sdk"), "model": adb.sh("getprop ro.product.model"),
            "font_scale": adb.sh("settings get system font_scale", check=False),
            "haptic_feedback_enabled": adb.sh("settings get system haptic_feedback_enabled", check=False)}
    (a.out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    if a.g11:
        g11_run(adb, a.out, a.bench_s)
        return 0
    if a.p12:
        p12_run(adb, a.out, a.light)
        return 0
    if a.g13:
        g13_run(adb, a.out)
        return 0
    if a.g14:
        try:
            g14_run(adb, a.out, a.light, a.focus_d)
        finally:
            if a.focus_d is not None:  # the manual focus turned autofocus off: switch it back on
                xml = dump(adb, a.out, "restore-af", tries=10)
                if tap_desc(adb, xml, SHEET_HANDLE_DESC):
                    xml = dump(adb, a.out, "restore-af", tries=10)
                    tap_desc(adb, xml, "Focus mode: manual")
                    xml = dump(adb, a.out, "restore-af", tries=10)
                    tap_desc(adb, xml, "Hide camera settings")
        return 0
    if a.g15:
        g15_run(adb, a.out)
        return 0
    if a.g16:
        g16_run(adb, a.out)
        return 0
    if a.g17:
        g17_run(adb, a.out)
        return 0
    if a.g18b_screen:
        g18b_screen_run(adb, a.out)
        return 0
    if a.g18:
        m =[float(v) for v in a.g18_marks.split(",")] if a.g18_marks else None
        g18_run(adb, a.out, ((m[0], m[1]), (m[2], m[3])) if m else None)
        return 0
    if a.g19:
        g19_run(adb, a.out)
        return 0
    if a.g20:
        g20_run(adb, a.out)
        return 0
    if a.orientation:
        orientation_run(adb, a.out, a.bench_s)
        return 0
    fixed = adb.sh("cmd window fixed-to-user-rotation", check=False)
    try:
        # The app turns itself from gravity; forcing the display rotation needs fixed-to-user-rotation.
        adb.sh("cmd window fixed-to-user-rotation enabled", check=False)
        for o in a.orientations.split(","):
            print(f"== {o}")
            adb.sh(f"cmd window user-rotation lock {ROT[o]}")
            adb.sh(f"am force-stop {PKG}")
            adb.sh(f"am start -W -n {PKG}/.MainActivity")
            time.sleep(4)
            xml = dump(adb, a.out, f"live_{o}")
            if "sheet" in states and tap_desc(adb, xml, SHEET_HANDLE_DESC):
                dump(adb, a.out, f"sheet_{o}")
                tap_desc(adb, xml, SHEET_HANDLE_DESC)  # collapse again
            if "modes" in states:
                for m in MODES:
                    cur = (a.out / f"live_{o}.xml").read_text(encoding="utf-8")
                    if tap_desc(adb, cur, f"{m} mode"):
                        dump(adb, a.out, f"mode-{m.lower()}_{o}")
                tap_desc(adb, xml, "Live mode")
        if a.haptics or a.gallery:
            adb.sh(f"cmd window user-rotation lock {ROT['portrait']}")
            adb.sh(f"am force-stop {PKG}")
            adb.sh(f"am start -W -n {PKG}/.MainActivity")
            time.sleep(4)
        if a.haptics:
            haptics(adb, a.out)
        if a.gallery:
            xml = dump(adb, a.out, "live-after_portrait")
            if tap_desc(adb, xml, "Gallery"):
                time.sleep(1.5)
                dump(adb, a.out, "gallery_portrait")
                adb.sh("input keyevent 4")
    finally:
        f = fixed.strip().lower()
        adb.sh(f"cmd window fixed-to-user-rotation {'enabled' if 'enabled' in f else 'disabled' if 'disabled' in f else 'default'}",
               check=False)
        if accel.strip() == "1":
            adb.sh("cmd window user-rotation free", check=False)
        else:
            adb.sh(f"cmd window user-rotation lock {user_rot.strip() or 0}", check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
