# SPDX-License-Identifier: Apache-2.0
# Kaggle kernel entry (pushed by training/kaggle/launch.py, which fills in REF and the run URL): clones the public
# repository at REF, builds the core's C library (so the integer evaluation runs the phone's code), trains the
# requested tasks with training/train.py and leaves only out/ in /kaggle/working.
import os
import shutil
import subprocess
import sys

REF = "@REF@"
TASKS = "@TASKS@".split(",")
ARGS = "@ARGS@".split()
RUN_URL = "@RUN_URL@"
W = "/kaggle/working"
SRC = os.path.join(W, "holoscope")


def run(cmd, **kw):
    print("+", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, **kw)


run(["git", "clone", "-q", "https://github.com/Foadsf/holoscope", SRC])
run(["git", "-C", SRC, "fetch", "-q", "origin", REF])
run(["git", "-C", SRC, "checkout", "-q", "FETCH_HEAD"])
subprocess.call("nvidia-smi -L || echo no GPU; nproc; free -g | head -2", shell=True)
run(["cmake", "-S", "core", "-B", "build/core", "-DCMAKE_BUILD_TYPE=Release", "-DHOLOSCOPE_VULKAN=OFF",
     "-DHOLOSCOPE_BUILD_TESTS=OFF"], cwd=SRC)
run(["cmake", "--build", "build/core", "--parallel", "4"], cwd=SRC)
env = dict(os.environ, PYTHONPATH=os.path.join(SRC, "python"))
for task in TASKS:
    run([sys.executable, "training/train.py", "--task", task, "--out", os.path.join(W, "out", task),
         "--run-url", RUN_URL] + ARGS, cwd=SRC, env=env)
shutil.rmtree(SRC)
