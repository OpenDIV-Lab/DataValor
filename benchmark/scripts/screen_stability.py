"""Threshold and source sensitivity of the payment screen under fixed offers."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path

import numpy as np
from core_purchases import design_mean


def analyze(study, checks):
    tests = {
        p.stem: np.array(json.loads(p.read_text())["test_utility"])
        for p in (study / "evaluation/games").glob("*.json")
    }
    plans = {
        r["case_id"]: r
        for r in map(json.loads, (study / "selection/plans.jsonl").read_text().splitlines())
    }
    pairs = np.array([(1 << i) | (1 << j) for i, j in combinations(range(8), 2)])
    summaries = {}
    for b, file in [("15", "core.jsonl"), ("35", "core35.jsonl"), ("65", "core65.jsonl")]:
        groups = defaultdict(list)
        for r in map(json.loads, (checks / file).read_text().splitlines()):
            p = plans[r["case"]]
            m = r["mask"]
            t = (tests[r["bank"]] + tests[r["bank"].replace("--forest", "--logistic")]) / 2
            costs = list(map(Decimal, p["costs"]))
            paid = {int(k[1:]): Decimal(v) for k, v in r["receipts"].items()}
            asks = sum((costs[j] for j in paid), Decimal(0))
            total = sum(paid.values(), Decimal(0))
            for margin in [0, 5, 10]:
                scale = Decimal(100 - margin) * Decimal("1.10") / 100
                protection = sum(1 << j for j, v in paid.items() if v >= scale * costs[j])
                a = (m & ~pairs) | protection
                z = np.full_like(a, m) if total >= asks * scale else m & ~pairs
                groups[margin, r["method"]].append(
                    dict(r, changed=100 * (a != z).mean(), gap=100 * (t[a] - t[z]).mean())
                )
        for (margin, method), rows in groups.items():
            x = design_mean(rows, "changed")
            y = design_mean(rows, "gap")
            summaries[f"{margin}-{b}-{method}"] = (x, y)
    result = {}
    for margin in [0, 5, 10]:
        vals = [
            np.mean(list(v[0].values()))
            for k, v in summaries.items()
            if k.startswith(str(margin) + "-")
        ]
        result[str(margin)] = {
            str(limit): sum(int(a < limit) for a in vals) for limit in [0.5, 1, 2]
        }
        result[str(margin)]["zero"] = sum(int(a == 0) for a in vals)
    x, y = summaries["0-35-generalized_proportional_share"]
    result["leave_one_out"] = {
        k: 100 * (sum(y.values()) - y[k]) / (sum(x.values()) - x[k]) for k in x
    }
    result["sources"] = {k: dict(share=x[k] / sum(x.values()), gap=100 * y[k] / x[k]) for k in x}
    return result


if __name__ == "__main__":
    print(json.dumps(analyze(*map(Path, sys.argv[1:])), indent=2))
