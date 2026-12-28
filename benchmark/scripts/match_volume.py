"""Compare disjoint pricing with mechanical bid shrinkage at matched expected McAfee volume."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from linked_market import account, build_registry, clear, prices, value

GRID = [i / 20 for i in range(21)]


def market_grid(cfg, banks, halves):
    registry = build_registry()
    method = registry.create("mcafee")
    rows = []
    for key, v in sorted(banks.items()):
        for side, t in enumerate(halves[key]):
            mask = value(dict(v, validation=t), registry)["choices"]["shapley_exact"]
            for scale in cfg["price_scales"]:
                for factor in [-1] + GRID:
                    u = halves[key][1 - side] if factor == -1 else t
                    case = prices(cfg, u[mask] - u[0], 1 if factor == -1 else factor, scale)
                    outcome = clear(method, case, 13)
                    rows.append((key, mask, side, scale, factor, case, outcome))
    return rows


def mixture(volumes, target):
    for low, high in zip(GRID, GRID[1:]):
        if volumes[low] <= target <= volumes[high]:
            delta = volumes[high] - volumes[low]
            w = (target - volumes[low]) / delta if delta else 0
            return {low: 1 - w, high: w}
    raise ValueError("volume outside grid")


def compute(cfg, root):
    banks, halves = [json.loads((root / f"{n}.json").read_text()) for n in ["validation", "halves"]]
    orders = market_grid(cfg, banks, halves)
    volumes = {f: np.mean([len(r[-1]["pairs"]) for r in orders if r[4] == f]) for f in [-1] + GRID}
    weights = mixture(volumes, volumes[-1])
    tests = json.loads((root / "test.json").read_text())
    rows = []
    for key, mask, side, scale, factor, case, result in orders:
        scores = tests[key]
        actual = prices(cfg, scores[mask] - scores[0], 1, scale)
        metrics = account(result, case, actual)
        shortfall = sum(
            max(0, float(v) - float(actual.bids[b]))
            for b, s, v in result["payments"]
            if b in actual.bids
        )
        rows.append(
            [
                banks[key]["source"],
                key,
                mask,
                side,
                scale,
                factor,
                metrics[0],
                metrics[2],
                metrics[6],
                shortfall,
            ]
        )
    frame = pd.DataFrame(
        rows, columns="source key mask side scale factor matches surplus losses shortfall".split()
    )
    out = {"mixture": weights}
    for name, policy in [("same", {1: 1}), ("separate", {-1: 1}), ("matched", weights)]:
        block = frame[frame.factor.isin(policy)].copy()
        cols = ["matches", "surplus", "losses", "shortfall"]
        block[cols] = block[cols].mul(block.factor.map(policy), axis=0)
        by = block.groupby(["source", "key", "side", "scale"])[cols].sum().groupby("source").mean()
        agg = by.mean().to_dict()
        out[name] = dict(**agg, share=agg["losses"] / agg["matches"], sources=by.to_dict("index"))
    if abs(out["separate"]["matches"] - out["matched"]["matches"]) > 1e-10:
        raise ValueError("volume mismatch")
    # Calibrate without using the held source's trade counts or test labels.
    rates = frame.groupby(["source", "factor"]).matches.mean().unstack()
    held = {}
    for src in rates.index:
        others = rates.drop(index=src).mean().to_dict()
        policy = mixture(others, others[-1])
        cols = ["matches", "surplus", "losses", "shortfall"]
        cell = frame[frame.source == src].groupby("factor")[cols].mean()
        held[src] = dict(
            weights=policy, **sum(w * cell.loc[f] for f, w in policy.items()).to_dict()
        )
    agg = {metric: float(np.mean([x[metric] for x in held.values()])) for metric in cols}
    out["held_source"] = dict(**agg, share=agg["losses"] / agg["matches"], sources=held)
    return out, frame


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    out, frame = compute(json.loads(args.config.read_text()), args.root)
    for name, data in [
        ("volume.json", json.dumps(out, indent=2, allow_nan=False) + "\n"),
        ("volume.csv", frame.to_csv(index=False)),
    ]:
        path = args.root / name
        if args.verify:
            if path.read_text() != data:
                raise ValueError(name)
        else:
            path.write_text(data)
