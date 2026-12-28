"""Use validation-majority predictions when all purchased data disappear."""

import json
import sys
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from datamechbench.feature_market_analysis import hierarchical_mean
from independent_holdout import ROOT, load_family


def majority_scores(study):
    config = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    majority = {}
    for family in config["dataset_families"]:
        for seed in config["split_seeds"]:
            ds, _, _ = load_family(family, dict(config, split_seed=seed), ROOT)
            ids, counts = np.unique(ds.y_validation, return_counts=True)
            prediction = ids[counts.argmax()]
            majority[family, seed] = float(np.mean(ds.y_test == prediction))
    return majority


def check(study):
    majority = majority_scores(study)
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
    }
    rows = []
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["partition"] != "feature_cluster" or float(r["budget_ratio"]) != 0.15:
            continue
        t = tests[r["bank_id"]]
        m = r["feature_mask"]
        fallback = majority[r["dataset_family"], r["split_seed"]]
        r["base"] = 100 * t[m]
        r["majority"] = 100 * mean(
            t[k] if k else fallback for k in [m & ~(1 << j) for j in range(8)]
        )
        r["uniform"] = 100 * mean(t[m & ~(1 << j)] for j in range(8))
        protected = Decimal(r["budget"]) >= sum(
            Decimal(c) for j, c in enumerate(r["costs"]) if m >> j & 1
        ) * Decimal("1.10")
        r["majority_protected"] = r["base"] if protected else r["majority"]
        r["uniform_protected"] = r["base"] if protected else r["uniform"]
        rows.append(r)
    return {
        k: mean(hierarchical_mean(rows, k).values())
        for k in ["base", "majority", "uniform", "majority_protected", "uniform_protected"]
    }


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1])), indent=2))
