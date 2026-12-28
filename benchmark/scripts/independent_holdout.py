#!/usr/bin/env python3
"""Two-stage subset selection and independent-test evaluation for data procurement."""

from __future__ import annotations

import argparse
import csv
import json
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from datamechbench.feature_contract_market import feature_table, load_family
from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.resource_artifacts import seal_artifacts, sha256, verify_inventory
from datamechbench.task_games import owner_partition
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.ensemble import RandomForestClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]


def affordable_masks(costs, budget):
    costs = [Decimal(str(c)) for c in costs]
    budget = Decimal(str(budget))
    if not budget.is_finite() or budget < 0 or any(not c.is_finite() or c < 0 for c in costs):
        raise ValueError("invalid cost domain")
    return [
        m
        for m in range(1 << len(costs))
        if sum((c for i, c in enumerate(costs) if m >> i & 1), Decimal(0)) <= budget
    ]


def select_masks(feature, validation, costs, budget, tolerance=1e-12):
    """Selection API deliberately has no test values or labels."""
    if len(feature) != len(validation) or len(feature) != 1 << len(costs):
        raise ValueError("incomplete subset domain")
    if not np.isfinite(feature).all() or not np.isfinite(validation).all():
        raise ValueError("nonfinite selection utility")
    feasible = affordable_masks(costs, budget)
    fmax = max(feature[m] for m in feasible)
    ties = [m for m in feasible if abs(feature[m] - fmax) <= tolerance]
    best_validation = max(validation[m] for m in feasible)
    validation_mask = min(m for m in feasible if abs(validation[m] - best_validation) <= tolerance)
    feature_validation_mask = min(
        m for m in ties if abs(validation[m] - max(validation[j] for j in ties)) <= tolerance
    )
    return dict(
        feature_mask=min(ties),
        validation_mask=validation_mask,
        feature_validation_mask=feature_validation_mask,
        affordable_count=len(feasible),
        feature_ties=len(ties),
        validation_best=float(best_validation),
    )


def evaluate_masks(plan, test, costs, budget):
    test = np.asarray(test, dtype=float)
    if not np.isfinite(test).all() or len(test) != 1 << len(costs):
        raise ValueError("invalid test table")
    feasible = affordable_masks(costs, budget)
    if any(
        plan[k] not in feasible
        for k in ["feature_mask", "validation_mask", "feature_validation_mask"]
    ):
        raise ValueError("selection outside affordable domain")
    hindsight = max(float(test[m]) for m in feasible)
    feature = float(test[plan["feature_mask"]])
    selected = float(test[plan["validation_mask"]])
    tie = float(test[plan["feature_validation_mask"]])
    return dict(
        feature_test=feature,
        validation_selected_test=selected,
        feature_validation_tie_test=tie,
        test_best=hindsight,
        independent_gap=selected - feature,
        independent_tie_gap=selected - tie,
        retrospective_gap=hindsight - feature,
        hindsight_selection_uplift=hindsight - selected,
    )


def fit_subset_bank(
    x_train, y_train, x_validation, y_validation, x_test, groups, model_kind, seed, config, *, requested=None
):
    """Returns validation scores and unlabeled test predictions; no test labels accepted."""
    if model_kind not in {"logistic", "forest"}:
        raise ValueError("unknown predictor")
    owned = [int(i) for rows in groups.values() for i in rows]
    if len(owned) != len(x_train) or sorted(owned) != list(range(len(x_train))):
        raise ValueError("owners must partition training rows exactly")
    scale = StandardScaler().fit(x_train)
    x, xv, xt = [scale.transform(a) for a in [x_train, x_validation, x_test]]
    owners = tuple(groups)
    predictions = np.full((1 << len(owners), len(x_test)), -1, dtype=np.int16)
    validation = np.zeros(1 << len(owners))
    fits = 0
    convergence = 0
    vocabulary_size = len(np.unique(y_train))
    validation[0] = 1 / vocabulary_size
    started = time.perf_counter()
    for mask in range(1, 1 << len(owners)) if requested is None else sorted(requested):
        if not 0 < mask < 1 << len(owners):
            raise ValueError("invalid requested mask")
        rows = [i for j, owner in enumerate(owners) if mask >> j & 1 for i in groups[owner]]
        if not rows:
            validation[mask] = 1 / vocabulary_size
            continue
        if len(np.unique(y_train[rows])) < 2:
            pv = np.full(len(y_validation), y_train[rows][0])
            pt = np.full(len(x_test), y_train[rows][0])
        else:
            model = (
                LogisticRegression(max_iter=config["logistic_max_iter"], random_state=seed)
                if model_kind == "logistic"
                else RandomForestClassifier(
                    n_estimators=config["forest_trees"],
                    max_depth=config["forest_max_depth"],
                    random_state=seed,
                    n_jobs=1,
                )
            )
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                model.fit(x[rows], y_train[rows])
            convergence += sum(isinstance(w.message, ConvergenceWarning) for w in caught)
            pv, pt = model.predict(xv), model.predict(xt)
            fits += 1
        validation[mask] = float(np.mean(pv == y_validation))
        predictions[mask] = pt
    return (
        validation.tolist(),
        predictions,
        dict(
            model_fits=fits,
            convergence_warnings=convergence,
            fit_seconds=time.perf_counter() - started,
        ),
    )


def _fit_job(job):
    family, seed, config, root, study, cache = job
    root, study, cache = Path(root), Path(study), Path(cache)
    protocol = {**config, "split_seed": seed}
    ds, task, source_hash = load_family(family, protocol, root)
    if "training_prefix" in config:
        from types import SimpleNamespace
        n = config["training_prefix"]
        if not 0 < n <= len(ds.y_train):
            raise ValueError("insufficient training pool")
        keep = np.sort(np.random.default_rng([seed, 5021]).permutation(len(ds.y_train))[:n])
        ds = SimpleNamespace(
            x_train=ds.x_train[keep], y_train=ds.y_train[keep],
            train_indices=ds.train_indices[keep], dataset_hash=ds.dataset_hash,
            x_validation=ds.x_validation, y_validation=ds.y_validation,
            validation_indices=ds.validation_indices, test_indices=ds.test_indices,
            x_test=ds.x_test, y_test=ds.y_test,
        )
    if task != "classification":
        raise ValueError("classification source required")
    splits = [set(map(int, a)) for a in [ds.train_indices, ds.validation_indices, ds.test_indices]]
    if any(a & b for i, a in enumerate(splits) for b in splits[i + 1 :]):
        raise ValueError("split overlap")
    scaler = StandardScaler().fit(ds.x_train)
    x = scaler.transform(ds.x_train)
    design = scaler.transform(ds.x_validation[: config["design_point_cap"]])
    pca = PCA(
        n_components=min(config["pca_dimensions"], x.shape[1], len(x) - 1), svd_solver="full"
    ).fit(x)
    x, design = pca.transform(x), pca.transform(design)
    distance = pairwise_distances(x, design)
    median = max(float(np.median(distance)), 1e-12)
    result = []
    for partition in config["owner_partitions"]:
        if partition == "iid":
            groups = owner_partition(ds.y_train, config["owner_count"], "iid", seed)
        elif partition in {"feature_cluster", "size_matched"}:
            labels = KMeans(
                n_clusters=config["owner_count"], random_state=seed, n_init=10
            ).fit_predict(x)
            if partition == "size_matched":
                labels = np.random.default_rng(
                    [seed, config.get("shuffle_seed", 12626)]
                ).permutation(labels)
            groups = {
                f"o{i}": tuple(map(int, np.flatnonzero(labels == i)))
                for i in range(config["owner_count"])
            }
        else:
            raise ValueError("unknown owner partition")
        feature = {}
        for width in config["design_bandwidth_scales"]:
            similarity = np.exp(-0.5 * (distance / (width * median)) ** 2)
            coverage = np.stack(
                [
                    similarity[list(rows)].max(axis=0) if rows else np.zeros(len(design))
                    for rows in groups.values()
                ]
            )
            feature[str(width)] = feature_table(coverage).tolist()
        for model in config["models"]:
            bank_id = f"{family}--s{seed}--{partition}--{model}"
            validation, predictions, runtime = fit_subset_bank(
                ds.x_train,
                ds.y_train,
                ds.x_validation,
                ds.y_validation,
                ds.x_test,
                groups,
                model,
                seed,
                config,
            )
            # Cache only: evaluation truths are never passed to selection or the fitting API.
            np.savez_compressed(
                cache / (bank_id + ".npz"), predictions=predictions, truth=ds.y_test
            )
            record = dict(
                bank_id=bank_id,
                dataset_family=family,
                split_seed=seed,
                partition=partition,
                model=model,
                owner_ids=list(groups),
                owner_rows={o: list(r) for o, r in groups.items()},
                train_indices=ds.train_indices.tolist(),
                validation_indices=ds.validation_indices.tolist(),
                test_indices=ds.test_indices.tolist(),
                train_rows=len(ds.y_train),
                validation_rows=len(ds.y_validation),
                test_rows=len(ds.y_test),
                source_hash=source_hash,
                dataset_hash=ds.dataset_hash,
                feature_tables=feature,
                validation_utility=validation,
                task_vocabulary_size=len(np.unique(ds.y_train)),
                **runtime,
            )
            path = study / "selection/games" / (bank_id + ".json")
            path.write_text(json.dumps(record, sort_keys=True) + "\n")
            result.append(record)
    return result


def _plans(records, profiles, config):
    for game in sorted(records, key=lambda g: g["bank_id"]):
        owners = game["owner_ids"]
        for width, feature in game["feature_tables"].items():
            for cohort in profiles:
                ordered = sorted(Decimal(v) for v in cohort["reported_costs"].values())
                for assignment in config["price_assignments"]:
                    if assignment == "permuted":
                        order = np.random.default_rng(config["permutation_seed"]).permutation(
                            len(owners)
                        )
                        costs = {o: ordered[int(order[i])] for i, o in enumerate(owners)}
                    else:
                        ranked = sorted(owners, key=lambda o: (len(game["owner_rows"][o]), o))
                        costs = dict(zip(ranked, ordered, strict=True))
                    vector = [str(costs[o]) for o in owners]
                    for ratio in config["budget_ratios"]:
                        budget = sum(costs.values(), Decimal(0)) * Decimal(str(ratio))
                        selected = select_masks(
                            feature,
                            game["validation_utility"],
                            vector,
                            str(budget),
                            config["tie_tolerance"],
                        )
                        case_id = f"{game['bank_id']}--w{width}--{cohort['cohort_id']}--{assignment}--b{ratio}"
                        yield dict(
                            case_id=case_id,
                            bank_id=game["bank_id"],
                            dataset_family=game["dataset_family"],
                            split_seed=game["split_seed"],
                            partition=game["partition"],
                            model=game["model"],
                            width=float(width),
                            platform=cohort["platform"],
                            price_mode=cohort["price_mode"],
                            assignment=assignment,
                            budget_ratio=ratio,
                            costs=vector,
                            budget=str(budget),
                            **selected,
                        )


def select_phase(config_path, root, study, cache, workers):
    if study.exists() and any(study.iterdir()):
        raise ValueError("use an empty study directory")
    config = yaml.safe_load(config_path.read_text())
    (study / "selection/games").mkdir(parents=True)
    cache.mkdir(parents=True, exist_ok=True)
    (study / "frozen_protocol.yaml").write_bytes(config_path.read_bytes())
    receipt = dict(
        config_sha256=sha256(config_path),
        frozen_at_utc=datetime.now(timezone.utc).isoformat(),
        source_sha256=sha256(Path(__file__)),
        test_results_computed=False,
    )
    (study / "protocol_freeze.json").write_text(json.dumps(receipt, indent=2) + "\n")
    profiles = json.loads((root / config["price_profile_source"]).read_text())["cohorts"]
    (study / "price_profiles.json").write_text(
        json.dumps(profiles, sort_keys=True, indent=2) + "\n"
    )
    jobs = [
        (f, s, config, str(root), str(study), str(cache))
        for f in config["dataset_families"]
        for s in config["split_seeds"]
    ]
    records = []
    start = time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers) as executor:
        for result in executor.map(_fit_job, jobs):
            records.extend(result)
            print(
                json.dumps(
                    dict(
                        selection_jobs_completed=len(records)
                        // (len(config["models"]) * len(config["owner_partitions"])),
                        total_jobs=len(jobs),
                        elapsed_seconds=time.perf_counter() - start,
                    )
                ),
                flush=True,
            )
    plans = list(_plans(records, profiles, config))
    if (
        len(records) != config["expected_model_banks"]
        or len(plans) != config["expected_cost_cases"]
    ):
        raise ValueError("declared study support mismatch")
    with (study / "selection/plans.jsonl").open("w") as stream:
        for plan in plans:
            stream.write(json.dumps(plan, sort_keys=True) + "\n")
    freeze = dict(
        sealed_at_utc=datetime.now(timezone.utc).isoformat(),
        plans_sha256=sha256(study / "selection/plans.jsonl"),
        protocol_sha256=sha256(study / "frozen_protocol.yaml"),
        case_count=len(plans),
        bank_count=len(records),
        test_results_computed=False,
        cache_files={p.name: sha256(p) for p in sorted(cache.glob("*.npz"))},
        elapsed_seconds=time.perf_counter() - start,
        games={p.name: sha256(p) for p in sorted((study / "selection/games").glob("*.json"))},
    )
    (study / "selection/freeze.json").write_text(
        json.dumps(freeze, sort_keys=True, indent=2) + "\n"
    )
    seal_artifacts(study / "selection", [Path(__file__), config_path])
    print(
        json.dumps(
            dict(
                selection_complete=True,
                case_count=len(plans),
                model_fits=sum(r["model_fits"] for r in records),
            )
        )
    )


def _summary(rows, config):
    metrics = [
        "independent_gap",
        "independent_tie_gap",
        "retrospective_gap",
        "hindsight_selection_uplift",
    ]
    conditions = []
    families = []
    rng = np.random.default_rng(config["bootstrap_seed"])
    for model in config["models"]:
        for partition in config["owner_partitions"]:
            group = [r for r in rows if r["model"] == model and r["partition"] == partition]
            means = {m: hierarchical_mean(group, m) for m in metrics}
            entry = dict(
                model=model,
                partition=partition,
                case_count=len(group),
                family_count=len(means["independent_gap"]),
                means={m: mean(v.values()) for m, v in means.items()},
                positive_cases=sum(r["independent_gap"] > 1e-12 for r in group),
                negative_cases=sum(r["independent_gap"] < -1e-12 for r in group),
                tied_cases=sum(abs(r["independent_gap"]) <= 1e-12 for r in group),
            )
            values = np.array(list(means["independent_gap"].values()))
            draws = values[
                rng.integers(0, len(values), size=(config["bootstrap_repetitions"], len(values)))
            ].mean(axis=1)
            entry["family_bootstrap_percentile95"] = np.quantile(draws, [0.025, 0.975]).tolist()
            entry["leave_one_family_out_range"] = [
                min(np.delete(values, i).mean() for i in range(len(values))),
                max(np.delete(values, i).mean() for i in range(len(values))),
            ]
            entry["split_means"] = {
                str(seed): mean(
                    hierarchical_mean(
                        [r for r in group if r["split_seed"] == seed], "independent_gap"
                    ).values()
                )
                for seed in config["split_seeds"]
            }
            entry["positive_family_means"] = int(sum(v > 1e-12 for v in values))
            conditions.append(entry)
            for family in config["dataset_families"]:
                ff = [r for r in group if r["dataset_family"] == family]
                splits = [
                    mean(
                        hierarchical_mean(
                            [r for r in ff if r["split_seed"] == seed], "independent_gap"
                        ).values()
                    )
                    for seed in config["split_seeds"]
                ]
                families.append(
                    dict(
                        model=model,
                        partition=partition,
                        dataset_family=family,
                        independent_gap=means["independent_gap"][family],
                        retrospective_gap=means["retrospective_gap"][family],
                        hindsight_selection_uplift=means["hindsight_selection_uplift"][family],
                        independent_tie_gap=means["independent_tie_gap"][family],
                        split_min=min(splits),
                        split_max=max(splits),
                        split_values=splits,
                    )
                )
    return dict(
        schema_version="1.0",
        study_id=config["study_id"],
        case_count=len(rows),
        family_count=len(config["dataset_families"]),
        split_seeds=config["split_seeds"],
        conditions=conditions,
        family_results=families,
        identity_max_error=max(
            abs(r["retrospective_gap"] - r["independent_gap"] - r["hindsight_selection_uplift"])
            for r in rows
        ),
        all_signs_retained=True,
        selection_uses_test_values=False,
        inference=config["inference"],
        estimands=config["estimands"],
    )


def evaluate_phase(study, cache):
    output = study / "evaluation"
    if output.exists() and any(output.iterdir()):
        raise ValueError("evaluation is immutable; use a fresh study")
    errors = verify_inventory(study / "selection", {"plans.jsonl", "freeze.json"})
    if errors:
        raise ValueError(errors)
    config = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    freeze = json.loads((study / "selection/freeze.json").read_text())
    if sha256(study / "selection/plans.jsonl") != freeze["plans_sha256"]:
        raise ValueError("selection drift")
    if sha256(study / "frozen_protocol.yaml") != freeze["protocol_sha256"]:
        raise ValueError("protocol drift")
    for name, digest in freeze["cache_files"].items():
        if sha256(cache / name) != digest:
            raise ValueError("cached evaluation input drift")
    (output / "games").mkdir(parents=True)
    test_tables = {}
    for p in sorted((study / "selection/games").glob("*.json")):
        game = json.loads(p.read_text())
        with np.load(cache / (game["bank_id"] + ".npz"), allow_pickle=False) as data:
            correct = (data["predictions"] == data["truth"][None, :]).astype(float)
            unknown = (data["predictions"] == -1).all(axis=1)
            correct[unknown] = 1 / game["task_vocabulary_size"]
        values = correct.mean(axis=1).tolist()
        test_tables[game["bank_id"]] = values
        (output / "games" / p.name).write_text(
            json.dumps(dict(bank_id=game["bank_id"], test_utility=values), sort_keys=True) + "\n"
        )
        np.savez_compressed(output / "games" / (game["bank_id"] + ".npz"), correct=correct)
    rows = []
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        plan = json.loads(line)
        rows.append(
            {
                **plan,
                **evaluate_masks(plan, test_tables[plan["bank_id"]], plan["costs"], plan["budget"]),
            }
        )
    summary = _summary(rows, config)
    summary.update(
        model_bank_count=len(test_tables),
        feature_model_games=len(test_tables) * len(config["design_bandwidth_scales"]),
        selection_freeze_sha256=sha256(study / "selection/freeze.json"),
        evaluation_started_after_selection_seal=True,
    )
    (output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    for name, rr in [("cases", rows), ("families", summary["family_results"])]:
        with (output / (name + ".csv")).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rr[0]))
            writer.writeheader()
            writer.writerows(rr)
    (output / "evaluation_receipt.json").write_text(
        json.dumps(
            dict(
                evaluated_at_utc=datetime.now(timezone.utc).isoformat(),
                selection_freeze_sha256=sha256(study / "selection/freeze.json"),
                signed_test_differences=True,
            ),
            indent=2,
        )
        + "\n"
    )
    seal_artifacts(output, [Path(__file__), study / "frozen_protocol.yaml"])
    seal_artifacts(study, [Path(__file__), study / "frozen_protocol.yaml"])
    print(json.dumps({k: v for k, v in summary.items() if k != "family_results"}, indent=2))


def verify_phase(study):
    errors = verify_inventory(study, {"frozen_protocol.yaml", "protocol_freeze.json"})
    errors += verify_inventory(study / "selection", {"plans.jsonl", "freeze.json"})
    errors += verify_inventory(study / "evaluation", {"summary.json", "cases.csv", "families.csv"})
    config = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    games = {
        g["bank_id"]: g
        for p in (study / "selection/games").glob("*.json")
        for g in [json.loads(p.read_text())]
    }
    tests = {
        g["bank_id"]: g["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
        for g in [json.loads(p.read_text())]
    }
    for bank, values in tests.items():
        with np.load(study / "evaluation/games" / (bank + ".npz"), allow_pickle=False) as data:
            actual = data["correct"].mean(axis=1)
        if not np.allclose(actual, values, rtol=0, atol=1e-12):
            errors.append("correctness_replay:" + bank)
    rows = []
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        plan = json.loads(line)
        game = games[plan["bank_id"]]
        selected = select_masks(
            game["feature_tables"][str(plan["width"])],
            game["validation_utility"],
            plan["costs"],
            plan["budget"],
            config["tie_tolerance"],
        )
        if any(plan[k] != v for k, v in selected.items()):
            errors.append("selection_replay:" + plan["case_id"])
        rows.append(
            {**plan, **evaluate_masks(plan, tests[plan["bank_id"]], plan["costs"], plan["budget"])}
        )
    observed = _summary(rows, config)
    saved = json.loads((study / "evaluation/summary.json").read_text())
    if any(saved.get(k) != v for k, v in observed.items()):
        errors.append("summary_replay")
    with (study / "evaluation/cases.csv").open() as stream:
        stored = list(csv.DictReader(stream))
    if len(stored) != len(rows) or any(
        a != {k: str(v) for k, v in b.items()} for a, b in zip(stored, rows)
    ):
        errors.append("case_replay")
    print(
        json.dumps(
            dict(valid=not errors, errors=errors, cases=len(rows), model_banks=len(games)), indent=2
        )
    )
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["select", "evaluate", "verify", "pilot"], required=True)
    parser.add_argument(
        "--config", type=Path, default=ROOT / "benchmark/configs/independent_holdout.yaml"
    )
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.phase == "verify":
        return verify_phase(args.study)
    if args.cache is None:
        parser.error("--cache is required before verification")
    if args.phase == "select":
        select_phase(args.config, args.root, args.study, args.cache, args.workers)
    elif args.phase == "evaluate":
        evaluate_phase(args.study, args.cache)
    else:
        config = yaml.safe_load(args.config.read_text())
        config["models"] = ["logistic", "forest"]
        (args.study / "selection/games").mkdir(parents=True, exist_ok=True)
        args.cache.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        result = _fit_job(
            ("openml-31-credit-g", 19001, config, str(args.root), str(args.study), str(args.cache))
        )
        print(
            json.dumps(
                dict(
                    runtime_only=True,
                    model_banks=len(result),
                    fits=sum(r["model_fits"] for r in result),
                    seconds=time.perf_counter() - start,
                    test_results_computed=False,
                ),
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
