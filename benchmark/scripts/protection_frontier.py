"""Exact one-seller risk allocation from buyer-visible coverage and asks."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

from datamechbench.feature_market_analysis import hierarchical_mean


def frontier(scores, costs, budget, selected, rate=Decimal("0.10")):
    """Return protection masks for cost-first, proportional and optimal coverage."""
    n = len(costs)
    ids = [i for i in range(n) if selected >> i & 1]
    paid = sum((costs[i] for i in ids), Decimal(0))
    slack = budget - paid
    if slack < 0 or rate <= 0 or any(c <= 0 for c in costs):
        raise ValueError("invalid protection instance")

    def price(mask):
        return sum((rate * costs[i] for i in ids if mask >> i & 1), Decimal(0))

    losses = {i: scores[selected] - scores[selected ^ (1 << i)] for i in ids}

    def gain(mask):
        return sum(losses[i] for i in ids if mask >> i & 1)

    cheap = 0
    for i in sorted(ids, key=costs.__getitem__):
        candidate = cheap | (1 << i)
        if price(candidate) <= slack:
            cheap = candidate
    current = selected
    feasible = []
    while True:
        if price(current) <= slack:
            feasible.append(current)
        if not current:
            break
        current = (current - 1) & selected
    best = max(feasible, key=lambda m: (gain(m), m.bit_count(), -price(m), -m))
    return dict(
        proportional=selected if price(selected) <= slack else 0, cheapest=cheap, coverage=best
    )


def analyze(root, output):
    games = {p.stem: json.loads(p.read_text()) for p in (root / "selection/games").glob("*.json")}
    plans = []
    with output.open("w") as stream:
        for line in (root / "selection/plans.jsonl").read_text().splitlines():
            r = json.loads(line)
            g = games[r["bank_id"]]
            cost = list(map(Decimal, r["costs"]))
            scores = g["feature_tables"][str(r["width"])]
            r["protection"] = frontier(scores, cost, Decimal(r["budget"]), r["feature_mask"])
            print(json.dumps([r["case_id"], r["protection"]]), file=stream)
            plans.append(r)
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (root / "evaluation/games").glob("*.json")
    }
    data = defaultdict(list)
    for r in plans:
        selected = r["feature_mask"]
        scores = games[r["bank_id"]]["feature_tables"][str(r["width"])]
        test = tests[r["bank_id"]]
        for policy, protected in r["protection"].items():
            outcomes = [selected if protected >> i & 1 else selected & ~(1 << i) for i in range(8)]
            row = dict(
                r,
                accuracy=100 * mean(test[i] for i in outcomes),
                coverage=mean(scores[i] for i in outcomes),
                refusal=100 * (selected ^ protected).bit_count() / 8,
            )
            data[policy].append(row)
    result = {}
    for name, rows in data.items():
        for key, group in [
            ("overall", rows),
            (
                "tight",
                [
                    r
                    for r in rows
                    if r["partition"] == "feature_cluster" and float(r["budget_ratio"]) == 0.15
                ],
            ),
        ]:
            result[name + "-" + key] = {
                k: mean(hierarchical_mean(group, k).values())
                for k in ("accuracy", "coverage", "refusal")
            }
    return result


if __name__ == "__main__":
    print(json.dumps(analyze(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
