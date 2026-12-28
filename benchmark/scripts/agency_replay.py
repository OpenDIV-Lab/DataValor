"""Time-paired buyer units and listing profiles with source-disjoint diagnostics."""

import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal as D
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from core_purchases import METHODS
from datamechbench.market_contract import payment_totals
from datamechbench.methods.procurement_truthful import _EXACT_ORACLE_CACHE
from datamechbench.models import ProcurementInput
from datamechbench.runner import build_registry


def run(job):
    unit, period, bank, raw = job
    g = json.loads(bank.read_text())
    owners = tuple(g["owner_ids"])
    f = g["feature_tables"]["1.0"]
    rank = np.random.default_rng(2137).permutation(8)
    amounts = np.array(raw) / np.median(raw)
    costs = dict(zip(owners, [D(str(round(float(amounts[i]), 10))) for i in rank], strict=True))
    masks = {frozenset(o for i, o in enumerate(owners) if j >> i & 1): j for j in range(256)}
    registry = build_registry()
    rows = []
    for fraction in (15, 25, 35):
        budget = sum(costs.values()) * fraction / 100
        case = ProcurementInput(
            owners,
            costs,
            budget,
            lambda ids: f[masks[frozenset(ids)]],
            {o: f[1 << j] for j, o in enumerate(owners)},
        )
        best = max(f[m] for ids, m in masks.items() if sum(costs[o] for o in ids) <= budget)
        if not best:
            raise ValueError("no support")
        row = [unit, period, bank.stem, fraction, amounts[-1] / amounts[0], best]
        for name in METHODS:
            obj = registry.create(name)
            prob = {"cgl_randomized": 0.6, "jt_random_eom": 0.5}.get(name, 0)
            score = 0
            for draw, w in [(13, 1 - prob), (71, prob)] if prob else [(13, 1)]:
                result = obj.allocate(case, draw)
                _, paid = payment_totals(result)
                if (
                    set(paid) != set(result.selected_ids)
                    or sum(paid.values()) > budget
                    or any(a < costs[o] for o, a in paid.items())
                ):
                    raise ValueError("contract")
                score += w * f[masks[frozenset(paid)]] / best
            if score > 1.00000001:
                raise ValueError("oracle")
            row.append(score)
        rows.append(row)
    _EXACT_ORACLE_CACHE.clear()
    return rows


def summary(frame):
    result = {}
    for name in ["feb", "oct", "listing", "compressed"]:
        d = frame[frame.period == name]
        x = d.groupby("unit")[METHODS].mean()
        if name in ("listing", "compressed"):
            x = x.groupby(x.index.str.split("--").str[0]).mean()
        result[name] = dict(
            means=x.mean().to_dict(),
            pairs={
                a + "-" + b: float(x[a].mean() - x[b].mean()) for a, b in combinations(METHODS, 2)
            },
            units=len(x),
        )
    a, b = [result[n]["pairs"] for n in ["feb", "oct"]]
    for t in [0.01, 0.05, 0.10]:
        keys = [k for k in a if abs(a[k]) > t]
        result[str(t)] = dict(
            feb=len(keys),
            oct=sum(abs(v) > t for v in b.values()),
            repeat=sum(b[k] * np.sign(a[k]) > t for k in keys),
        )
    for label in ["compressed", "listing"]:
        result[label]["resolved"] = sum(abs(x) > 0.05 for x in result[label]["pairs"].values())
        result[label]["median_spread"] = float(frame[frame.period == label].spread.median())
    result["transfer"] = {
        k: sum(
            np.sign(x) * result[k]["pairs"][pair] > 0.05 for pair, x in a.items() if abs(x) > 0.05
        )
        for k in ["compressed", "listing"]
    }
    return result


def main(root):
    study = root / "audit_v1"
    inputs = json.loads((study / "agency.json").read_text())["profiles"]
    games = sorted((root / "screen_inputs_v1/selection/games").glob("*.json"))
    if len(games) != 39 or len(inputs) != 678:
        raise ValueError("incomplete")
    jobs = []
    for k, pair in inputs.items():
        game = games[int(hashlib.sha256(k.encode()).hexdigest(), 16) % len(games)]
        jobs.extend((k, m, game, r["prices"]) for m, r in zip(["feb", "oct"], pair, strict=True))
    profiles = json.loads((root / "independent_holdout_v1/price_profiles.json").read_text())
    for r in profiles:
        stats = r["raw_price_statistics"]
        raw = np.interp(
            np.arange(8) + 0.5,
            [0, 2, 4, 6, 8],
            np.log([stats[k] for k in ["minimum", "q25", "median", "q75", "maximum"]]),
        )
        jobs.extend((r["cohort_id"], "listing", g, np.exp(raw)) for g in games)
        jobs.extend(
            (r["cohort_id"], "compressed", g, sorted(map(float, r["reported_costs"].values())))
            for g in games
        )
    with ProcessPoolExecutor(max_workers=8) as pool:
        rows = [r for block in pool.map(run, jobs, chunksize=5) for r in block]
    df = pd.DataFrame(
        rows, columns=["unit", "period", "bank", "budget", "spread", "oracle"] + METHODS
    )
    for name, data in [
        ("efficiency.csv", df.to_csv(index=False)),
        ("resolution.json", json.dumps(summary(df), indent=2, default=int) + "\n"),
    ]:
        if "--verify" in sys.argv:
            if (study / name).read_text() != data:
                raise ValueError(name)
        else:
            (study / name).write_text(data)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
