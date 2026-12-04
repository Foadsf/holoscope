#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Train a learned-enhancement model on synthetic bursts and export it as an HSNN integer model.

Runs on Kaggle or Colab (never on the laptop): see training/README.md. Steps, all logged to <out>/log.txt:
 1. generate synthetic training and validation samples with python/holoscope/nn/simraw.py (procedural scenes, no
    external dataset) and the classical baselines in python/holoscope/nn/baselines.py;
 2. train a small residual CNN in float (PyTorch) on the baseline's output against the noise-free truth;
 3. quantise it (python/holoscope/nn/quant.py) with activation scales calibrated on training samples;
 4. evaluate baseline, float and integer outputs on the validation set, the integer one with the core's own C ABI
    (bit-identical with the phone) when it is built, else with the numpy twin;
 5. write <out>/<name>.hsnn, <name>.json (provenance) and metrics.json.

Tasks:
  denoise  input: merge_raw output packed to 4 planes + its predicted noise sigma (4 planes), in DN * 16;
           output: the merged planes + residual (4 planes). Truth: frame 0 without noise.
  sr       input: kr_sr output (RGB on the 2x grid) in DN * 16; output: it + residual (3 planes). Truth: the scene
           through the same optics on an ideal sensor with half the pixel pitch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "python"))

from holoscope.nn import baselines, engine, hsnn, quant, simraw  # noqa: E402

IN_SCALE_DN = 16.0           # int16 = DN * 16
FLOAT_PER_DN = 1.0 / 1024.0  # float network units
INT_SCALE = FLOAT_PER_DN / IN_SCALE_DN  # real (float units) per int16 step

LOG = None


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    if LOG:
        with open(LOG, "a") as f:
            f.write(s + "\n")


# ------------------------------------------------------------------------------------------------ data

def sample_noise(rng: np.random.Generator) -> simraw.Noise:
    return simraw.Noise(a=float(np.exp(rng.uniform(np.log(0.05), np.log(2.0)))),
                        b=float(np.exp(rng.uniform(np.log(0.5), np.log(30.0)))))


def make_denoise(seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    noise = sample_noise(rng)
    b = simraw.make_burst(rng, 96, 8, noise=noise, motion_px=float(rng.uniform(0, 1.5)))
    merged, neff = baselines.merge_raw(b.raw, noise)
    sig = baselines.merged_sigma(merged, neff, noise)
    x = np.concatenate([simraw.pack(merged), simraw.pack(sig)]).astype(np.float32)
    y = simraw.pack(b.clean_raw).astype(np.float32)
    return x, y


def make_sr(seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    noise = sample_noise(rng)
    b = simraw.make_burst(rng, 64, 8, noise=noise, motion_px=float(rng.uniform(0.3, 1.5)))
    x = baselines.kr_sr(b.raw).astype(np.float32)
    return x, b.truth_2x


def dataset(task: str, seeds: range, workers: int) -> tuple[np.ndarray, np.ndarray]:
    fn = make_denoise if task == "denoise" else make_sr
    t0 = time.time()
    with Pool(workers) as p:
        pairs = p.map(fn, seeds, chunksize=8)
    log(f"generated {len(pairs)} {task} samples in {time.time() - t0:.0f} s with {workers} workers")
    return np.stack([a for a, _ in pairs]), np.stack([b for _, b in pairs])


# ------------------------------------------------------------------------------------------------ model

def arch(task: str) -> tuple[int, int, int, int]:
    """(in_channels, hidden, conv layers, out_channels)."""
    return (8, 16, 4, 4) if task == "denoise" else (3, 12, 3, 3)


def build_torch(task: str, hidden: int | None = None, layers: int | None = None):
    import torch.nn as nn

    cin, hid, nl, cout = arch(task)
    hid, nl = hidden or hid, layers or nl
    mods = []
    c = cin
    for i in range(nl):
        last = i == nl - 1
        mods.append(nn.Conv2d(c, cout if last else hid, 3, padding=1))
        if not last:
            mods.append(nn.ReLU())
        c = hid
    branch = nn.Sequential(*mods)

    class Res(nn.Module):
        def __init__(self):
            super().__init__()
            self.branch = branch

        def forward(self, x):
            return x[:, :cout] + self.branch(x)

    return Res()


def float_convs(model) -> list[quant.FloatConv]:
    import torch.nn as nn

    mods = list(model.branch)
    out = []
    for i, m in enumerate(mods):
        if isinstance(m, nn.Conv2d):
            relu = i + 1 < len(mods) and isinstance(mods[i + 1], nn.ReLU)
            out.append(quant.FloatConv(m.weight.detach().cpu().double().numpy(),
                                       m.bias.detach().cpu().double().numpy(), relu))
    return out


def hidden_activation_max(model, xs: np.ndarray, device) -> list[float]:
    """Max |activation| of every hidden layer (each hidden conv is followed by a ReLU)."""
    import torch
    import torch.nn as nn

    maxes = []
    with torch.no_grad():
        h = torch.from_numpy(xs).to(device)
        for m in model.branch:
            h = m(h)
            if isinstance(m, nn.ReLU):
                maxes.append(max(float(h.max()), 1e-6))
    return maxes

# ------------------------------------------------------------------------------------------------ evaluation

def to_int(x_dn: np.ndarray) -> np.ndarray:
    return np.clip(np.round(x_dn * IN_SCALE_DN), -32768, 32767).astype(np.int16)


def run_int(model: hsnn.Model, data: bytes, xs_dn: np.ndarray) -> tuple[np.ndarray, str]:
    try:
        from holoscope.nn import native_nn
        nm = native_nn.NativeModel(data)
        return np.stack([nm.run(to_int(x)) for x in xs_dn]).astype(np.float64) / IN_SCALE_DN, "native core"
    except Exception as e:  # noqa: BLE001
        log(f"native core unavailable ({e}); using the numpy twin")
        return np.stack([engine.run(model, to_int(x)) for x in xs_dn]).astype(np.float64) / IN_SCALE_DN, "numpy twin"


def psnr(a: np.ndarray, b: np.ndarray, peak: float = 1023.0, m: int = 4) -> float:
    d = (a - b)[..., m:-m, m:-m]
    return float(10 * np.log10(peak ** 2 / np.mean(d ** 2)))


def git_rev() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def main() -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["denoise", "sr"], required=True)
    ap.add_argument("--train", type=int, default=6000)
    ap.add_argument("--val", type=int, default=300)
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--hidden", type=int, default=0)
    ap.add_argument("--layers", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261204)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default="")
    ap.add_argument("--run-url", default="", help="training run link recorded in the provenance")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    LOG = str(out / "log.txt")
    name = args.name or f"hs_{args.task}_v1"
    import torch

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log(f"task {args.task} name {name} device {device} "
        f"{torch.cuda.get_device_name(0) if device.type == 'cuda' else platform.processor()} torch {torch.__version__}"
        f" commit {git_rev()}")

    # Disjoint seed ranges: training, validation, calibration is a training subset.
    base = args.seed * 1000
    xtr, ytr = dataset(args.task, range(base, base + args.train), args.workers)
    xva, yva = dataset(args.task, range(base + 10_000_000, base + 10_000_000 + args.val), args.workers)
    xtr_f, ytr_f = xtr * FLOAT_PER_DN, ytr * FLOAT_PER_DN

    model = build_torch(args.task, args.hidden or None, args.layers or None).to(device)
    nparam = sum(p.numel() for p in model.parameters())
    log(f"parameters {nparam}")
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.steps)
    xt, yt = torch.from_numpy(xtr_f), torch.from_numpy(ytr_f)
    g = torch.Generator().manual_seed(args.seed)
    t0 = time.time()
    for step in range(args.steps):
        idx = torch.randint(0, len(xt), (args.batch,), generator=g)
        xb, yb = xt[idx].to(device), yt[idx].to(device)
        # Random flips/transposes of whole Bayer cells keep the CFA layout only for the RGB (sr) task.
        if args.task == "sr":
            if step % 2:
                xb, yb = xb.flip(-1), yb.flip(-1)
            if step % 3 == 0:
                xb, yb = xb.transpose(-1, -2), yb.transpose(-1, -2)
        loss = (model(xb) - yb).abs().mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
        if step % 1000 == 0 or step == args.steps - 1:
            log(f"step {step} loss_dn {loss.item() / FLOAT_PER_DN:.3f} t {time.time() - t0:.0f}s")

    model.eval()
    convs = float_convs(model)
    calib = xtr_f[: min(256, len(xtr_f))]
    amax = hidden_activation_max(model, calib, device)
    act_scales = [1.25 * a / 32767.0 for a in amax]
    log("hidden activation max (float units)", [round(a, 4) for a in amax])
    cout = arch(args.task)[3]
    qm = quant.build_residual_model(convs, INT_SCALE, act_scales, cout)
    data = hsnn.serialize(qm)
    (out / f"{name}.hsnn").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()

    with torch.no_grad():
        yf = np.concatenate([model(torch.from_numpy(xva[i:i + 32] * FLOAT_PER_DN).to(device)).cpu().numpy()
                             for i in range(0, len(xva), 32)]) / FLOAT_PER_DN
    yi, int_backend = run_int(qm, data, xva)
    base_out = xva[:, :cout]
    metrics = {
        "task": args.task, "name": name, "sha256": sha, "val_samples": len(xva), "int_backend": int_backend,
        "psnr_db_baseline": float(np.mean([psnr(base_out[i], yva[i]) for i in range(len(xva))])),
        "psnr_db_float": float(np.mean([psnr(yf[i], yva[i]) for i in range(len(xva))])),
        "psnr_db_int": float(np.mean([psnr(yi[i], yva[i]) for i in range(len(xva))])),
        "max_abs_float_minus_int_dn": float(np.abs(yf - yi).max()),
        "macs_per_pixel": qm.macs_per_pixel(), "radius": qm.radius(), "parameters": nparam,
        "label": "synthetic validation (simraw twin); not a phone measurement",
    }
    log(json.dumps(metrics, indent=1))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1))
    prov = {
        "model": f"{name}.hsnn", "sha256": sha, "task": args.task, "format": "HSNN v1 (docs/NN_FORMAT.md)",
        "training_code_commit": git_rev(), "training_run": args.run_url, "seed": args.seed,
        "args": vars(args), "framework": f"torch {torch.__version__}",
        "datasets": [{"name": "simraw procedural scenes", "source": "python/holoscope/nn/simraw.py",
                      "licence": "Apache-2.0 (generated by this repository's code; no external data)"}],
        "noise_model": "Poisson-Gaussian, a ~ logU(0.05, 2.0) DN/e-, b ~ logU(0.5, 30) DN^2 (placeholder ranges "
                       "until hs-capture's calibrated model lands)",
        "metrics": metrics,
    }
    (out / f"{name}.json").write_text(json.dumps(prov, indent=1))
    log("wrote", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
