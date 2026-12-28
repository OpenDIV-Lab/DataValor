"""Post-hoc price permutations using fixed validation and test utility tables."""

import json
import sys
from pathlib import Path
from statistics import mean
from decimal import Decimal
from functools import lru_cache
import numpy as np
from independent_holdout import affordable_masks
from datamechbench.feature_market_analysis import hierarchical_mean


@lru_cache(None)
def domain(costs, budget, seed):
    order = np.random.default_rng(seed).permutation(8)
    return np.array(affordable_masks([costs[i] for i in order], budget))


def best(table, feasible):
    scores = table[feasible]
    return feasible[np.flatnonzero(scores >= scores.max() - 1e-12)[0]]


def panel(original, control):
    profiles = json.loads((original / "price_profiles.json").read_text())
    by = {m: [] for m in ("forest", "logistic")}
    for p in sorted((control / "selection/games").glob("*.json")):
        q = original / "selection/games" / p.name.replace("size_matched", "feature_cluster")
        games = [json.loads(f.read_text()) for f in (q, p)]
        a, b = games
        for k in (
            "owner_ids",
            "train_indices",
            "test_indices",
            "validation_indices",
            "source_hash",
        ):
            if a[k] != b[k]:
                raise ValueError(k)
        if any(len(a["owner_rows"][o]) != len(b["owner_rows"][o]) for o in a["owner_ids"]):
            raise ValueError("owner size mismatch")
        by[a["model"]].append(
            (
                a["dataset_family"],
                [
                    (
                        np.array(g["validation_utility"]),
                        [np.array(v) for v in g["feature_tables"].values()],
                        np.array(
                            json.loads((root / "evaluation/games" / f.name).read_text())[
                                "test_utility"
                            ]
                        ),
                    )
                    for g, root, f in zip(games, (original, control), (q, p), strict=True)
                ],
            )
        )
    results = {}
    for model, banks in by.items():
        if len(banks) != 39:
            raise ValueError("incomplete banks")
        means = []
        for seed in range(92402, 92434):
            rows = []
            for profile in profiles:
                costs = tuple(sorted(map(Decimal, profile["reported_costs"].values())))
                for ratio in ("0.15", "0.35", "0.65"):
                    feasible = domain(costs, sum(costs) * Decimal(ratio), seed)
                    for family, pair in banks:
                        gaps = [
                            t[best(v, feasible)] - mean(t[best(f, feasible)] for f in features)
                            for v, features, t in pair
                        ]
                        rows.append(
                            dict(
                                dataset_family=family,
                                platform=profile["platform"],
                                price_mode=profile["price_mode"],
                                gap=100 * (gaps[0] - gaps[1]),
                            )
                        )
            means.append(mean(hierarchical_mean(rows, "gap").values()))
        results[model] = dict(
            mean_pp=mean(means), min_pp=min(means), max_pp=max(means), permutation_means=means
        )
    return results


if __name__ == "__main__":
    print(json.dumps(panel(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
