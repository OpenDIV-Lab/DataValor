"""Compare the same source families across row caps."""

import csv
import json
import sys
from pathlib import Path
from statistics import mean
from datamechbench.feature_market_analysis import hierarchical_mean


def summarize(root):
    result = {}
    for name in ("independent_holdout_v1", "larger_v1"):
        base = root / name
        with (base / "evaluation/cases.csv").open() as stream:
            rows = [
                dict(r, delta=100 * float(r["independent_gap"]))
                for r in csv.DictReader(stream)
                if r["dataset_family"]
                in ("openml-44-spambase", "openml-1590-adult", "openml-1461-bank-marketing")
            ]
        if len(rows) != 3456:
            raise ValueError("incomplete size comparison")
        for model in ("forest", "logistic"):
            gaps = [
                mean(
                    hierarchical_mean(
                        [
                            r
                            for r in rows
                            if r["model"] == model
                            and r["partition"] == part
                            and float(r["budget_ratio"]) == 0.15
                        ],
                        "delta",
                    ).values()
                )
                for part in ("iid", "feature_cluster")
            ]
            result[name + "-" + model] = gaps[1] - gaps[0]
    return result


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1])), indent=2))
