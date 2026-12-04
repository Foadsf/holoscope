"""Black level from a minimum-exposure burst: per CFA channel, fraction of zeros, mean and median of frame 0 and the merge."""
import json, sys
import numpy as np
import rawpy
d, run, out = sys.argv[1], sys.argv[2], sys.argv[3]
rep = json.load(open(f"{d}/report_{run}.json"))
res = {"run": run, "exposure_ns": rep["frames"][0]["exposure_ns"], "iso": rep["frames"][0]["iso"],
       "black_level_reported": rep["frames"][0]["black_level"], "black_level_source": rep["raw"]["black_level_source"],
       "files": {}}
for name, scale in [(rep["frames"][0]["file"], 1), (rep["files"]["merged"], 16)]:
    with rawpy.imread(f"{d}/{name}") as im:
        r = im.raw_image_visible.astype(np.float64) / scale
    ch = {}
    for (y, x) in [(0, 0), (0, 1), (1, 0), (1, 1)]:
        c = r[y::2, x::2]
        ch[f"{y}{x}"] = {"mean_dn": round(float(c.mean()), 4), "median_dn": round(float(np.median(c)), 4),
                         "std_dn": round(float(c.std()), 4), "zero_fraction": round(float((c == 0).mean()), 4),
                         "p99_dn": round(float(np.percentile(c, 99)), 3)}
    res["files"][name] = ch
json.dump(res, open(out, "w"), indent=1)
print(json.dumps(res["files"], indent=0)[:1500])
