"""Twin check of the settled-sample focus search (G-SCALE-0 (d) fix): the run of PREDICTIONS.md on the twin."""
import json
import statistics
import sys
import tempfile
from pathlib import Path

import sim3d.twin.device as sd
from holoscope.twin_app import HoloscopeApp

out = Path(sys.argv[1])
dev = sd.Device("SM-N950F", Path(tempfile.mkdtemp()) / "state", time_scale=50.0)
app = HoloscopeApp(dev)
spec = None


def run(run_id, **extras):
    app.run(sd.Intent(component="io.github.foadsf.holoscope/.MainActivity", extras={"run_id": run_id, **extras}))
    return json.loads(dev.vfs.read(f"{app.files_dir}/report_{run_id}.json"))


rows = {}
dist_mm = float(app.world["distance_m"]) * 1000.0
cam_spec = app.camera({})[0]
truth = 1000.0 / dist_mm - cam_spec.focus_bias_d  # the reported focus at which the specimen is sharp
rows["truth_reported_d"] = truth
refs = []
for k in range(5):
    r = run(f"ref{k}", action="focus_search")["focus_search"]
    refs.append({"peak": r["peak_diopters"], "kept": len(r["steps"]), "dropped": r["dropped_steps"],
                 "coarse_kept": len(r["coarse_steps"])})
rows["reference"] = refs
dp = refs[0]["peak"]
dc = round(dp, 2)
pos = []
for k in range(10):
    fc = run(f"pos{k}", action="focus_check", focus_d=dc, d_cal=dc)["focus_check"]
    pos.append({"peak": fc["peak_d"], "kept": len(fc["steps"]), "pass": fc["pass"], "reason": fc["reason"]})
rows["positive"] = pos
peaks = [p["peak"] for p in pos if p["peak"] is not None]
rows["positive_sd"] = statistics.pstdev(peaks) if len(peaks) > 1 else None
neg = {}
for s in (-0.30, 0.30):
    d = round(dc + s, 2)
    fc = run(f"neg{s:+.2f}", action="focus_check", focus_d=d, d_cal=d)["focus_check"]
    neg[f"{s:+.2f}"] = {"pass": fc["pass"], "reason": fc["reason"], "kept": len(fc["steps"])}
rows["negative"] = neg
out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
print(json.dumps(rows, indent=1))
