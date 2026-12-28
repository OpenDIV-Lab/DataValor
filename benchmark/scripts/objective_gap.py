#!/usr/bin/env python3
"""Measure feature/task objective gaps over frozen splits and representations."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.resource_artifacts import seal_artifacts, verify_inventory

ROOT = Path(__file__).resolve().parents[2]


def affordable_objective_gap(game: dict, case: dict, tolerance: float = 1e-12) -> dict:
    """Enumerate the same affordable sets, retaining every feature-optimum tie."""
    owners = game["owner_ids"]
    if len(set(owners)) != len(owners) or set(case["costs"]) != set(owners):
        raise ValueError("owner/cost domain mismatch")
    feature = np.asarray(game["feature_utility"], dtype=float)
    task = np.asarray(game["heldout_utility"], dtype=float)
    if feature.shape != (2 ** len(owners),) or task.shape != feature.shape:
        raise ValueError("incomplete subset table")
    if not np.isfinite(feature).all() or not np.isfinite(task).all():
        raise ValueError("nonfinite subset utility")
    if (task < 0).any() or (task > 1).any():
        raise ValueError("classification accuracy must lie in [0, 1]")
    costs = [Decimal(str(case["costs"][o])) for o in owners]
    budget = Decimal(str(case["budget"]))
    if not budget.is_finite() or budget < 0 or any(not c.is_finite() or c < 0 for c in costs):
        raise ValueError("invalid cost or budget")
    affordable = [
        mask for mask in range(len(feature))
        if sum((costs[i] for i in range(len(owners)) if mask >> i & 1), Decimal(0)) <= budget
    ]
    fmax = max(float(feature[m]) for m in affordable)
    ties = [m for m in affordable if abs(float(feature[m]) - fmax) <= tolerance]
    task_mask = max(affordable, key=lambda m: (float(task[m]), -m))
    task_max = float(task[task_mask])
    selected = ties[0]
    return dict(
        affordable_sets=len(affordable), feature_ties=len(ties),
        feature_best_mask=selected, task_best_mask=task_mask,
        feature_optimum=fmax, task_optimum=task_max,
        feature_best_task=float(task[selected]),
        best_feature_tie_task=max(float(task[m]) for m in ties),
        worst_feature_tie_task=min(float(task[m]) for m in ties),
        objective_gap=task_max - float(task[selected]),
        best_tie_gap=task_max - max(float(task[m]) for m in ties),
        worst_tie_gap=task_max - min(float(task[m]) for m in ties),
    )


def summarize(rows: list[dict], metric: str) -> dict:
    by_family = hierarchical_mean(rows, metric)
    if not by_family:
        raise ValueError("empty family support")
    return dict(mean=mean(by_family.values()), per_family=by_family)


def family_sensitivity(values: list[float]) -> dict:
    """Exact empirical family-bootstrap and leave-one-family-out sensitivity."""
    n = len(values)
    if not 1 <= n <= 6:
        raise ValueError("exact family resampling supports 1..6 families")
    bootstrap = [mean(values[i] for i in indices) for indices in itertools.product(range(n), repeat=n)]
    lofo = [mean(values[:i] + values[i + 1:]) for i in range(n)] if n > 1 else values
    return dict(
        family_count=n, exact_bootstrap_draws=len(bootstrap),
        family_resampling_percentile95=[float(x) for x in np.quantile(bootstrap, [0.025, 0.975])],
        leave_one_family_out_range=[min(lofo), max(lofo)],
    )


def compute(source: Path, config: dict) -> tuple[list[dict], dict]:
    rows = []
    inputs = []
    games_by_variant = {}
    cases_by_variant = {}
    tolerance = float(config["tie_tolerance"])
    for seed in config["split_seeds"]:
        for representation in config["representations"]:
            variant = f"{representation}-s{seed}"
            folder = source / variant
            errors = verify_inventory(folder, {"cases.json", "frozen_protocol.yaml"})
            if errors:
                raise ValueError(("input_inventory", variant, errors))
            inputs.append(dict(variant=variant, manifest_sha256=hashlib.sha256(
                (folder / "artifact_manifest.json").read_bytes()).hexdigest()))
            protocol = yaml.safe_load((folder / "frozen_protocol.yaml").read_text())
            if protocol["representation"] != representation or protocol["split_seed"] != seed:
                raise ValueError("variant/protocol mismatch")
            if protocol["task_representation"] != "onehot":
                raise ValueError("task representation must be held fixed")
            games = {g["game_id"]: g for p in sorted((folder / "games").glob("*.json"))
                     for g in [json.loads(p.read_text())]}
            cases = json.loads((folder / "cases.json").read_text())
            if len({c["case_id"] for c in cases}) != len(cases):
                raise ValueError("duplicate case")
            if set(g["dataset_family"] for g in games.values()) != set(config["dataset_families"]):
                raise ValueError("family support mismatch")
            games_by_variant[variant] = games
            cases_by_variant[variant] = {c["case_id"]: c for c in cases}
            for case in cases:
                game = games[case["game_id"]]
                if game["task"] != "classification":
                    raise ValueError("this panel reports accuracy only")
                result = affordable_objective_gap(game, case, tolerance)
                if abs(result["feature_optimum"] - case["oracle_utility"]) > tolerance:
                    raise ValueError("saved feature oracle disagrees")
                budget_ratio = float(case["budget"]) / sum(float(v) for v in case["costs"].values())
                declared_ratio = min(protocol["budget_ratios"], key=lambda x: abs(x - budget_ratio))
                if abs(declared_ratio - budget_ratio) > 1e-8:
                    raise ValueError("budget fraction differs from declared grid")
                budget_ratio = declared_ratio
                rows.append(dict(
                    variant=variant, split_seed=seed, representation=representation,
                    dataset_family=game["dataset_family"], partition=game["partition"],
                    bandwidth=game["bandwidth_scale"], case_id=case["case_id"],
                    platform=case["platform"], price_mode=case["price_mode"],
                    assignment=case["assignment"], budget_ratio=budget_ratio,
                    test_rows=game["test_rows"], **result,
                ))
    matched_games = 0
    matched_cases = 0
    for seed in config["split_seeds"]:
        left, right = f"ordinal-s{seed}", f"onehot-s{seed}"
        for gid, a in games_by_variant[left].items():
            if a["partition"] != "iid":
                continue
            b = games_by_variant[right][gid]
            for field in ["owner_rows", "heldout_utility", "source_hash", "test_rows"]:
                if a[field] != b[field]:
                    raise ValueError(("IID_identity", field, gid))
            matched_games += 1
        for cid, a in cases_by_variant[left].items():
            if games_by_variant[left][a["game_id"]]["partition"] != "iid":
                continue
            b = cases_by_variant[right][cid]
            if a["costs"] != b["costs"] or a["budget"] != b["budget"]:
                raise ValueError("IID cost/budget identity")
            matched_cases += 1
    if len(rows) != config["expected_cases"] or matched_games != config["expected_iid_game_pairs"]:
        raise ValueError("declared support mismatch")
    conditions = []
    family_rows = []
    stratum_rows = []
    for partition in config["partitions"]:
        for representation in config["representations"]:
            group = [r for r in rows if r["partition"] == partition and r["representation"] == representation]
            metrics = {m: summarize(group, m) for m in ["objective_gap", "best_tie_gap", "worst_tie_gap"]}
            split_values = {}
            for seed in config["split_seeds"]:
                ss = [r for r in group if r["split_seed"] == seed]
                split_values[str(seed)] = {m: summarize(ss, m)["mean"] for m in metrics}
            condition = dict(
                partition=partition, representation=representation, case_count=len(group),
                strict_gap_cases=sum(r["objective_gap"] > tolerance for r in group),
                strict_best_tie_gap_cases=sum(r["best_tie_gap"] > tolerance for r in group),
                means={m: v["mean"] for m, v in metrics.items()}, split_means=split_values,
                split_mean_range={m: [min(v[m] for v in split_values.values()),
                                      max(v[m] for v in split_values.values())] for m in metrics},
                family_sensitivity={m: family_sensitivity(list(v["per_family"].values())) for m, v in metrics.items()},
            )
            conditions.append(condition)
            for family in sorted(config["dataset_families"]):
                ff = [r for r in group if r["dataset_family"] == family]
                entry = dict(dataset_family=family, partition=partition, representation=representation,
                             case_count=len(ff), strict_gap_cases=sum(r["objective_gap"] > tolerance for r in ff))
                for metric in metrics:
                    splits = [summarize([r for r in ff if r["split_seed"] == seed], metric)["mean"]
                              for seed in config["split_seeds"]]
                    entry.update({metric: mean(splits), metric + "_split_min": min(splits),
                                  metric + "_split_max": max(splits)})
                family_rows.append(entry)
                for seed in config["split_seeds"]:
                    cells = [r for r in ff if r["split_seed"] == seed]
                    stratum_rows.append(dict(dataset_family=family, partition=partition,
                                             representation=representation, split_seed=seed,
                                             **{m: summarize(cells, m)["mean"] for m in metrics}))
    summary = dict(
        schema_version="1.0", analysis_id=config["analysis_id"], case_count=len(rows),
        variant_count=len(inputs), game_count=sum(len(g) for g in games_by_variant.values()),
        family_count=len(config["dataset_families"]), split_seeds=config["split_seeds"],
        matched_iid_game_pairs=matched_games, matched_iid_case_pairs=matched_cases,
        all_input_inventories_valid=True, all_feature_oracles_matched=True,
        conditions=conditions, family_results=family_rows, split_family_results=stratum_rows,
        positive_family_split_cells=sum(r["objective_gap"] > tolerance for r in stratum_rows),
        positive_best_tie_family_split_cells=sum(r["best_tie_gap"] > tolerance for r in stratum_rows),
        family_split_cells=len(stratum_rows), inputs=inputs,
        interpretation=config["interpretation"], uncertainty=config["uncertainty"],
    )
    return rows, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "benchmark/outputs/representation_sensitivity_v1")
    parser.add_argument("--config", type=Path, default=ROOT / "benchmark/configs/objective_stability.yaml")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true", help="recompute and compare saved analysis without writing")
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text())
    rows, summary = compute(args.source, config)
    if args.verify:
        errors = verify_inventory(args.output, {"summary.json", "cases.csv", "families.csv"})
        saved = json.loads((args.output / "summary.json").read_text())
        if saved != summary:
            errors.append("recomputed_summary_mismatch")
        for name, records in [("cases", rows), ("families", summary["family_results"]),
                              ("split_families", summary["split_family_results"])]:
            with (args.output / (name + ".csv")).open() as stream:
                stored = list(csv.DictReader(stream))
            if len(stored) != len(records):
                errors.append(name + "_inventory")
            elif any(a != {k: str(v) for k, v in b.items()} for a, b in zip(stored, records)):
                errors.append(name + "_recomputed_mismatch")
        print(json.dumps(dict(valid=not errors, errors=errors, case_count=len(rows)), indent=2))
        return int(bool(errors))
    if args.output.exists() and any(args.output.iterdir()):
        raise ValueError("use a new output directory; frozen analyses are immutable")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    for name, records in [("cases", rows), ("families", summary["family_results"]),
                          ("split_families", summary["split_family_results"])]:
        with (args.output / (name + ".csv")).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)
    seal_artifacts(args.output, [Path(__file__), args.config])
    print(json.dumps({k: v for k, v in summary.items() if k not in ["family_results", "split_family_results", "inputs"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
