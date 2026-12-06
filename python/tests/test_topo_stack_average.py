"""tools/topo_stack_average.py: the averaged stack's slice metadata belongs to the slices it averaged (issue #102)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _pass(d: Path, tag: str) -> None:
    cv2 = pytest.importorskip("cv2")
    d.mkdir()
    slices = []
    for i, (f, st) in enumerate([(None, "failed"), (2.0, "ok"), (3.0, "ok"), (2.5, "ok"), (4.0, "ok")]):
        run = f"{tag}-{i}"
        slices.append({"run_id": run, "focus_d_result": f, "status": st, "t_sensor_ns": 1000 * i})
        img = np.full((48, 64), 60 + 20 * i, np.uint8)
        img[10:30, 20:40] = 200
        cv2.imwrite(str(d / f"photo_{run}.png"), img)
    (d / "stack.json").write_text(json.dumps({"prefix": f"{tag}-", "step": 1.0, "slices": slices}))


def test_average_keeps_each_slices_own_metadata(tmp_path):
    pytest.importorskip("cv2")
    _pass(tmp_path / "a", "a")
    _pass(tmp_path / "b", "b")
    out = tmp_path / "out"
    env = {**os.environ, "PYTHONPATH": str(TOOLS.parent)}
    subprocess.run([sys.executable, str(TOOLS / "topo_stack_average.py"), str(tmp_path / "a"), str(tmp_path / "b"),
                    "--out", str(out)], check=True, env=env, capture_output=True)
    sl = json.loads((out / "stack.json").read_text())["slices"]
    # slice 0 failed and slice 3 (2.5 after 3.0) is not monotonic: kept are 1, 2, 4
    assert [e["focus_d_result"] for e in sl] == [2.0, 3.0, 4.0]
    assert [e["t_sensor_ns"] for e in sl] == [1000, 2000, 4000]
    assert [e["averaged_from"] for e in sl] == [["a-1", "b-1"], ["a-2", "b-2"], ["a-4", "b-4"]]
