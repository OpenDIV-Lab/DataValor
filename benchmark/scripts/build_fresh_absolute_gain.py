#!/usr/bin/env python3
"""Descriptive post-review absolute-gain companion, outside frozen tests."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

root = Path(__file__).resolve().parents[1]
source = root / "outputs/fresh_task_confirmation_v1/licensing/outcomes.jsonl"
rows = [json.loads(s) for s in source.read_text().splitlines()]
groups = defaultdict(dict)
for row in rows:
    groups[row["case_id"]][row["method_id"]] = row
families = defaultdict(list)
for case_id, by_method in groups.items():
    a = by_method["rights_aware_greedy"]
    b = by_method["single_use"]
    if a["exclusive"] or not (a["valid"] and b["valid"]):
        continue
    families[a["dataset_family"]].append(
        dict(
            case_id=case_id,
            greedy_gain_per_buyer=a["incremental_utility"] / 2,
            single_use_gain_per_buyer=b["incremental_utility"] / 2,
            difference_per_buyer=(a["incremental_utility"] - b["incremental_utility"]) / 2,
            oracle_gain=a["oracle_utility"],
        )
    )
summary = dict(
    family_count=len(families),
    family_mean_differences={
        f: mean(x["difference_per_buyer"] for x in rr) for f, rr in families.items()
    },
    family_counts={f: len(rr) for f, rr in families.items()},
    case_count=sum(map(len, families.values())),
    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    unit="validation accuracy gain per buyer above the two-buyer empty allocation; each case incremental utility divided by two",
    scope="Post-review descriptive companion on common valid nonexclusive cases, including zero-oracle-gain cases. No imputation of ratios, no replacement of frozen primary estimand, no confirmatory significance claim.",
    cases=dict(families),
)
summary["family_macro_mean_difference"] = mean(summary["family_mean_differences"].values())
out = root / "outputs/fresh_absolute_gain_v1"
out.mkdir(exist_ok=True)
(out / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
print({k: v for k, v in summary.items() if k != "cases"})
