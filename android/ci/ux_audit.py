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
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from holoscope.gates.ux import MODES, SHEET_HANDLE_DESC, parse_dump  # noqa: E402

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


def dump(adb: Adb, out: Path, key: str) -> str:
    xml = ""
    for _ in range(4):
        adb.sh("rm -f /sdcard/hs_ux_dump.xml", check=False)
        msg = adb.sh("uiautomator dump /sdcard/hs_ux_dump.xml", check=False)
        xml = adb.out("cat /sdcard/hs_ux_dump.xml").decode("utf-8", "replace")
        if xml.startswith("<?xml"):
            break
        print(f"  dump retry ({msg})")
        time.sleep(1)
    adb.sh("rm -f /sdcard/hs_ux_dump.xml", check=False)
    (out / f"{key}.xml").write_text(xml, encoding="utf-8")
    (out / f"{key}.png").write_bytes(adb.out("screencap -p"))
    print(f"  {key}: {len(xml)} B xml")
    return xml


def tap_desc(adb: Adb, xml: str, prefix: str) -> bool:
    nodes, _ = parse_dump(xml)
    hit = [n for n in nodes if n.interactive and n.desc.startswith(prefix)]
    if not hit:
        print(f"  no control '{prefix}'")
        return False
    b = hit[0].bounds
    adb.sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(1.2)
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("-s", "--serial")
    ap.add_argument("--states", default="live,sheet,modes")
    ap.add_argument("--orientations", default="portrait,landscape")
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
    try:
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
    finally:
        if accel.strip() == "1":
            adb.sh("cmd window user-rotation free", check=False)
        else:
            adb.sh(f"cmd window user-rotation lock {user_rot.strip() or 0}", check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
