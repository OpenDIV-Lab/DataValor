"""Matched price sensitivity for executable purchases on 13 sources."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
from datamechbench.feature_market_analysis import hierarchical_mean
from price_sensitivity import best, domain
from transfer_panel import choose


def compare(study):
    games = {
        p.stem: json.loads(p.read_text())
        for p in (study / "selection/games").glob("*feature_cluster*.json")
    }
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*feature_cluster*.json")
    }
    groups = defaultdict(list)
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["partition"] != "feature_cluster":
            continue
        g = games[r["bank_id"]]
        t = tests[r["bank_id"]]
        masks, _ = choose(r, g)
        for k in ["density", "volume"]:
            r[k] = 100 * (t[masks["cover"]] - t[masks[k]])
        for key in ["both", r["assignment"], r["price_mode"]]:
            groups[f"{r['budget_ratio']}-{key}"].append(r)
    result = {}
    draws = np.random.default_rng(74519).integers(13, size=(10000, 13))
    for key, rows in groups.items():
        for k in ["density", "volume"]:
            by = hierarchical_mean(rows, k)
            x = np.array([by[f] for f in sorted(by)])
            result[key + "-" + k] = dict(
                gap=mean(x), interval=np.quantile(x[draws].mean(axis=1), [0.025, 0.975]).tolist()
            )
    profiles = json.loads((study / "price_profiles.json").read_text())
    for ratio in ["0.15", "0.35", "0.65"]:
        gaps = []
        for seed in range(92402, 92434):
            rows = []
            for profile in profiles:
                prices = tuple(sorted(map(Decimal, profile["reported_costs"].values())))
                budget = sum(prices) * Decimal(ratio)
                feasible = domain(prices, budget, seed)
                costs = [prices[j] for j in np.random.default_rng(seed).permutation(8)]
                for name, g in games.items():
                    density = [
                        -Decimal(len(g["owner_rows"][o])) / c
                        for o, c in zip(g["owner_ids"], costs, strict=True)
                    ]
                    left = budget
                    mask = 0
                    for j in sorted(range(8), key=density.__getitem__):
                        if costs[j] <= left:
                            mask |= 1 << j
                            left -= costs[j]
                    t = tests[name]
                    gap = (
                        mean(t[best(np.asarray(v), feasible)] for v in g["feature_tables"].values())
                        - t[mask]
                    )
                    rows.append(
                        dict(
                            dataset_family=g["dataset_family"],
                            platform=profile["platform"],
                            price_mode=profile["price_mode"],
                            gap=100 * gap,
                        )
                    )
            gaps.append(mean(hierarchical_mean(rows, "gap").values()))
        result[ratio + "-shuffles"] = dict(
            mean=mean(gaps),
            low=min(gaps),
            high=max(gaps),
            positive=sum(v > 0 for v in gaps),
            gaps=gaps,
        )
    return result


if __name__ == "__main__":
    print(json.dumps(compare(Path(sys.argv[1])), indent=2))
