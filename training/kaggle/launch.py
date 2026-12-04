#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Push a private Kaggle kernel (T4 GPU, or CPU with --cpu) that trains the given tasks at a pushed commit.

  python training/kaggle/launch.py --owner <kaggle-user> --slug hs-nn-train-1 --ref <commit> --tasks denoise,sr
  kaggle kernels status <owner>/<slug>;  kaggle kernels output <owner>/<slug> -p <dir>
"""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--ref", required=True, help="a commit or branch pushed to the public repository")
    ap.add_argument("--tasks", default="denoise,sr")
    ap.add_argument("--args", default="", help="extra train.py arguments, space separated")
    ap.add_argument("--cpu", action="store_true", help="CPU kernel (when the GPU session quota is full)")
    a = ap.parse_args()
    url = f"https://www.kaggle.com/code/{a.owner}/{a.slug}"
    src = (HERE / "run.py").read_text()
    src = src.replace("@REF@", a.ref).replace("@TASKS@", a.tasks).replace("@ARGS@", a.args).replace("@RUN_URL@", url)
    meta = {"id": f"{a.owner}/{a.slug}", "title": a.slug, "code_file": "run.py", "language": "python",
            "kernel_type": "script", "is_private": "true", "enable_gpu": "true", "enable_internet": "true",
            "dataset_sources": [], "competition_sources": [], "kernel_sources": []}
    if a.cpu:
        meta["enable_gpu"] = "false"
    else:
        meta["machine_shape"] = "NvidiaTeslaT4"
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "run.py").write_text(src)
        (Path(d) / "kernel-metadata.json").write_text(json.dumps(meta, indent=1))
        subprocess.check_call(["kaggle", "kernels", "push", "-p", d])
    print(url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
