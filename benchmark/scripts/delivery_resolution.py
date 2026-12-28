"""Compute a score-free upper bound before evaluating a payment comparison."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from math import comb
from pathlib import Path
from statistics import mean


def switch_rate(n, differing, shocks):
    if not (0 <= differing <= n and 0 <= shocks <= n):
        raise ValueError("invalid supplier counts")
    return 1 - comb(n - differing, shocks) / comb(n, shocks)


def analyze(study, checks):
    from core_purchases import design_mean

    plans = {
        p["case_id"]: p
        for p in map(json.loads, (study / "selection/plans.jsonl").read_text().splitlines())
    }
    result = {}
    for b, filename in [("15", "core.jsonl"), ("35", "core35.jsonl"), ("65", "core65.jsonl")]:
        by = defaultdict(list)
        for r in map(json.loads, (checks / filename).read_text().splitlines()):
            p = plans[r["case"]]
            costs = list(map(Decimal, p["costs"]))
            paid = {int(o[1:]): Decimal(c) for o, c in r["receipts"].items()}
            asks = sum((costs[j] for j in paid), Decimal(0))
            total = sum(paid.values(), Decimal(0))
            for pct in [5, 10, 20, 50]:
                scale = Decimal(100 + pct) / 100
                differs = sum(
                    (v >= scale * costs[j]) != (total >= scale * asks) for j, v in paid.items()
                )
                by[r["method"], pct].append(dict(r, prob=100 * switch_rate(len(costs), differs, 2)))
        for (name, pct), rows in by.items():
            result[f"{b}-{name}-{pct}"] = mean(design_mean(rows, "prob").values())
    return result


if __name__ == "__main__":
    study, checks = map(Path, sys.argv[1:3])
    rates = analyze(study, checks)
    if len(sys.argv) == 3:
        print(json.dumps(rates, indent=2))
        raise SystemExit(0)
    observed = json.loads((checks / "support.json").read_text())
    for b, methods in observed.items():
        for name, row in methods.items():
            if (
                abs(rates[f"{b}-{name}-10"] - row["different"]) > 1e-10
                or abs(row["allocation"]) > row["different"] + 1e-10
            ):
                raise ValueError("bound or enumeration mismatch")
    print(json.dumps(rates, indent=2))
