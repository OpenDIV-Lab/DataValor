"""Paired accuracy contrasts per source and budget, including empty purchases."""

import json
import sys
from collections import defaultdict
from statistics import mean

import numpy as np
from datamechbench.feature_market_analysis import hierarchical_mean


def summarize(stream):
    cases = defaultdict(dict)
    for line in stream:
        r = json.loads(line)
        group = cases[r["case_id"]]
        if r["method"] in group or not r["valid"]:
            raise ValueError("invalid outcome")
        group[r["method"]] = r
    if len(cases) != 14976 or any(len(g) != 6 for g in cases.values()):
        raise ValueError("incomplete panel")
    result = {}
    draws = np.random.default_rng(74519).integers(13, size=(10000, 13))
    for name in ["lowest_ask", "rows_per_cost", "marginal_utility_per_cost"]:
        blocks = defaultdict(list)
        for g in cases.values():
            a = g["exact_coverage"]
            blocks[f"{a['partition']}-{a['budget_ratio']}"].append(
                dict(a, gap=100 * (a["accuracy"] - g[name]["accuracy"]))
            )
        for key, rows in blocks.items():
            m = hierarchical_mean(rows, "gap")
            x = np.array([m[k] for k in sorted(m)])
            low, high = np.quantile(x[draws].mean(axis=1), [0.025, 0.975])
            result[name + "-" + key] = dict(
                mean_pp=mean(x), low=low, high=high, positive=int(sum(x > 1e-10))
            )
    return result


if __name__ == "__main__":
    with open(sys.argv[1]) as stream:
        print(json.dumps(summarize(stream), indent=2))
