"""Run native acquisition rules on sampled within-cohort listing prices."""

import csv
import hashlib
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from agency_replay import METHODS, run


def sample(raw, root):
    if (
        hashlib.sha256(raw.read_bytes()).hexdigest()
        != "da52984717826792ec0f69db83f1eaf831b4c5c127fc15771a0a74153b32469a"
    ):
        raise ValueError("CSV drift")
    prices = defaultdict(list)
    with raw.open(newline="") as f:
        for r in csv.DictReader(f):
            if float(r["price"]) > 0:
                prices[r["platform"].strip(), r["price_mode"].strip()].append(float(r["price"]))
    samples = {}
    rng = np.random.default_rng(383)
    for p in json.loads((root / "independent_holdout_v1/price_profiles.json").read_text()):
        values = prices[p["platform"], p["price_mode"]]
        if len(values) != p["source_row_count"]:
            raise ValueError("source count")
        rows = []
        for _ in range(117):
            x = rng.choice(values, 8, replace=False)
            rows.append((x / np.median(x)).tolist())
        samples[p["cohort_id"]] = rows
    return samples


def evaluate(root, samples):
    games = sorted((root / "screen_inputs_v1/selection/games").glob("*.json"))
    if len(games) != 39:
        raise ValueError("games")
    jobs = [
        (cohort, i, games[i % 39], r)
        for cohort, rows in samples.items()
        for i, r in enumerate(rows)
    ]
    with ProcessPoolExecutor(max_workers=8) as pool:
        rows = [r for block in pool.map(run, jobs, chunksize=4) for r in block]
    frame = pd.DataFrame(
        rows, columns=["unit", "draw", "bank", "budget", "spread", "oracle"] + METHODS
    )
    frame["spread"] = [max(raw) / min(raw) for *_, raw in jobs for _ in range(3)]
    frame["platform"] = frame.unit.str.split("--").str[0]
    x = frame.groupby("unit")[METHODS].mean()
    panel = x.groupby(x.index.str.split("--").str[0]).mean()

    def gaps(data):
        return {a + "-" + b: float(data[a] - data[b]) for a, b in combinations(METHODS, 2)}

    base = gaps(panel.mean())
    feb = json.loads((root / "audit_v1/resolution.json").read_text())["feb"]["pairs"]
    leave = [gaps(panel.drop(index=k).mean()) for k in panel.index]
    return frame, dict(
        rows=len(frame),
        means=panel.mean().to_dict(),
        differences=base,
        platforms=panel.to_dict("index"),
        median_spread=float(frame.spread.median()),
        resolved={str(t): sum(abs(x) > t for x in base.values()) for t in [0.01, 0.05, 0.1]},
        stable=[
            k
            for k, x in base.items()
            if abs(x) > 0.05 and all(p[k] * np.sign(x) > 0.05 for p in leave)
        ],
        repeat=[k for k, x in feb.items() if abs(x) > 0.05 and base[k] * np.sign(x) > 0.05],
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    folder = root / "audit_v1"
    p = folder / "listing_sample.json"
    if sys.argv[2] == "--verify":
        samples = json.loads(p.read_text())
    else:
        samples = sample(Path(sys.argv[2]), root)
        p.write_text(json.dumps(samples) + "\n")
    frame, summary = evaluate(root, samples)
    for k, s in [
        ("listing_draws.csv", frame.to_csv(index=False)),
        ("listings.json", json.dumps(summary, indent=2) + "\n"),
    ]:
        if sys.argv[2] == "--verify":
            if (folder / k).read_text() != s:
                raise ValueError(k)
        else:
            (folder / k).write_text(s)
