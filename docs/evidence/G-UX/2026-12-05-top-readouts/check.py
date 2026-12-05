"""Top readouts at Auto, pin 90 and pin 270, in Live and Measure: capture (``capture OUT``) and judge (``judge OUT``).

Capture: start the app, wait 8 s, then for each mode tap its tab, and for each pin set it, tap the mode tab again
(Live shows its hint on the status line then), wait 1 s and dump. The pin is set back to Auto at the end.
Judge, per dump: text nodes (text or a content description) that overlap without one containing the other; text
nodes reaching past the screen; in Measure, the readout's long side along the viewer's horizontal."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "android" / "ci"))
sys.path.insert(0, str(ROOT / "python"))
from ux_audit import PKG, Adb, dump, set_pin, tap_desc  # noqa: E402
from holoscope.gates.ux import parse_dump  # noqa: E402

PINS = (("auto", "automatic"), ("pin90", "pinned at 90 degrees"), ("pin270", "pinned at 270 degrees"))
MODES = ("Live", "Measure")


def capture(out: Path) -> None:
    adb = Adb(None)
    adb.sh(f"am force-stop {PKG}")
    adb.sh(f"am start -W -n {PKG}/.MainActivity")
    time.sleep(8)
    try:
        for mode in MODES:
            for key, want in PINS:
                set_pin(adb, out, want)
                time.sleep(1.5)
                tap_desc(adb, dump(adb, out, "tab", tries=6), f"{mode} mode")
                dump(adb, out, f"{mode.lower()}-{key}", tries=6)
    finally:
        set_pin(adb, out, "automatic")


def judge(out: Path) -> dict:
    res = {}
    for mode in MODES:
        for key, _ in PINS:
            p = out / f"{mode.lower()}-{key}.xml"
            t = p.read_text(encoding="utf-8") if p.exists() else ""
            if not t.startswith("<?xml"):
                res[p.stem] = {"error": "not captured"}
                continue
            nodes, screen = parse_dump(t)
            txt = [n for n in nodes if (n.text.strip() or n.desc.strip()) and n.w > 0 and n.h > 0]

            def inside(a, b):
                return b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]

            over = []
            for i, a in enumerate(txt):
                for b in txt[i + 1:]:
                    x, y = a.bounds, b.bounds
                    if x[0] < y[2] and y[0] < x[2] and x[1] < y[3] and y[1] < x[3] and not inside(x, y) \
                            and not inside(y, x):
                        over.append([(a.text or a.desc)[:40], (b.text or b.desc)[:40]])
            off = [(n.text or n.desc)[:40] for n in txt if not inside(n.bounds, screen)]
            r = {"overlaps": over, "off_screen": off}
            if mode == "Measure":
                ro = [n for n in nodes if n.desc.startswith("Length")]
                r["readout_along_viewer"] = None if not ro else (ro[0].w > ro[0].h) == (key == "auto")
            r["pass"] = not over and not off and r.get("readout_along_viewer", True) is True
            res[p.stem] = r
    res["pass"] = all(v.get("pass") for v in res.values() if isinstance(v, dict))
    return res


if __name__ == "__main__":
    cmd, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    if cmd == "capture":
        capture(out)
    else:
        r = judge(out)
        (out / "result.json").write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({k: v.get("pass") if isinstance(v, dict) else v for k, v in r.items()}))
