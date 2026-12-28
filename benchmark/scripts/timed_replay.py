"""Pair an already deduplicated baseline with exact cancellation, starting at receipts."""

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml
from contrast_plan import plan
from independent_holdout import ROOT, fit_subset_bank, load_family


def measure(inputs, receipts, study, mode):
    start = time.perf_counter()
    keys = set()
    result = plan(inputs, receipts, all_keys=keys)
    if mode == "exact":
        keys = {
            (bank, m) for row in result["comparisons"].values() for bank, m, w in row["terms"] if m
        }
    groups = defaultdict(set)
    for bank, m in keys:
        groups[bank].add(m)
    planning = time.perf_counter() - start
    config = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    fits = 0
    scores = {}
    for bank, masks in sorted(groups.items()):
        family, s, _, _ = bank.split("--")
        seed = int(s[1:])
        ds, _, _ = load_family(family, dict(config, split_seed=seed), ROOT)
        game = json.loads((study / "selection/games" / (bank + ".json")).read_text())
        owners = {o: game["owner_rows"][o] for o in game["owner_ids"]}
        scores[bank, 0] = 1 / game["task_vocabulary_size"]
        for model in ("logistic", "forest"):
            _, pred, stats = fit_subset_bank(
                ds.x_train,
                ds.y_train,
                ds.x_validation,
                ds.y_validation,
                ds.x_test,
                owners,
                model,
                seed,
                config,
                requested=masks,
            )
            fits += stats["model_fits"]
            for m in masks:
                scores[bank, m] = (
                    scores.get((bank, m), 0) + float(np.mean(pred[m] == ds.y_test)) / 2
                )
    from fractions import Fraction

    gaps = {
        k: 100 * sum(float(Fraction(w)) * scores[bank, m] for bank, m, w in r["terms"])
        for k, r in result["comparisons"].items()
    }
    elapsed = time.perf_counter() - start
    return dict(seconds=elapsed, planning_seconds=planning, queries=len(keys), fits=fits, gaps=gaps)


if __name__ == "__main__":
    index = int(sys.argv[4])
    order = ["all", "exact"] if index % 2 == 0 else ["exact", "all"]
    out = {m: measure(*map(Path, sys.argv[1:4]), m) for m in order}
    if out["all"]["gaps"] != out["exact"]["gaps"]:
        raise ValueError("contrast changed")
    print(json.dumps(out, indent=2))
