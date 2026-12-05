#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Train a learned-enhancement model on synthetic bursts and export it as an HSNN integer model.

Runs on Kaggle or Colab (never on the laptop): see training/README.md. Steps, all logged to <out>/log.txt:
 1. generate synthetic training and validation samples with python/holoscope/nn/simraw.py (procedural scenes, no
    external dataset) and the classical baselines in python/holoscope/nn/baselines.py;
 2. train a small residual CNN in float (PyTorch) on the baseline's output against the noise-free truth, with L1 plus\n    optional penalties on gradient error (ringing, invented edges) and on doing worse than the baseline per pixel;\n    --sweep trains one model per pair of penalty weights on the same data;
 3. quantise it (python/holoscope/nn/quant.py) with activation scales calibrated on training samples;
X    (bit-identical with the phone) when it is built, else with the numpy twin;
 5. write <out>/<name>.hsnn, <name>.json (provenance), <name>.metrics.json (per scene kind on the held-out set),\n    metrics.json and selection.json (the selection rule applied to the sweep).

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

# hs-capture's calibrated noise model of the test phone's camera 0 (noise_cal run cnc1, ISO 100-800, 10-bit RAW):
# variance = SHOT_PER_ISO * ISO * signal + READ_PER_ISO2 * ISO^2 + READ_FLOOR (DN^2).
SHOT_PER_ISO, READ_PER_ISO2, READ_FLOOR = 0.005114, 7.62e-6, 1.497


def sample_noise(rng: np.random.Generator) -> simraw.Noise:
    """Half the samples: the phone's calibrated model at ISO ~ logU(50, 1600), each term jittered by logU(0.8, 1.25)
    (other units of the same model, extrapolation past the calibrated ISO 100-800). Half: a generic Poisson-Gaussian
    range for other phones, a ~ logU(0.05, 5) DN, b ~ logU(0.5, 30) DN^2."""
    if rng.uniform() < 0.5:
        iso = float(np.exp(rng.uniform(np.log(50.0), np.log(1600.0))))
        j = np.exp(rng.uniform(np.log(0.8), np.log(1.25), 2))
        return simraw.Noise(a=float(SHOT_PER_ISO * iso * j[0]), b=float((READ_PER_ISO2 * iso ** 2 + READ_FLOOR) * j[1]))
    return simraw.Noise(a=float(np.exp(rng.uniform(np.log(0.05), np.log(5.0)))),
                        b=float(np.exp(rng.uniform(np.log(0.5), np.log(30.0)))))


def _scene(rng: np.random.Generator, size: int) -> tuple[np.ndarray, int]:
    """A training scene for a burst of size x size sensor pixels (the grid make_burst renders on) and its kind index
    in simraw.SCENE_KINDS."""
    n = (size + 16) * simraw.FINE
    sc, kind = simraw.random_scene_kind(rng, n, simraw.Camera().object_pixel_um / simraw.FINE)
    return sc, simraw.SCENE_KINDS.index(kind)


def make_denoise(seed: int) -> tuple[np.ndarray, np.ndarray, int]:
    rng = np.random.default_rng(seed)
    noise = sample_noise(rng)
    sc, kind = _scene(rng, 96)
    b = simraw.make_burst(rng, 96, 8, noise=noise, scene=sc, motion_px=float(rng.uniform(0, 1.5)))
    merged, neff = baselines.merge_raw(b.raw, noise)
    sig = baselines.merged_sigma(merged, neff, noise)
    x = np.concatenate([simraw.pack(merged), simraw.pack(sig)]).astype(np.float32)
    y = simraw.pack(b.clean_raw).astype(np.float32)
    return x, y, kind


def make_sr(seed: int) -> tuple[np.ndarray, np.ndarray, int]:
    rng = np.random.default_rng(seed)
    noise = sample_noise(rng)
    sc, kind = _scene(rng, 64)
    b = simraw.make_burst(rng, 64, 8, noise=noise, scene=sc, motion_px=float(rng.uniform(0.3, 1.5)))
    x = baselines.kr_sr(b.raw).astype(np.float32)
    return x, b.truth_2x, kind


def dataset(task: str, seeds: range, workers: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    fn = make_denoise if task == "denoise" else make_sr
    t0 = time.time()
    with Pool(workers) as p:
        rows = p.map(fn, seeds, chunksize=8)
    kinds = np.array([k for _, _, k in rows])
    log(f"generated {len(rows)} {task} samples in {time.time() - t0:.0f} s with {workers} workers; kinds "
        + ", ".join(f"{simraw.SCENE_KINDS[i]} {int((kinds == i).sum())}" for i in range(len(simraw.SCENE_KINDS))))
    return np.stack([a for a, _, _ in rows]), np.stack([b for _, b, _ in rows]), kinds


# ------------------------------------------------------------------------------------------------ loss

def loss_terms(out, base, y):
    """L1 to the truth; L1 of the horizontal and vertical differences (penalises ringing and invented edges that a
    plain L1 averages away); and the do-no-harm hinge: per pixel, the amount by which the model's error exceeds the
    classical baseline's."""
    l1 = (out - y).abs().mean()
    grad = ((out.diff(dim=-1) - y.diff(dim=-1)).abs().mean() + (out.diff(dim=-2) - y.diff(dim=-2)).abs().mean())
    harm = ((out - y).abs() - (base - y).abs()).clamp(min=0).mean()
    return l1, grad, harm


def parse_sweep(s: str) -> list[tuple[float, float]]:
    """'g:h,g:h' -> [(lambda_grad, lambda_harm), ...]."""
    return [(float(a), float(b)) for a, b in (p.split(":") for p in s.split(","))]


def select(results: list[dict], max_harm_rate: float = 0.10) -> dict:
    """The selection rule of training/runs/2026-12-04-colab-r2/PLAN.md, fixed before training. A configuration
    qualifies if, on the held-out validation set and in every scene kind, its integer model's mean PSNR is >= the
    baseline's and it is worse than the baseline (RMS) on at most max_harm_rate of the samples. Among those, the
    highest overall integer PSNR wins. No qualifier: no candidate."""
    ok = [r for r in results if all(k["psnr_db_int"] >= k["psnr_db_baseline"] and k["harm_rate"] <= max_harm_rate
                                    for k in r["per_kind"].values())]
    best = max(ok, key=lambda r: r["psnr_db_int"]) if ok else None
    return {"rule": "every kind: int PSNR >= baseline PSNR and harm rate <= %.2f; then max overall int PSNR"
                    % max_harm_rate,
            "qualified": [r["name"] for r in ok], "selected": best["name"] if best else None}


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


def train_and_export(args, xtr, ytr, xva, yva, kva, lam_grad: float, lam_harm: float, name: str, out: Path,
                     device) -> dict:
    import torch

    torch.manual_seed(args.seed)
    xtr_f, ytr_f = xtr * FLOAT_PER_DN, ytr * FLOAT_PER_DN
    cout = arch(args.task)[3]
    model = build_torch(args.task, args.hidden or None, args.layers or None).to(device)
    nparam = sum(p.numel() for p in model.parameters())
    log(f"[{name}] lambda_grad {lam_grad} lambda_harm {lam_harm} parameters {nparam}")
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
        l1, grad, harm = loss_terms(model(xb), xb[:, :cout], yb)
        loss = l1 + lam_grad * grad + lam_harm * harm
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
        if step % 1000 == 0 or step == args.steps - 1:
            log(f"[{name}] step {step} l1_dn {l1.item() / FLOAT_PER_DN:.3f} grad_dn {grad.item() / FLOAT_PER_DN:.3f} "
                f"harm_dn {harm.item() / FLOAT_PER_DN:.3f} t {time.time() - t0:.0f}s")

    model.eval()
    convs = float_convs(model)
    calib = xtr_f[: min(256, len(xtr_f))]
    amax = hidden_activation_max(model, calib, device)
    act_scales = [1.25 * a / 32767.0 for a in amax]
    log(f"[{name}] hidden activation max (float units)", [round(a, 4) for a in amax])
    qm = quant.build_residual_model(convs, INT_SCALE, act_scales, cout)
    data = hsnn.serialize(qm)
    (out / f"{name}.hsnn").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()

    with torch.no_grad():
        yf = np.concatenate([model(torch.from_numpy(xva[i:i + 32] * FLOAT_PER_DN).to(device)).cpu().numpy()
                             for i in range(0, len(xva), 32)]) / FLOAT_PER_DN
    yi, int_backend = run_int(qm, data, xva)
    base_out = xva[:, :cout]
    pb = np.array([psnr(base_out[i], yva[i]) for i in range(len(xva))])
    pf = np.array([psnr(yf[i], yva[i]) for i in range(len(xva))])
    pi = np.array([psnr(yi[i], yva[i]) for i in range(len(xva))])
    per_kind = {}
    for k, kname in enumerate(simraw.SCENE_KINDS):
        sel = kva == k
        if sel.any():
            per_kind[kname] = {"samples": int(sel.sum()), "psnr_db_baseline": float(pb[sel].mean()),
                               "psnr_db_int": float(pi[sel].mean()), "harm_rate": float((pi[sel] < pb[sel]).mean())}
    metrics = {
        "task": args.task, "name": name, "sha256": sha, "val_samples": len(xva), "int_backend": int_backend,
        "lambda_grad": lam_grad, "lambda_harm": lam_harm,
        "psnr_db_baseline": float(pb.mean()), "psnr_db_float": float(pf.mean()), "psnr_db_int": float(pi.mean()),
        "harm_rate": float((pi < pb).mean()), "per_kind": per_kind,
        "max_abs_float_minus_int_dn": float(np.abs(yf - yi).max()),
        "macs_per_pixel": qm.macs_per_pixel(), "radius": qm.radius(), "parameters": nparam,
        "label": "synthetic held-out validation (simraw twin); not a phone measurement",
    }
    log(json.dumps(metrics, indent=1))
    (out / f"{name}.metrics.json").write_text(json.dumps(metrics, indent=1))
    prov = {
        "model": f"{name}.hsnn", "sha256": sha, "task": args.task, "format": "HSNN v1 (docs/NN_FORMAT.md)",
        "training_code_commit": git_rev(), "training_run": args.run_url, "seed": args.seed,
        "args": vars(args), "loss": {"l1": 1.0, "grad_l1": lam_grad, "do_no_harm_hinge": lam_harm},
        "framework": f"torch {torch.__version__}",
        "datasets": [{"name": "simraw procedural scenes (dead leaves, card patterns with paper grain, blank paper, "
                              "edges)", "source": "python/holoscope/nn/simraw.py",
                      "licence": "Apache-2.0 (generated by this repository's code; no external data)",
                      "held_out": "G-NN-HAL-1 targets (fixed layouts, grain seed simraw.HAL_GRAIN_SEED) are never "
                                  "generated for training"}],
        "noise_model": "Poisson-Gaussian: half from hs-capture's calibrated camera-0 model (shot 0.005114*ISO, read "
                       "7.62e-6*ISO^2 + 1.497 DN^2; ISO logU(50, 1600), terms jittered logU(0.8, 1.25)), half generic "
                       "(a logU(0.05, 5), b logU(0.5, 30))",
        "metrics": metrics,
    }
    (out / f"{name}.json").write_text(json.dumps(prov, indent=1))
    log("wrote", name)
    return metrics


def main() -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["denoise", "sr"], required=True)
    ap.add_argument("--train", type=int, default=6000)
    ap.add_argument("--val", type=int, default=600)
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--hidden", type=int, default=0)
    ap.add_argument("--layers", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261204)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--sweep", default="0:0", help="loss weights 'lambda_grad:lambda_harm,...', one model each")
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default="")
    ap.add_argument("--run-url", default="", help="training run link recorded in the provenance")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    LOG = str(out / "log.txt")
    name = args.name or f"hs_{args.task}_v1"
    import torch

    np.random.seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log(f"task {args.task} name {name} device {device} "
        f"{torch.cuda.get_device_name(0) if device.type == 'cuda' else platform.processor()} torch {torch.__version__}"
        f" commit {git_rev()}")

    # Disjoint seed ranges: training, held-out validation (selection); calibration is a training subset.
    base = args.seed * 1000
    xtr, ytr, _ = dataset(args.task, range(base, base + args.train), args.workers)
    xva, yva, kva = dataset(args.task, range(base + 10_000_000, base + 10_000_000 + args.val), args.workers)
    sweep = parse_sweep(args.sweep)
    results = []
    for lg, lh in sweep:
        nm = name if len(sweep) == 1 else f"{name}_g{lg:g}_h{lh:g}"
        results.append(train_and_export(args, xtr, ytr, xva, yva, kva, lg, lh, nm, out, device))
    sel = select(results)
    log("selection", json.dumps(sel))
    (out / "selection.json").write_text(json.dumps(sel, indent=1))
    (out / "metrics.json").write_text(json.dumps(results, indent=1))
    return 0

if __name__ == "__main__":
    sys.exit(main())
