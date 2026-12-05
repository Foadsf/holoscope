"""G-UX-20's judge on hand-made runs: the rule apart from the app, a pass, main's list of everything (the negative
control), a slow open, a deleted file and a thin gallery (not measured)."""
import json
from pathlib import Path

from holoscope.gates.ux import g20_split, judge_g20

PKG = "io.github.foadsf.holoscope"


def node(desc: str, b: tuple[int, int, int, int], text: str = "", cls: str = "android.widget.TextView",
         clickable: bool = False) -> str:
    return (f'<node text="{text}" resource-id="" class="{cls}" package="{PKG}" content-desc="{desc}" '
            f'clickable="{str(clickable).lower()}" long-clickable="false" checkable="false" scrollable="false" '
            f'enabled="true" selected="false" bounds="[{b[0]},{b[1]}][{b[2]},{b[3]}]" />')


def dump(nodes: list[str]) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?><hierarchy rotation="0">'
            f'<node class="android.widget.FrameLayout" package="{PKG}" bounds="[0,0][1080,2220]">'
            + "".join(nodes) + "</node></hierarchy>")


def grid(title: str, toggle: str | None, cells: list[str]) -> str:
    ns = [node("", (170, 20, 700, 150), text=title)]
    if toggle:
        ns.append(node(toggle, (700, 20, 1060, 160), clickable=True))
    for i, c in enumerate(cells[:12]):
        x, y = 10 + (i % 3) * 356, 200 + (i // 3) * 356
        ns.append(node(c, (x, y, x + 350, y + 350), cls="android.widget.ImageView", clickable=True))
    return dump(ns)


def viewer(name: str) -> str:
    return dump([node("", (300, 2000, 780, 2100), text=f"{name}  ·  2026-12-05 11:48:14")])


def gallery(n_test: int = 95) -> tuple[dict[str, list[int]], dict[str, str | None]]:
    listing: dict[str, list[int]] = {}
    reports: dict[str, str | None] = {}
    t = 1_000_000
    for i in range(n_test):  # test output: named runs, or shutter-like names with an "automated" report
        name = f"photo_gs{i}.png" if i % 2 else f"photo_20261205-1{i:05d}.png"
        listing[name] = [t + i, 100]
        reports[name] = json.dumps({"source": "automated"}) if not i % 2 else None
    for name, src in (("photo_20261205-200000.png", "user"), ("photo_20261205-190000.png", None)):
        listing[name] = [t + 1000 if src else t + 999, 100]
        reports[name] = json.dumps({"source": src}) if src else json.dumps({"params": {"source": "measure_ui"}})
    listing["photo_gsnewest.png"] = [t + 2000, 100]  # the newest file of all is test output
    reports["photo_gsnewest.png"] = None
    listing["report_x.json"] = [t, 10]
    return listing, reports


def write_run(tmp: Path, title: str = "Captures · 2", toggle: str = "Show test captures (96)",
              shown_ms: int = 450, delete: bool = False, all_view: bool = True) -> Path:
    listing, reports = gallery()
    user = ["photo_20261205-200000.png", "photo_20261205-190000.png"]
    after = {k: v for k, v in listing.items() if not (delete and k == "photo_gs1.png")}
    (tmp / "g20.json").write_text(json.dumps({"before": listing, "after": after, "reports": reports}))
    (tmp / "grid.xml").write_text(grid(title, toggle, user), encoding="utf-8")
    (tmp / "viewer.xml").write_text(viewer(user[0]), encoding="utf-8")
    log = [f"12:00:00.000 I/holoscope.ui( 1): gallery open {user[0]}",
           f"12:00:00.400 I/holoscope.ui( 1): gallery shown preview {user[0]} {shown_ms} ms"]
    if all_view:
        (tmp / "grid-all.xml").write_text(grid("Captures · 98", "Hide test captures (96)",
                                               ["photo_gsnewest.png", "photo_20261205-200000.png", "photo_gs93.png"]),
                                          encoding="utf-8")
        (tmp / "viewer-all.xml").write_text(viewer("photo_gsnewest.png"), encoding="utf-8")
        log += ["12:00:09.000 I/holoscope.ui( 1): gallery open photo_gsnewest.png",
                "12:00:09.030 I/holoscope.ui( 1): gallery shown thumbnail photo_gsnewest.png 30 ms"]
    (tmp / "log.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    return tmp


def test_split_follows_the_rule() -> None:
    listing, reports = gallery()
    user, test = g20_split(listing, reports)
    assert user == ["photo_20261205-200000.png", "photo_20261205-190000.png"]  # newest first; nested source ignored
    assert len(test) == 96 and test[0] == "photo_gsnewest.png"


def test_pass(tmp_path: Path) -> None:
    v = judge_g20(write_run(tmp_path))["verdicts"]
    assert v["G-UX-20-default"] == "PASS"
    assert v["G-UX-20-toggle"] == "PASS"
    assert v["G-UX-20-newest"] == "PASS"
    assert v["G-UX-20-nothing_deleted"] == "PASS"
    assert v["G-UX-20-labels"] == "FAIL"  # no screenshots here, so contrast is not measured


def test_main_lists_everything_and_fails(tmp_path: Path) -> None:  # the negative control: no toggle, every capture
    r = judge_g20(write_run(tmp_path, title="Captures · 98", toggle=None, all_view=False))
    assert r["verdicts"]["G-UX-20-default"] == "FAIL"
    assert r["verdicts"]["G-UX-20-toggle"] == "FAIL"


def test_slow_open_fails(tmp_path: Path) -> None:
    assert judge_g20(write_run(tmp_path, shown_ms=1400))["verdicts"]["G-UX-20-newest"] == "FAIL"


def test_a_deleted_file_fails(tmp_path: Path) -> None:
    assert judge_g20(write_run(tmp_path, delete=True))["verdicts"]["G-UX-20-nothing_deleted"] == "FAIL"


def test_thin_gallery_is_not_measured(tmp_path: Path) -> None:
    listing, reports = gallery(n_test=20)
    (tmp_path / "g20.json").write_text(json.dumps({"before": listing, "after": listing, "reports": reports}))
    assert set(judge_g20(tmp_path)["verdicts"].values()) == {"NOT MEASURED"}


def test_g20b_counts_stitch_mosaics_and_derived_images_follow_their_run():
    listing = {"stitch_20261205-210000.png": [300, 1], "photo_20261205-214438_hdr.png": [200, 1],
               "photo_hdrcheck_raw.png": [100, 1], "report_20261205-214438.json": [200, 1],
               "sr_sra0.png": [50, 1], "sr_sra0_single.png": [50, 1]}  # G-UX-20c: the result counts, not its comparison
    # the capture reads each capture's run report (ux_audit.py g20_run): the HDR preview gets its shutter run's
    reports = {"stitch_20261205-210000.png": '{"source": "user"}',
               "photo_20261205-214438_hdr.png": '{"source": "user"}', "photo_hdrcheck_raw.png": None,
               "sr_sra0.png": '{"source": "automated"}'}
    user, test = g20_split(listing, reports)
    assert user == ["stitch_20261205-210000.png", "photo_20261205-214438_hdr.png"]
    assert test == ["photo_hdrcheck_raw.png", "sr_sra0.png"]  # no report, not the shutter's name; an intent's result
