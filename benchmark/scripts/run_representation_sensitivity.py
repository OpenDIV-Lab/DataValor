#!/usr/bin/env python3
"""Predeclared targeted representation/split sensitivity; no new confirmatory test."""

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import yaml
from datamechbench.feature_contract_market import run_feature_market
from datamechbench.resource_artifacts import seal_artifacts

root = Path(__file__).resolve().parents[2]
base = root / "benchmark/outputs/representation_sensitivity_v1"
base.mkdir(exist_ok=True)
protocol = yaml.safe_load((root / "benchmark/configs/feature_contract_market.yaml").read_text())
protocol.update(
    dataset_families=[
        "openml-31-credit-g",
        "openml-1461-bank-marketing",
        "openml-1590-adult",
        "openml-44-spambase",
    ],
    procurement_methods=[
        "generalized_proportional_share",
        "cgl_deterministic",
        "cgl_randomized",
        "jt_greedy_tm",
        "jt_random_eom",
        "jt_deterministic_eom",
    ],
    task_representation="onehot",
    status="exploratory_targeted_sensitivity_frozen_before_this_panel",
    evaluator_correction="One-hot task predictor fixed in both design representations. IID owner rows/costs are matched across representations; clustered partitions measure end-to-end geometry sensitivity. No source deletion or tuning after outcomes.",
)
variants = []
for seed in [941, 1201, 2027]:
    for representation in ["ordinal", "onehot"]:
        name = f"{representation}-s{seed}"
        configuration = {
            **copy.deepcopy(protocol),
            "study_id": name,
            "split_seed": seed,
            "representation": representation,
        }
        path = base / (name + ".yaml")
        path.write_text(yaml.safe_dump(configuration, sort_keys=False))
        freeze = dict(
            protocol_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            frozen_utc=datetime.now(timezone.utc).isoformat(),
            scope="Exploratory targeted panel, not a fresh confirmatory cohort",
        )
        receipt = base / (name + ".freeze.json")
        receipt.write_text(json.dumps(freeze, indent=2) + "\n")
        variants.append((name, path, receipt))
(base / "design.json").write_text(
    json.dumps(
        dict(
            variant_count=6,
            task_families=protocol["dataset_families"],
            family_selection="Three mixed categorical sources from the prior study and one numeric negative control, chosen for representation risk; not an unbiased market sample.",
            split_seeds=[941, 1201, 2027],
            representations=["ordinal", "onehot"],
            fixed_task_predictor="onehot logistic; labels evaluator only",
            owner_partitions=["iid", "feature_cluster"],
            cost_price_settings="All original eight cohorts, both assignments and all three budgets retained.",
            inference="Exploratory within-family sensitivity. No new independence from seeds/cost grids. Match IID sources/owners/costs exactly; cluster view changes partitions deliberately.",
        ),
        indent=2,
    )
    + "\n"
)
# Every variant is frozen before the first fit or mechanism outcome in this new panel.
summaries = {}
for name, path, receipt in variants:
    print("START", name, flush=True)
    summaries[name] = run_feature_market(path, base / name, root, freeze_record_path=receipt)
(base / "summary.json").write_text(
    json.dumps(
        dict(
            variants=summaries,
            total_games=sum(v["game_count"] for v in summaries.values()),
            total_cases=sum(v["case_count"] for v in summaries.values()),
            total_outcomes=sum(v["outcome_count"] for v in summaries.values()),
            all_completed=all(
                v["status_counts"] == {"completed": v["outcome_count"]} for v in summaries.values()
            ),
        ),
        indent=2,
    )
    + "\n"
)
seal_artifacts(base, [Path(__file__), root / "benchmark/src/datamechbench/heldout_sources.py"])
print("COMPLETE", flush=True)
