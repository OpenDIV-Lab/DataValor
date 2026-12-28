"""Measure uncached predictor evaluation with shared loading and fixed one-thread fits."""

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml
from contrast_plan import plan, schedule
from independent_holdout import ROOT, fit_subset_bank, load_family


def run(inputs, receipts, study):
    config = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    groups = defaultdict(lambda: defaultdict(set))
    all_keys = set()
    start = time.perf_counter()
    result = plan(inputs, receipts, all_keys=all_keys)
    for bank, m in all_keys:
        groups[bank]["all"].add(m)
    for r in result["comparisons"].values():
        for bank, m, _ in r["terms"]:
            if m:
                groups[bank]["exact"].add(m)
        for bank, m in schedule(r["terms"])[0]:
            groups[bank]["tenth"].add(m)
    planning = time.perf_counter() - start
    records = []
    for index, (bank, sets) in enumerate(sorted(groups.items())):
        family, s, _, _ = bank.split("--")
        seed = int(s[1:])
        ds, _, _ = load_family(family, dict(config, split_seed=seed), ROOT)
        game = json.loads((study / "selection/games" / (bank + ".json")).read_text())
        owners = {o: game["owner_rows"][o] for o in game["owner_ids"]}
        order = ["all", "exact", "tenth"]
        for mode in order[index % 3 :] + order[: index % 3]:
            masks = sets[mode]
            elapsed = 0
            count = 0
            for model in ("logistic", "forest"):
                start = time.perf_counter()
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
                elapsed += time.perf_counter() - start
                count += stats["model_fits"]
                path = (
                    study / "evaluation/games" / (bank.replace("--forest", "--" + model) + ".json")
                )
                archive = json.loads(path.read_text())["test_utility"]
                for m in masks:
                    if abs(np.mean(pred[m] == ds.y_test) - archive[m]) > 1e-10:
                        raise ValueError((bank, m, model))
            records.append(
                dict(bank=bank, mode=mode, seconds=elapsed, fits=count, queries=len(masks))
            )
    return dict(
        planning_seconds=planning,
        records=records,
        totals={
            mode: {
                k: sum(r[k] for r in records if r["mode"] == mode)
                for k in ("queries", "fits", "seconds")
            }
            for mode in order
        },
    )


if __name__ == "__main__":
    print(json.dumps(run(*map(Path, sys.argv[1:])), indent=2))
