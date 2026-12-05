"""G-UX-19's judge on hand-made dumps: pixels with the reason and how-to pass, the reason alone (main's readout)
fails the Pixels part, a calibrated length is not measured, and a short drag is not measured."""
from pathlib import Path

from holoscope.gates.ux import judge_g19

PKG = "io.github.foadsf.holoscope"
HOW = "How to calibrate: set the focus by hand, then tap Calibrate scale."
WHY = "no measurement: not calibrated at this focus"


def node(desc: str, b: tuple[int, int, int, int], text: str = "", clickable: bool = True) -> str:
    return (f'<node text="{text}" resource-id="" class="android.widget.TextView" package="{PKG}" '
            f'content-desc="{desc}" clickable="{str(clickable).lower()}" long-clickable="false" checkable="false" '
            f'scrollable="false" enabled="true" selected="false" bounds="[{b[0]},{b[1]}][{b[2]},{b[3]}]" />')


def dump(nodes: list[str]) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?><hierarchy rotation="0">'
            f'<node class="android.widget.FrameLayout" package="{PKG}" bounds="[0,0][1080,2220]">'
            + "".join(nodes) + "</node></hierarchy>")


def measure(readout: str, end: tuple[int, int], tab: str = "Measure mode", entry: bool = True) -> str:
    """A Measure screen: the tab, the start handle centred at (400, 1000), the end handle at ``end``, the readout and,
    with ``entry``, G-UX-18's "Calibrate scale" control."""
    h = 84
    ex, ey = end
    text = readout.replace("\n", "&#10;")
    return dump([node(tab, (900, 2000, 1060, 2160)),
                 node("Measure start point", (400 - h, 1000 - h, 400 + h, 1000 + h)),
                 node("Measure end point", (ex - h, ey - h, ex + h, ey + h)),
                 node("Length: " + readout.replace("\n", " "), (300, 200, 800, 420), text=text, clickable=False)]
                + ([node("", (340, 1800, 740, 1950), text="Calibrate scale")] if entry else []))


def run(tmp: Path, m1: str, m2: str) -> Path:
    (tmp / "m1.xml").write_text(m1, encoding="utf-8")
    (tmp / "m2.xml").write_text(m2, encoding="utf-8")
    return tmp


def test_pixels_reason_and_how_to_pass(tmp_path: Path) -> None:
    # d1 = 200 view px (400 -> 600), d2 = hypot(350, 250) = 430.1; p2 = 384 * 430.1 / 200 = 825.8
    r = judge_g19(run(tmp_path, measure(f"384 px\n{WHY}\n{HOW}", (600, 1000)),
                      measure(f"826 px\n{WHY}\n{HOW}", (750, 1250))))
    v = r["verdicts"]
    assert v["G-UX-19-no_card"] == "PASS"
    assert v["G-UX-19-pixels"] == "PASS"
    assert v["G-UX-19-follows"] == "PASS", r["follows"]
    assert v["G-UX-19-reason"] == "PASS"
    assert v["G-UX-19-labels"] == "FAIL"  # no screenshots here, so contrast is not measured


def test_pixels_off_by_five_percent_fail(tmp_path: Path) -> None:
    r = judge_g19(run(tmp_path, measure(f"384 px\n{WHY}\n{HOW}", (600, 1000)),
                      measure(f"867 px\n{WHY}\n{HOW}", (750, 1250))))
    assert r["verdicts"]["G-UX-19-follows"] == "FAIL"


def test_reason_alone_fails_pixels(tmp_path: Path) -> None:  # main 870e5a1's readout: the negative control
    r = judge_g19(run(tmp_path, measure(WHY, (600, 1000)), measure(WHY, (750, 1250))))
    v = r["verdicts"]
    assert v["G-UX-19-pixels"] == "FAIL"
    assert v["G-UX-19-follows"] == "FAIL"
    assert v["G-UX-19-reason"] == "FAIL"


def test_not_built_card_fails(tmp_path: Path) -> None:
    m1 = measure(f"384 px\n{WHY}\n{HOW}", (600, 1000), tab="Measure mode, not yet available")
    r = judge_g19(run(tmp_path, m1, measure(f"826 px\n{WHY}\n{HOW}", (750, 1250))))
    assert r["verdicts"]["G-UX-19-no_card"] == "FAIL"


def test_how_to_without_its_control_fails(tmp_path: Path) -> None:
    r = judge_g19(run(tmp_path, measure(f"384 px\n{WHY}\n{HOW}", (600, 1000), entry=False),
                      measure(f"826 px\n{WHY}\n{HOW}", (750, 1250), entry=False)))
    assert r["verdicts"]["G-UX-19-reason"] == "FAIL"


def test_readout_under_another_readout_fails_clear(tmp_path: Path) -> None:
    exposure = node("", (30, 192, 582, 277), text="30.0 ms · ISO 250 · clip 1%", clickable=False)
    m1 = measure(f"384 px\n{WHY}\n{HOW}", (600, 1000)).replace("</node></hierarchy>", exposure + "</node></hierarchy>")
    r = judge_g19(run(tmp_path, m1, measure(f"826 px\n{WHY}\n{HOW}", (750, 1250))))
    assert r["verdicts"]["G-UX-19-clear"] == "FAIL"
    assert r["clear"]["m1"][0]["node"].startswith("30.0 ms")
    assert r["clear"]["m2"] == []


def test_calibrated_length_is_not_measured(tmp_path: Path) -> None:
    r = judge_g19(run(tmp_path, measure("27.000 mm", (600, 1000)), measure("58.060 mm", (750, 1250))))
    assert set(r["verdicts"].values()) == {"NOT MEASURED"}


def test_short_drag_is_not_measured(tmp_path: Path) -> None:
    r = judge_g19(run(tmp_path, measure(f"384 px\n{WHY}\n{HOW}", (600, 1000)),
                      measure(f"422 px\n{WHY}\n{HOW}", (620, 1000))))
    assert r["verdicts"]["G-UX-19-follows"] == "NOT MEASURED"
