"""Explain the Random EOM result directly from affordable singletons and the coverage oracle."""

import json
import sys
from decimal import Decimal as D
from pathlib import Path

import numpy as np
import pandas as pd


def diagnose(root):
    data = root / "audit_v1"
    sample = json.loads((data / "listing_sample.json").read_text())
    panel = pd.read_csv(data / "listing_draws.csv", float_precision="round_trip")
    games = {
        p.stem: json.loads(p.read_text())["feature_tables"]["1.0"]
        for p in (root / "screen_inputs_v1/selection/games").glob("*.json")
    }
    rank = np.random.default_rng(2137).permutation(8)
    rows = []
    for r in panel.itertuples():
        raw = np.array(sample[r.unit][r.draw])
        prices = [D(str(round(float(x), 10))) for x in (raw / np.median(raw))[rank]]
        f = games[r.bank]
        available = [j for j, p in enumerate(prices) if p <= sum(prices) * r.budget / 100]
        first = max(available, key=lambda j: (f[1 << j] / float(prices[j]), f[1 << j], -j))
        stop = f[1 << first] > 0.5 * r.oracle
        singleton = max(f[1 << j] for j in available) / r.oracle
        greedy = 2 * r.jt_random_eom - singleton
        if abs(greedy) > 0.50000001 or greedy < -1e-9 or stop != (abs(greedy) < 1e-9):
            raise ValueError("branch mismatch")
        rows.append([r.platform, r.unit, float(stop), singleton, greedy])
    frame = pd.DataFrame(rows, columns=["platform", "unit", "empty", "singleton", "greedy"])
    grouped = frame.groupby(["platform", "unit"]).mean().groupby(level=0).mean()
    return dict(
        raw_empty=int(frame["empty"].sum()),
        rows=len(rows),
        weighted=grouped.mean().to_dict(),
        platforms=grouped.to_dict("index"),
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    dest = root / "audit_v1/branch.json"
    text = json.dumps(diagnose(root), indent=2) + "\n"
    if "--verify" in sys.argv:
        if dest.read_text() != text:
            raise ValueError("mismatch")
    else:
        dest.write_text(text)
