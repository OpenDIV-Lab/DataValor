"""Post-hoc paired contrasts on the sealed independent-test cases."""

import ast
import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

import numpy as np


def contrasts(path, control):
    pairs = defaultdict(dict)
    for file in (path, control):
        with file.open() as stream:
            for row in csv.DictReader(stream):
                key = tuple(
                    row[k]
                    for k in (
                        "model",
                        "assignment",
                        "budget_ratio",
                        "dataset_family",
                        "platform",
                        "price_mode",
                        "split_seed",
                        "width",
                    )
                )
                regime = row["partition"]
                if regime in pairs[key]:
                    raise ValueError("duplicate condition")
                pairs[key][regime] = row
    if len(pairs) != 7488:
        raise ValueError("incomplete panel")
    grouped = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for (model, rule, budget, source, platform, mode, _, _), pair in pairs.items():
        for ref in ["iid", "size_matched"]:
            a, b = pair["feature_cluster"], pair[ref]
            costs = [ast.literal_eval(r["costs"]) for r in (a, b)]
            if (
                a["budget"] != b["budget"]
                or sorted(costs[0]) != sorted(costs[1])
                or ((rule == "permuted" or ref == "size_matched") and costs[0] != costs[1])
            ):
                raise ValueError("cost mismatch")
            gap = 100 * (float(a["independent_gap"]) - float(b["independent_gap"]))
            for level in ("overall", rule, budget):
                grouped[model + "/" + ref, level][source][platform, mode].append(gap)
    draws = np.random.default_rng(74519).integers(13, size=(10000, 13))
    results = {}
    for (model, level), sources in sorted(grouped.items()):
        effects = {}
        for source, cells in sorted(sources.items()):
            platforms = defaultdict(list)
            for (platform, mode), values in cells.items():
                platforms[platform].append(mean(values))
            effects[source] = mean(map(mean, platforms.values()))
        if len(effects) != 13:
            raise ValueError("missing source")
        x = np.array(list(effects.values()))
        lo, hi = np.quantile(x[draws].mean(axis=1), [0.025, 0.975])
        loo = (x.sum() - x) / 12
        results[f"{model}/{level}"] = dict(
            mean_pp=x.mean(),
            interval_pp=[lo, hi],
            positive=int(sum(x > 1e-10)),
            leave_one_out_pp=[loo.min(), loo.max()],
            sources_pp=effects,
        )
    return dict(
        control_sha256=hashlib.sha256(control.read_bytes()).hexdigest(),
        pairs=len(pairs),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        contrasts=results,
    )


if __name__ == "__main__":
    print(json.dumps(contrasts(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
