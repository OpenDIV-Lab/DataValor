"""Replay a fixed deterministic contrast on buyers outside the development panel."""

import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from agency_replay import METHODS, run


def evaluate(job):
    unit, bank, prices, seed, budget = job
    ordered = np.random.default_rng(seed).permutation(prices)
    record = next(row for row in run((unit, "nov", bank, ordered)) if row[3] == budget)
    return [unit, bank.stem.split("--")[0], seed, max(prices) / min(prices), *record[6:]]


def report(df):
    if (
        df.duplicated(["unit", "seed"]).any()
        or df.groupby("unit").size().ne(3).any()
        or df.groupby("unit").source.nunique().ne(1).any()
    ):
        raise ValueError("assignment mismatch")
    x = df.assign(gap=100 * (df.cgl_deterministic - df.jt_greedy_tm))
    x = x.groupby(["source", "unit"])[["gap", "spread"]].mean().reset_index()

    def stats(group):
        a = group.groupby("source").gap.agg(["sum", "size"]).to_numpy()
        samples = a[np.random.default_rng(704).integers(len(a), size=(10000, len(a)))].sum(axis=1)
        lo, hi = np.quantile(samples[:, 0] / samples[:, 1], [0.025, 0.975])
        return dict(
            units=len(group),
            sources=len(a),
            gap=float(group.gap.mean()),
            interval=[float(lo), float(hi)],
            positive_sources=int((a[:, 0] > 0).sum()),
            above_five=int((a[:, 0] > 5 * a[:, 1]).sum()),
            individual_above_five=int((group.gap > 5).sum()),
            individual_negative=int((group.gap < -1e-9).sum()),
        )

    return dict(full=stats(x), narrow=stats(x[x.spread <= 50]), wide=stats(x[x.spread > 50]))


def main(root):
    path = root / "audit_v1"
    plan = json.loads((path / "replication_plan.json").read_text())
    units = json.loads((path / "november.json").read_text())["profiles"]
    if units.keys() & json.loads((path / "agency.json").read_text())["profiles"].keys():
        raise ValueError("unit leakage")
    banks = sorted((root / "screen_inputs_v1/selection/games").glob("*.json"))
    if len(banks) != 39 or any(r[0]["count"] < plan["minimum"] for r in units.values()):
        raise ValueError("input drift")
    jobs = [
        (
            u,
            banks[int(hashlib.sha256(u.encode()).hexdigest(), 16) % 39],
            r[0]["prices"],
            s,
            plan["budget"],
        )
        for u, r in units.items()
        for s in plan["assignment_seeds"]
    ]
    with ProcessPoolExecutor(max_workers=10) as pool:
        df = pd.DataFrame(
            list(pool.map(evaluate, jobs, chunksize=4)),
            columns=["unit", "source", "seed", "spread", *METHODS],
        )
    for name, data in [
        ("replication.csv", df.to_csv(index=False)),
        ("replication.json", json.dumps(report(df), indent=2) + "\n"),
    ]:
        if "--verify" in sys.argv:
            if (path / name).read_text() != data:
                raise ValueError(name)
        else:
            (path / name).write_text(data)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
