#!/usr/bin/env python3
"""Exploratory contract-sensitive selection views; original findings remain frozen."""

import csv
import itertools
import json
from collections import Counter
from pathlib import Path
from statistics import mean

from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.resource_artifacts import seal_artifacts

root = Path(__file__).resolve().parents[1]
source = root / "outputs/feature_contract_findings_v2"
output = root / "outputs/feature_policy_profiles_v1"
output.mkdir(exist_ok=True)
rows = list(csv.DictReader((source / "case_method_means.csv").open()))
for r in rows:
    for key in [
        "oracle_ratio",
        "heldout_utility",
        "heldout_gain",
        "seconds",
        "method_utility_calls",
        "bandwidth_scale",
        "budget_ratio",
    ]:
        r[key] = float(r[key]) if r[key] else None
    for key in ["complete", "qualified"]:
        r[key] = r[key] == "True"
rows = [r for r in rows if r["source_origin"] == "measurement_derived"]
families = sorted({r["dataset_family"] for r in rows})
native = sorted({r["method_id"] for r in rows if r["role"] == "method"})
cells = {(r["case_id"], r["method_id"]): r for r in rows}
core = [
    "generalized_proportional_share",
    "cgl_deterministic",
    "cgl_randomized",
    "jt_greedy_tm",
    "jt_random_eom",
    "jt_deterministic_eom",
]
policies = {
    "economics_only_14": native,
    "primary_six_declared_fidelity": core,
    "primary_five_paper_exact": [m for m in core if m != "generalized_proportional_share"],
}
records = []
summaries = {}
resolution = []
for policy, pool in policies.items():
    bank = []
    for width, budget, target in itertools.product([0.25, 1.0], [0.15, 0.35, 0.65], families):
        subset = [r for r in rows if r["bandwidth_scale"] == width and r["budget_ratio"] == budget]
        candidates = []
        for method in pool:
            training = [
                r for r in subset if r["dataset_family"] != target and r["method_id"] == method
            ]
            if training and all(r["qualified"] and r["oracle_ratio"] is not None for r in training):
                candidates.append(
                    (mean(hierarchical_mean(training, "oracle_ratio").values()), method)
                )
        selected = (
            sorted(candidates, key=lambda x: (-x[0], x[1]))[0][1] if candidates else "buy_nothing"
        )
        for r in subset:
            if r["dataset_family"] != target or r["method_id"] != selected:
                continue
            cheap = cells[(r["case_id"], "cheapest_first")]
            density = cells[(r["case_id"], "density_greedy")]
            record = {
                **r,
                "policy": policy,
                "chosen_method": selected,
                "gain_over_cheapest": r["heldout_utility"] - cheap["heldout_utility"]
                if r["qualified"] and cheap["qualified"]
                else None,
                "gain_over_density": r["heldout_utility"] - density["heldout_utility"]
                if r["qualified"] and density["qualified"]
                else None,
            }
            bank.append(record)
    records += bank
    byfamily = {
        f: dict(
            task=next(r["task"] for r in bank if r["dataset_family"] == f),
            **{
                metric: hierarchical_mean(
                    [r for r in bank if r["dataset_family"] == f], metric
                ).get(f)
                for metric in [
                    "heldout_gain",
                    "gain_over_cheapest",
                    "gain_over_density",
                    "oracle_ratio",
                ]
            },
        )
        for f in families
    }
    classfamilies = [v for v in byfamily.values() if v["task"] == "classification"]
    summaries[policy] = dict(
        allowed_methods=pool,
        case_count=len(bank),
        qualified_cases=sum(r["qualified"] for r in bank),
        family_count=len(families),
        classification_family_count=len(classfamilies),
        classification_mean_gain_over_cheapest=mean(v["gain_over_cheapest"] for v in classfamilies),
        classification_mean_gain_over_density=mean(v["gain_over_density"] for v in classfamilies),
        classification_families_beating_density=sum(
            v["gain_over_density"] > 0 for v in classfamilies
        ),
        selected_case_counts=dict(Counter(r["chosen_method"] for r in bank)),
        per_family=byfamily,
    )
for w, b in itertools.product([0.25, 1.0], [0.15, 0.35, 0.65]):
    pairs = list(csv.DictReader((source / "pairwise_resolution.csv").open()))
    pairs = [
        r
        for r in pairs
        if float(r["bandwidth"]) == w
        and float(r["budget_ratio"]) == b
        and r["left"] in core
        and r["right"] in core
    ]
    resolution.append(
        dict(
            bandwidth=w,
            budget_ratio=b,
            primary_pairs=len(pairs),
            fully_supported_pairs=sum(r["complete_family_support"] == "True" for r in pairs),
            separated_005=sum(r["separated_0.05"] == "True" for r in pairs),
        )
    )
summary = dict(
    schema_version="1.0",
    analysis_scope="Post-outcome exploratory sensitivity of the selection contract, with every original measurement-derived family, platform, mode, cost assignment and seed retained. No new confirmatory test.",
    primary_resolution=resolution,
    policies=summaries,
    interpretation="Economic feasibility does not establish source fidelity or incentive compatibility. Cheapest/density controls pay reported costs and supply predictive ceilings without a truthfulness claim. Paper-exact labels and finite fixtures do not prove correctness over the full domain.",
)
(output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
with (output / "policy_cases.csv").open("w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)


# Standalone scientific figure: original six at every width/budget, all 14 families equally weighted.
def render_figure():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    quality = list(csv.DictReader((source / "quality_frontier.csv").open()))
    columns = list(itertools.product([0.25, 1.0], [0.15, 0.35, 0.65]))
    matrix = np.array(
        [
            [
                float(
                    next(
                        r["family_macro_feature_ratio"]
                        for r in quality
                        if r["method_id"] == m
                        and float(r["bandwidth"]) == w
                        and float(r["budget_ratio"]) == b
                    )
                )
                for w, b in columns
            ]
            for m in core
        ]
    )
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    im = ax.imshow(matrix, vmin=0, vmax=1, cmap="YlGnBu", aspect="auto")
    ax.set_yticks(
        range(6),
        [
            "Proportional-share core",
            "CGL deterministic",
            "CGL randomized",
            "JT Greedy-TM",
            "JT Random-EOM",
            "JT Deterministic-EOM",
        ],
    )
    ax.set_xticks(range(6), [f"w={w}, B={b}" for w, b in columns], rotation=15, ha="right")
    ax.set_xlabel("Gaussian width / median distance; budget / total specified costs")
    for i in range(6):
        for j in range(6):
            ax.text(
                j,
                i,
                f"{matrix[i, j]:.2f}",
                ha="center",
                va="center",
                color="white" if matrix[i, j] > 0.65 else "black",
                fontsize=10,
            )
    fig.colorbar(im, ax=ax, label="Feature objective / feasible optimum")
    fig.tight_layout()
    fig.savefig(output / "primary_feature_quality.pdf")
    fig.savefig(output / "primary_feature_quality.png", dpi=180)
    plt.close(fig)


render_figure()
seal_artifacts(output, [Path(__file__)])
print(json.dumps(summary, indent=2))
