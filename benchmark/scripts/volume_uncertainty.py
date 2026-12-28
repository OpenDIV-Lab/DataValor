"""Recalibrate bids in every paired source bootstrap and quantify transfer uncertainty."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def analyze(cfg, frame):
    cols = ["matches", "losses", "surplus", "shortfall"]
    sources = sorted(cfg["tasks"])
    cells = frame.groupby(["source", "factor"])[cols]
    if not cells.size().eq(36).all() or sorted(frame.source.unique()) != sources:
        raise ValueError("unbalanced sources")
    x = np.stack([cells.mean().loc[s].sort_index().to_numpy() for s in sources])
    if x.shape != (len(sources), 22, 4) or not np.isfinite(x).all():
        raise ValueError("bad grid")
    n = len(x)
    draws = np.random.default_rng(4071).multinomial(n, np.ones(n) / n, size=10000)
    counts = np.vstack([np.ones(n), draws, 1 - np.eye(n)])
    reference = counts @ x[:, 0] / counts.sum(1, keepdims=True)
    predicted = np.zeros_like(reference)
    for j in range(n):
        train = counts.copy()
        train[:, j] = 0
        if np.any(train.sum(1) == 0):
            raise ValueError("no calibration source")
        means = train @ x[:, :, 0]
        target = means[:, :1]
        bracket = (means[:, 1:-1] <= target) & (target <= means[:, 2:])
        if not bracket.any(axis=1).all():
            raise ValueError("outside volume grid")
        lo = bracket.argmax(1) + 1
        a, b = means[np.arange(len(train)), lo], means[np.arange(len(train)), lo + 1]
        w = np.divide(target[:, 0] - a, b - a, out=np.zeros_like(a), where=b != a)[:, None]
        predicted += counts[:, j : j + 1] * (x[j, lo] * (1 - w) + x[j, lo + 1] * w)
    predicted /= counts.sum(1, keepdims=True)
    if min(predicted[:, 0].min(), reference[:, 0].min()) <= 0:
        raise ValueError("undefined share")
    differences = predicted - reference
    differences[:, 1] = 100 * (
        predicted[:, 1] / predicted[:, 0] - reference[:, 1] / reference[:, 0]
    )
    return {
        metric: dict(
            point=float(v[0]),
            interval=np.percentile(v[1:10001], [2.5, 97.5]).tolist(),
            omit_one=dict(zip(sources, v[10001:].tolist(), strict=True)),
        )
        for metric, v in zip(
            ["matches", "loss_pp", "surplus", "shortfall"], differences.T, strict=True
        )
    }


if __name__ == "__main__":
    folder = Path(sys.argv[2])
    result = analyze(
        json.loads(Path(sys.argv[1]).read_text()),
        pd.read_csv(folder / "volume.csv", float_precision="round_trip"),
    )
    (folder / "uncertainty.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
