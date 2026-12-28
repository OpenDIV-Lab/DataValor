"""Keep allocations and offers fixed, enumerate single and paired cost shocks."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import mean

from core_purchases import design_mean


def retained(t, m, p, k):
    return 100 * mean(
        t[m & ~(sum(1 << j for j in indices) & ~p)] for indices in combinations(range(8), k)
    )


def check(study, checks):
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
    }
    plans = {
        r["case_id"]: r
        for r in map(json.loads, (study / "selection/plans.jsonl").read_text().splitlines())
        if float(r["budget_ratio"]) == 0.15 and r["partition"] == "feature_cluster"
    }
    policies = dict(map(json.loads, (checks / "plans.jsonl").read_text().splitlines()))
    by = defaultdict(list)
    for key, r in plans.items():
        t = tests[r["bank_id"]]
        m = r["feature_mask"]
        p = policies[key]
        changed = int(p["cheapest"] != p["coverage"])
        for name, protected in dict(p, asks=0).items():
            by[name].append(
                dict(
                    r,
                    changed=changed,
                    single=retained(t, m, protected, 1),
                    pair=retained(t, m, protected, 2),
                )
            )
    for line in (checks / "core.jsonl").read_text().splitlines():
        row = json.loads(line)
        r = plans[row["case"]]
        if not row["qualified"]:
            raise ValueError("cash check failed")
        m = row["mask"]
        p = sum(
            1 << int(o[1:])
            for o, v in row["receipts"].items()
            if Decimal(v) >= Decimal(r["costs"][int(o[1:])]) * Decimal("1.10")
        )
        for model in ("forest", "logistic"):
            t = tests[row["bank"].replace("--forest", "--" + model)]
            by[row["method"]].append(
                dict(
                    r,
                    method=row["method"],
                    case=row["case"],
                    seed=row["seed"],
                    predictor=model,
                    single=retained(t, m, p, 1),
                    pair=retained(t, m, p, 2),
                    pair_asks=retained(t, m, 0, 2),
                )
            )
    results = {}
    for name, rows in by.items():
        results[name] = {
            k: mean(design_mean(rows, k).values())
            for k in ["changed", "single", "pair", "pair_asks"]
            if k in rows[0]
        }
        if name in ("coverage", "cheapest"):
            changed = [r for r in rows if r["changed"]]
            results[name].update(
                changed_count=len(changed),
                single_changed=mean(r["single"] for r in changed),
                pair_changed=mean(r["pair"] for r in changed),
            )
    return results


if __name__ == "__main__":
    print(json.dumps(check(*map(Path, sys.argv[1:])), indent=2))
