#!/usr/bin/env python3
"""Check every frozen variant; compare geometry on exactly matched IID cases."""

import csv
import itertools
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from datamechbench.feature_market_analysis import (
    case_means,
    hierarchical_mean,
    verify_feature_market,
)
from datamechbench.resource_artifacts import seal_artifacts

root = Path(__file__).resolve().parents[1]
base = root / "outputs/representation_sensitivity_v1"
out = root / "outputs/representation_findings_v1"
out.mkdir(exist_ok=True)
variants = {}
verifications = {}
case_banks = {}
game_banks = {}
rows = []
for seed, representation in itertools.product([941, 1201, 2027], ["ordinal", "onehot"]):
    name = f"{representation}-s{seed}"
    source = base / name
    verification = verify_feature_market(source)
    if not verification["valid"]:
        raise ValueError(verification["errors"][:5])
    verifications[name] = verification
    bank = case_means(source)
    variants[name] = bank
    case_banks[name] = {r["case_id"]: r for r in json.loads((source / "cases.json").read_text())}
    game_banks[name] = {
        g["game_id"]: g
        for p in (source / "games").glob("*.json")
        for g in [json.loads(p.read_text())]
    }
    for r in bank:
        r.update(representation=representation, split_seed=seed)
    rows += bank
primary = sorted({r["method_id"] for r in rows if r["role"] == "method"})
resolution = []
quality = []
for seed, representation, w, b in itertools.product(
    [941, 1201, 2027], ["ordinal", "onehot"], [0.25, 1.0], [0.15, 0.35, 0.65]
):
    rr = [
        r
        for r in variants[f"{representation}-s{seed}"]
        if r["bandwidth_scale"] == w and r["budget_ratio"] == b
    ]
    lookup = {(r["case_id"], r["method_id"]): r for r in rr}
    diffs = []
    for a, c in itertools.combinations(primary, 2):
        aa = {r["case_id"]: r for r in rr if r["method_id"] == a}
        cc = {r["case_id"]: r for r in rr if r["method_id"] == c}
        paired = []
        if set(aa) != set(cc):
            raise ValueError("pair support differs")
        for case in aa:
            if not (aa[case]["qualified"] and cc[case]["qualified"]):
                raise ValueError("unqualified paired case")
            r = dict(aa[case])
            r["difference"] = aa[case]["oracle_ratio"] - cc[case]["oracle_ratio"]
            paired.append(r)
        diffs.append(mean(hierarchical_mean(paired, "difference").values()))
    resolution.append(
        dict(
            split_seed=seed,
            representation=representation,
            bandwidth=w,
            budget_ratio=b,
            pair_count=15,
            separated_005=sum(abs(d) > 0.05 for d in diffs),
        )
    )
    for m in sorted({r["method_id"] for r in rr}):
        chosen = [r for r in rr if r["method_id"] == m]
        quality.append(
            dict(
                split_seed=seed,
                representation=representation,
                bandwidth=w,
                budget_ratio=b,
                method_id=m,
                qualified=sum(r["qualified"] for r in chosen),
                case_count=len(chosen),
                feature_ratio=mean(hierarchical_mean(chosen, "oracle_ratio").values()),
                task_accuracy=mean(hierarchical_mean(chosen, "heldout_utility").values()),
            )
        )
matched = []
outcome_changes = defaultdict(lambda: dict(comparisons=0, changed=0))
matched_game_checks = 0
for seed in [941, 1201, 2027]:
    a = f"ordinal-s{seed}"
    b = f"onehot-s{seed}"
    left = {(r["case_id"], r["method_id"]): r for r in variants[a] if r["partition"] == "iid"}
    right = {(r["case_id"], r["method_id"]): r for r in variants[b] if r["partition"] == "iid"}
    if set(left) != set(right):
        raise ValueError("IID case support mismatch")
    for gid, g in game_banks[a].items():
        if g["partition"] != "iid":
            continue
        h = game_banks[b][gid]
        if g["owner_rows"] != h["owner_rows"] or g["heldout_utility"] != h["heldout_utility"]:
            raise ValueError("IID task/owner identity changed")
        matched_game_checks += 1
    for (case, m), r in left.items():
        ca = case_banks[a][case]
        cb = case_banks[b][case]
        if ca["costs"] != cb["costs"] or ca["budget"] != cb["budget"]:
            raise ValueError("IID price assignment changed")
        v = right[(case, m)]
        matched.append(
            dict(
                dataset_family=r["dataset_family"],
                platform=r["platform"],
                price_mode=r["price_mode"],
                split_seed=seed,
                method_id=m,
                case_id=case,
                task_accuracy_difference=v["heldout_utility"] - r["heldout_utility"],
            )
        )

    def selected(source):
        bank = {}
        with (source / "outcomes.jsonl").open() as f:
            for line in f:
                r = json.loads(line)
                if r["partition"] == "iid":
                    bank[(r["case_id"], r["method_id"], r["seed"])] = tuple(
                        sorted(r["outcome"]["selected_ids"])
                    )
        return bank

    aa = selected(base / a)
    bb = selected(base / b)
    for key, v in aa.items():
        m = key[1]
        outcome_changes[m]["comparisons"] += 1
        outcome_changes[m]["changed"] += v != bb[key]
per_method = {}
for m in sorted({r["method_id"] for r in matched}):
    rr = [r for r in matched if r["method_id"] == m]
    by = hierarchical_mean(rr, "task_accuracy_difference")
    per_method[m] = dict(
        mean_onehot_minus_ordinal_accuracy=mean(by.values()), per_family=by, **outcome_changes[m]
    )
with (out / "resolution.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(resolution[0]))
    w.writeheader()
    w.writerows(resolution)
for name, bank in [("quality", quality), ("matched_iid", matched)]:
    with (out / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(bank[0]))
        w.writeheader()
        w.writerows(bank)
summary = dict(
    schema_version="1.0",
    variant_count=6,
    verified_game_count=sum(v["case_count"] // 48 for v in verifications.values()),
    verified_case_count=sum(v["case_count"] for v in verifications.values()),
    verified_outcomes=sum(v["outcome_count"] for v in verifications.values()),
    all_metric_replays_valid=True,
    matched_iid_game_checks=matched_game_checks,
    all_iid_owners_costs_and_task_tables_identical=True,
    primary_method_pair_separation={
        r: dict(
            minimum=min(v["separated_005"] for v in resolution if v["representation"] == r),
            maximum=max(v["separated_005"] for v in resolution if v["representation"] == r),
            by_stratum=[v for v in resolution if v["representation"] == r],
        )
        for r in ["ordinal", "onehot"]
    },
    matched_iid_method_changes=per_method,
    scope="Exploratory targeted three categorical datasets plus numeric spambase control. Three splits are nested within four families, not 12 independent sources. The same one-hot predictor is fixed across design representations. IID isolates design geometry at fixed owner/cost/task tables; clustering additionally changes owner composition and cost alignment. No new confirmatory hypothesis or claim of universal one-hot superiority.",
)
(out / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
(out / "verifications.json").write_text(json.dumps(verifications, sort_keys=True, indent=2) + "\n")
seal_artifacts(out, [Path(__file__)])
print(
    json.dumps(
        {
            k: v
            for k, v in summary.items()
            if k not in ["primary_method_pair_separation", "matched_iid_method_changes"]
        },
        indent=2,
    )
)
print(json.dumps(per_method, indent=2))
