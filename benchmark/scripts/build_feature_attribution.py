#!/usr/bin/env python3
"""Matched-case proxy/task decomposition; test-label oracles are diagnostic only."""

import csv
import itertools
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.resource_artifacts import seal_artifacts
from scipy.stats import spearmanr

root = Path(__file__).resolve().parents[1]
source = root / "outputs/feature_contract_market_v2"
output = root / "outputs/feature_attribution_v1"
output.mkdir(exist_ok=True)
means = list(
    csv.DictReader((root / "outputs/feature_contract_findings_v2/case_method_means.csv").open())
)
bank = defaultdict(dict)
for r in means:
    if r["source_origin"] != "measurement_derived":
        continue
    for key in ["feature_utility", "oracle_ratio", "heldout_utility"]:
        r[key] = float(r[key]) if r[key] else None
    r["qualified"] = r["qualified"] == "True"
    bank[r["case_id"]][r["method_id"]] = r
policies = list(
    csv.DictReader((root / "outputs/feature_policy_profiles_v1/policy_cases.csv").open())
)
chosen = {(r["case_id"], r["policy"]): r["chosen_method"] for r in policies}
cases = json.loads((source / "cases.json").read_text())
games = {
    g["game_id"]: g for p in (source / "games").glob("*.json") for g in [json.loads(p.read_text())]
}
raw = defaultdict(lambda: dict(count=0, owners=0.0, payment=0.0, cost=0.0))
with (source / "outcomes.jsonl").open() as f:
    for line in f:
        r = json.loads(line)
        if r["status"] != "completed" or r["case_id"] not in bank:
            continue
        key = (r["case_id"], r["method_id"])
        selected = r["outcome"]["selected_ids"]
        raw[key]["count"] += 1
        raw[key]["owners"] += len(selected)
        raw[key]["payment"] += float(r["total_payment"])
case_lookup = {r["case_id"]: r for r in cases}
for key, v in raw.items():
    for metric in ["owners", "payment"]:
        v[metric] /= v["count"]
core = [
    "generalized_proportional_share",
    "cgl_deterministic",
    "cgl_randomized",
    "jt_greedy_tm",
    "jt_random_eom",
    "jt_deterministic_eom",
]
records = []
for case in cases:
    if case["case_id"] not in bank:
        continue
    rows = bank[case["case_id"]]
    game = games[case["game_id"]]
    f = np.array(game["feature_utility"])
    t = np.array(game["heldout_utility"])
    costs = [Decimal(case["costs"][o]) for o in game["owner_ids"]]
    budget = Decimal(case["budget"])
    feasible = np.array(
        [
            sum((costs[i] for i in range(8) if mask >> i & 1), Decimal(0)) <= budget
            for mask in range(256)
        ]
    )
    ids = np.flatnonzero(feasible)
    feature_max = float(f[ids].max())
    ties = ids[np.abs(f[ids] - feature_max) <= 1e-12]
    chosen_mask = int(ties[0])
    task_max = float(t[ids].max())
    for pool, policy in [
        ("all14", "economics_only_14"),
        ("primary6", "primary_six_declared_fidelity"),
        ("primary5", "primary_five_paper_exact"),
    ]:
        candidates = sorted(
            m
            for m, r in rows.items()
            if r["role"] == "method"
            and r["qualified"]
            and r["feature_utility"] is not None
            and (
                pool == "all14"
                or m in core
                and (pool != "primary5" or m != "generalized_proportional_share")
            )
        )
        if not candidates:
            raise ValueError("empty common candidate set")
        selected = chosen[(case["case_id"], policy)]
        local_feature = sorted(candidates, key=lambda m: (-rows[m]["feature_utility"], m))[0]
        local_task = sorted(candidates, key=lambda m: (-rows[m]["heldout_utility"], m))[0]
        if selected not in candidates:
            raise ValueError("policy outside matched qualified candidate set")
        a = float(t[chosen_mask])
        b = rows[local_feature]["heldout_utility"]
        c = rows[selected]["heldout_utility"]
        task_candidate = rows[local_task]["heldout_utility"]
        difference = task_max - c
        proxy = task_max - a
        implementation = a - b
        transfer = b - c
        if abs(difference - proxy - implementation - transfer) > 1e-12:
            raise ValueError("decomposition identity failed")
        fv = [rows[m]["feature_utility"] for m in candidates]
        tv = [rows[m]["heldout_utility"] for m in candidates]
        rho = (
            float(spearmanr(fv, tv).statistic)
            if np.ptp(fv) > 1e-12 and np.ptp(tv) > 1e-12
            else None
        )
        comparable = 0
        reversed_pairs = 0
        for m, n in itertools.combinations(candidates, 2):
            df = (rows[m]["feature_utility"] - rows[n]["feature_utility"]) / case["oracle_utility"]
            dt = rows[m]["heldout_utility"] - rows[n]["heldout_utility"]
            if abs(df) > 0.01 and abs(dt) > 0.01:
                comparable += 1
                reversed_pairs += df * dt < 0
        selected_stats = raw[(case["case_id"], selected)]
        density_stats = raw[(case["case_id"], "density_greedy")]
        record = dict(
            case_id=case["case_id"],
            dataset_family=game["dataset_family"],
            platform=case["platform"],
            price_mode=case["price_mode"],
            partition=game["partition"],
            bandwidth=game["bandwidth_scale"],
            budget_ratio=case["budget_ratio"],
            pool=pool,
            task=game["task"],
            heldout_unit=game["heldout_unit"],
            candidate_count=len(candidates),
            selected_method=selected,
            target_feature_best_method=local_feature,
            target_task_best_method=local_task,
            task_optimum=task_max,
            feature_optimum_task=a,
            feature_tie_task_min=float(t[ties].min()),
            feature_tie_task_max=float(t[ties].max()),
            proxy_task_gap=proxy,
            proxy_task_gap_best_tie=task_max - float(t[ties].max()),
            implementation_task_difference=implementation,
            transfer_task_difference=transfer,
            total_task_gap=difference,
            candidate_frontier_gap=task_max - task_candidate,
            within_pool_selection_regret=task_candidate - c,
            feature_task_rank_correlation=rho,
            comparable_pairs=comparable,
            reversed_pairs=reversed_pairs,
            reversal_rate=reversed_pairs / comparable if comparable else None,
            selected_owners=selected_stats["owners"],
            density_owners=density_stats["owners"],
            selected_payment_fraction=selected_stats["payment"] / float(budget),
            density_payment_fraction=density_stats["payment"] / float(budget),
            selected_minus_density_task=c - rows["density_greedy"]["heldout_utility"],
            selected_minus_density_feature_ratio=rows[selected]["oracle_ratio"]
            - rows["density_greedy"]["oracle_ratio"],
        )
        records.append(record)
metrics = [
    "proxy_task_gap",
    "proxy_task_gap_best_tie",
    "implementation_task_difference",
    "transfer_task_difference",
    "total_task_gap",
    "candidate_frontier_gap",
    "within_pool_selection_regret",
    "feature_task_rank_correlation",
    "reversal_rate",
    "selected_owners",
    "density_owners",
    "selected_payment_fraction",
    "density_payment_fraction",
    "selected_minus_density_task",
    "selected_minus_density_feature_ratio",
]
summaries = {}
for pool in ["all14", "primary6", "primary5"]:
    views = {}
    for task in ["classification", "regression"]:
        rr = [r for r in records if r["pool"] == pool and r["task"] == task]
        family = {m: hierarchical_mean(rr, m) for m in metrics}
        views[task] = dict(
            case_count=len(rr),
            family_count=len({r["dataset_family"] for r in rr}),
            family_macro={m: mean(v.values()) if v else None for m, v in family.items()},
            per_family={
                f: {m: family[m].get(f) for m in metrics}
                for f in sorted({r["dataset_family"] for r in rr})
            },
            cases_with_strict_proxy_gap=sum(r["proxy_task_gap"] > 1e-12 for r in rr),
            cases_with_gap_even_under_best_feature_tie=sum(
                r["proxy_task_gap_best_tie"] > 1e-12 for r in rr
            ),
        )
    summaries[pool] = views
with (output / "cases.csv").open("w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)
summary = dict(
    schema_version="1.0",
    case_pool_rows=len(records),
    identities_verified=len(records),
    views=summaries,
    scope="Post-review matched-case exploratory decomposition on existing frozen feature tables. Family/platform/mode hierarchy; accuracy and regression separate. No new confirmatory tests.",
    oracle_scope="Task oracle uses held-out labels only for retrospective diagnostics, never method selection or deployable baselines. Feature ties retain deterministic and best/worst-task views.",
    interpretation="Total task gap = proxy gap + signed mechanism/allocation difference + signed cross-family selection difference. Remaining differences are not attributed solely to truthfulness, critical-payment rents or optimization. Cost-paid controls and strategic methods retain different contracts.",
)
(output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
seal_artifacts(output, [Path(__file__)])
print(
    json.dumps(
        {p: summary["views"][p]["classification"]["family_macro"] for p in summaries}, indent=2
    )
)
